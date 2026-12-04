"""Composition root wiring hexagonal ports and concrete adapters."""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml

from adapters.clock import SystemUTCClock
from adapters.persistence.in_memory_store import InMemoryAuditStore
from adapters.resilience import CircuitBreaker, QueryBudgetTracker
from adapters.telemetry.fixture_adapter import FixtureTelemetryRepository
from adapters.telemetry.live_otel import (
    LokiLogAdapter,
    PrometheusMetricsAdapter,
    TempoTraceAdapter,
)
from domain_core.models import TelemetryOrigin
from domain_core.observe_correlate import ObserveCorrelateResult, run_observe_and_correlate
from domain_core.slo import (
    BudgetingMethod,
    ExclusionRuleSpec,
    LookbackMode,
    SLOConfig,
    evaluate_metrics_72h,
    evaluate_part1_metrics_sli,
    evaluate_requests_sli,
)

CHALLENGE_SERVICES: list[dict[str, Any]] = [
    {"id": "payments-api", "name": "Payments API", "owning_team": "TEAM-PAYMENTS", "edge_path": True, "upstreams": ["ledger-service", "kyc-service", "fx-rates-service"]},
    {"id": "ledger-service", "name": "Ledger Core", "owning_team": "TEAM-LEDGER", "edge_path": True, "upstreams": ["ledger-postgres"]},
    {"id": "kyc-service", "name": "Identity & KYC", "owning_team": "TEAM-RISK", "edge_path": True, "upstreams": []},
    {"id": "fx-rates-service", "name": "FX Rates", "owning_team": "TEAM-PLATFORM", "edge_path": True, "upstreams": []},
    {"id": "fx-rates-cache", "name": "FX Rates Cache", "owning_team": "TEAM-PLATFORM", "edge_path": False, "upstreams": []},
    {"id": "settlement-service", "name": "Settlement", "owning_team": "TEAM-SETTLEMENT", "edge_path": False, "upstreams": []},
    {"id": "notification-service", "name": "Notifications", "owning_team": "TEAM-PLATFORM", "edge_path": False, "upstreams": []},
    {"id": "gateway-edge", "name": "Edge Gateway", "owning_team": "TEAM-PLATFORM", "edge_path": True, "upstreams": ["payments-api"]},
]


class PlatformContainer:
    """Dependency container holding swappable hexagonal adapters and SLO configs."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        self.fixtures_dir = root_dir / "fixtures"
        self.slo_raw: dict[str, Any] = yaml.safe_load((root_dir / "config" / "slo.yaml").read_text(encoding="utf-8"))
        self.slo_configs: dict[str, SLOConfig] = {
            sid: SLOConfig.from_config_dict(sid, self.slo_raw)
            for sid in self.slo_raw.get("services", {})
        }
        self.active_adapters: dict[str, str] = {
            "metrics": os.getenv("METRICS_ADAPTER", "fixture"),
            "logs": os.getenv("LOG_ADAPTER", "fixture"),
            "traces": os.getenv("TRACE_ADAPTER", "fixture"),
        }
        self.prom_url = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
        self.loki_url = os.getenv("LOKI_URL", "http://localhost:3100")
        self.tempo_url = os.getenv("TEMPO_URL", "http://localhost:3200")
        self.otel_url = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")

        self.fixture_repo = FixtureTelemetryRepository(self.fixtures_dir)
        self.prom_adapter = PrometheusMetricsAdapter(
            self.prom_url, breaker=CircuitBreaker("prometheus"), budget=QueryBudgetTracker()
        )
        self.loki_adapter = LokiLogAdapter(
            self.loki_url, breaker=CircuitBreaker("loki"), budget=QueryBudgetTracker()
        )
        self.tempo_adapter = TempoTraceAdapter(
            self.tempo_url, breaker=CircuitBreaker("tempo"), budget=QueryBudgetTracker()
        )
        self.audit_store = InMemoryAuditStore()
        self.clock = SystemUTCClock()
        self._inc_seq = 0

    @classmethod
    def from_root(cls, root_dir: Path | None = None) -> PlatformContainer:
        resolved = root_dir or Path(__file__).resolve().parent.parent.parent
        return cls(resolved)

    def _ports_for_source(self, source: str | None) -> tuple[Any, Any, Any, TelemetryOrigin]:
        use_live = source == "live" or (
            source is None and self.active_adapters.get("metrics") == "prometheus"
        )
        if use_live:
            return self.prom_adapter, self.loki_adapter, self.tempo_adapter, TelemetryOrigin.MEASURED
        return self.fixture_repo, self.fixture_repo, self.fixture_repo, TelemetryOrigin.FIXTURE

    def update_slo(self, service_id: str, patch: dict[str, Any]) -> SLOConfig:
        cur = self.slo_configs[service_id]
        exclusions = cur.exclusions
        if "exclusions" in patch and patch["exclusions"] is not None:
            ex_map = dict(patch["exclusions"])
            exclusions = tuple(
                ExclusionRuleSpec(id=r.id, enabled=bool(ex_map.get(r.id, r.enabled)), match_field=r.match_field)
                for r in cur.exclusions
            )
        updated = SLOConfig(
            id=cur.id,
            service_id=cur.service_id,
            measured_at=cur.measured_at,
            edge_path=cur.edge_path,
            objective=float(patch.get("objective", cur.objective)),
            window_days=int(patch.get("window_days", cur.window_days)),
            budgeting_method=BudgetingMethod(str(patch.get("budgeting_method", cur.budgeting_method.value))),
            lookback_mode=LookbackMode(str(patch.get("lookback_mode", cur.lookback_mode.value))),
            latency_threshold_ms=float(patch.get("latency_threshold_ms", cur.latency_threshold_ms)),
            latency_objective=float(patch.get("latency_objective", cur.latency_objective)),
            min_traffic_rpm=cur.min_traffic_rpm,
            exclusions=exclusions,
            burn_tiers=cur.burn_tiers,
        )
        self.slo_configs[service_id] = updated
        return updated

    def compute_slo_for_dataset(self, dataset_id: str, service_id: str, source: str | None = None) -> dict[str, Any]:
        slo = self.slo_configs[service_id]
        metrics_p, _, _, default_origin = self._ports_for_source(source)
        meta = self.fixture_repo.get_dataset_meta(dataset_id) if source != "live" else None
        origin = meta["origin"] if meta else default_origin

        reqs = metrics_p.list_requests(dataset_id, service_id)
        mets = metrics_p.list_metrics(dataset_id, service_id)
        sli_reqs = evaluate_requests_sli(dataset_id, reqs, slo, origin=origin) if reqs else None
        has_72h = any(bool(m.series_points) for m in mets)
        sli_mets = (
            evaluate_metrics_72h(dataset_id, mets, slo, origin=origin)
            if has_72h
            else evaluate_part1_metrics_sli(dataset_id, mets, slo, origin=origin)
        )
        return {
            "config": asdict(slo),
            "origin": origin.value,
            "origin_badge": origin.ui_badge,
            "sli_requests": asdict(sli_reqs) if sli_reqs else None,
            "sli_metrics": asdict(sli_mets),
        }

    def evaluate_and_record(
        self,
        dataset_id: str,
        service_id: str,
        source: str | None = None,
    ) -> dict[str, Any]:
        slo = self.slo_configs[service_id]
        metrics_p, log_p, trace_p, default_origin = self._ports_for_source(source)
        meta = self.fixture_repo.get_dataset_meta(dataset_id) if source != "live" else None
        origin = meta["origin"] if meta else default_origin
        ctx = meta.get("context", {}) if meta else {}

        res: ObserveCorrelateResult = run_observe_and_correlate(
            dataset_id=dataset_id,
            service_id=service_id,
            slo=slo,
            context=ctx,
            metrics_port=metrics_p,
            log_port=log_p,
            trace_port=trace_p,
            origin=origin,
        )

        self._inc_seq += 1
        inc_id = f"INC-{self._inc_seq:03d}"
        now_iso = self.clock.now_utc().isoformat()
        primary_sli = res.sli_requests or res.sli_metrics
        inc_record = {
            "id": inc_id,
            "dataset_id": dataset_id,
            "service_id": service_id,
            "origin": res.origin.value,
            "origin_badge": res.origin_badge,
            "status": res.recommended_status.value,
            "processing_state": "CORRELATED",
            "decision_state": "PENDING_HUMAN",
            "severity": res.recommended_severity.value,
            "severity_reason": res.severity_reason,
            "incident_recommended": res.incident_recommended,
            "sli_summary": asdict(primary_sli),
            "correlation": asdict(res.correlation),
            "transactions": meta.get("transactions") if meta else None,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        self.audit_store.save_incident(inc_record)
        self.audit_store.append_event(
            {
                "event_id": f"EVT-{len(self.audit_store.events) + 1:04d}",
                "entity_id": inc_id,
                "incident_id": inc_id,
                "event_type": "incident_detected" if res.incident_recommended else "indicator_computed",
                "actor": "platform-observer",
                "timestamp": now_iso,
                "note": f"[{res.origin_badge}] {res.severity_reason}",
            }
        )
        return {
            "origin": res.origin.value,
            "origin_badge": res.origin_badge,
            "incident": inc_record,
            "sli_requests": asdict(res.sli_requests) if res.sli_requests else None,
            "sli_metrics": asdict(res.sli_metrics),
            "correlation": asdict(res.correlation),
        }
