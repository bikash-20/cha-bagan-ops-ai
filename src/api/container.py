"""Composition root wiring hexagonal ports, concrete adapters, Safety Chain, and Saga lifecycle."""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from adapters.clock import SystemUTCClock
from adapters.ml.service import MLModelService
from adapters.persistence.postgres_store import create_audit_store
from adapters.reasoning.providers import CascadeReasoningAdapter, probe_reasoning_providers
from adapters.remediation.git_pr import GitPullRequestAdapter
from adapters.remediation.simulated import SimulatedClusterAdapter
from adapters.resilience import CircuitBreaker, QueryBudgetTracker
from adapters.telemetry.fixture_adapter import FixtureTelemetryRepository
from adapters.telemetry.live_otel import (
    LokiLogAdapter,
    PrometheusMetricsAdapter,
    TempoTraceAdapter,
)
from adapters.telemetry.meta_otel import PlatformTelemetryTracker
from api.auth import Principal
from domain_core.attribution import attribute_incident
from domain_core.calibration import (
    compute_calibration_metrics,
    evaluate_platform_alerts,
    render_pir_bundle,
)
from domain_core.errors import (
    ForbiddenRoleError,
    InvalidInputError,
    InvalidStateTransitionError,
    RecordNotFoundError,
)
from domain_core.guardrails import sanitize_untrusted_text
from domain_core.learning import OperatorCorrectionRanker
from domain_core.lifecycle import assert_can_close, assert_valid_transition
from domain_core.models import (
    AutonomyLevel,
    ChangeEvent,
    IdempotencyClass,
    IncidentStatus,
    LadderLevel,
    Severity,
    TelemetryOrigin,
    TrajectoryStep,
)
from domain_core.observe_correlate import ObserveCorrelateResult, run_observe_and_correlate
from domain_core.safety import SafetyActionRequest, SafetyChain, SafetyContext
from domain_core.saga import (
    build_field_level_patch_plan,
    build_ordered_ladder_candidates,
    execute_remediation_saga,
    simulate_remediation_impact,
    verify_recovery_split,
)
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
    """Dependency container holding swappable hexagonal adapters, runtime controls, and incident store."""

    def __init__(
        self,
        root_dir: Path,
        git_repo_dir: Path | None = None,
        database_url: str | None = None,
    ) -> None:
        self.root_dir = root_dir
        self.fixtures_dir = root_dir / "fixtures"
        self.slo_raw: dict[str, Any] = yaml.safe_load((root_dir / "config" / "slo.yaml").read_text(encoding="utf-8"))
        self.agent_raw: dict[str, Any] = yaml.safe_load((root_dir / "config" / "agent.yaml").read_text(encoding="utf-8"))
        self.slo_configs: dict[str, SLOConfig] = {
            sid: SLOConfig.from_config_dict(sid, self.slo_raw)
            for sid in self.slo_raw.get("services", {})
        }
        self.active_adapters: dict[str, str] = {
            "metrics": os.getenv("METRICS_ADAPTER", "fixture"),
            "logs": os.getenv("LOG_ADAPTER", "fixture"),
            "traces": os.getenv("TRACE_ADAPTER", "fixture"),
            "remediation": os.getenv("REMEDIATION_ADAPTER", "simulated"),
            "reasoning": os.getenv("REASONING_ADAPTER", "cascade"),
        }
        self.kill_switch: bool = bool(self.agent_raw.get("autonomy", {}).get("kill_switch", False))
        self.default_autonomy = AutonomyLevel(str(self.agent_raw.get("autonomy", {}).get("default", "L1")))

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
        self.sim_remediation = SimulatedClusterAdapter()
        self._git_repo_dir = git_repo_dir or Path(tempfile.gettempdir()) / "cha-bagan-gitops-sim"
        self.git_pr_remediation = GitPullRequestAdapter(self._git_repo_dir)
        self.audit_store = create_audit_store(database_url or os.getenv("DATABASE_URL"), root_dir=self.root_dir)
        existing_rc = self.audit_store.get_runtime_controls()
        if existing_rc is not None:
            self.kill_switch = bool(existing_rc.get("kill_switch", self.kill_switch))
            if existing_rc.get("active_adapters"):
                self.active_adapters.update(existing_rc["active_adapters"])
        else:
            self.audit_store.save_runtime_controls(
                self.kill_switch, self.default_autonomy.value, self.active_adapters, updated_by="bootstrap"
            )
        self.meta_telemetry = PlatformTelemetryTracker()
        self.ml_models = MLModelService(self.root_dir / "models", redis_url=os.getenv("REDIS_URL"))
        self.service_budgets: dict[str, float] = {sid: 1.0 for sid in self.slo_configs}
        self.safety_chain = SafetyChain.default()
        self.reasoning_cascade = CascadeReasoningAdapter(
            agent_cfg=self.agent_raw,
            faults_path=self.fixtures_dir / "agentic" / "llm-faults.json",
        )
        self.clock = SystemUTCClock()
        self._inc_seq = 0
        self._plan_seq = 0

    @classmethod
    def from_root(
        cls,
        root_dir: Path | None = None,
        git_repo_dir: Path | None = None,
        database_url: str | None = None,
    ) -> PlatformContainer:
        resolved = root_dir or Path(__file__).resolve().parent.parent.parent
        return cls(resolved, git_repo_dir=git_repo_dir, database_url=database_url)

    def _sync_runtime_controls(self) -> None:
        rc = self.audit_store.get_runtime_controls()
        if rc is not None:
            self.kill_switch = bool(rc.get("kill_switch", self.kill_switch))
            if rc.get("active_adapters"):
                self.active_adapters.update(rc["active_adapters"])

    def _ports_for_source(self, source: str | None) -> tuple[Any, Any, Any, TelemetryOrigin]:
        self._sync_runtime_controls()
        use_live = source == "live" or (
            source is None and self.active_adapters.get("metrics") == "prometheus"
        )
        if use_live:
            return self.prom_adapter, self.loki_adapter, self.tempo_adapter, TelemetryOrigin.MEASURED
        return self.fixture_repo, self.fixture_repo, self.fixture_repo, TelemetryOrigin.FIXTURE

    def _active_remediation_port(self) -> Any:
        self._sync_runtime_controls()
        if self.active_adapters.get("remediation") == "git_pr":
            return self.git_pr_remediation
        return self.sim_remediation

    def _append_event(self, entity_id: str, incident_id: str, event_type: str, actor: str, note: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        ev = {
            "event_id": f"EVT-{uuid.uuid4().hex[:10].upper()}",
            "entity_id": entity_id,
            "incident_id": incident_id,
            "event_type": event_type,
            "actor": actor,
            "timestamp": self.clock.now_utc().isoformat(),
            "note": note,
            "payload": payload or {},
        }
        self.audit_store.append_event(ev)
        return ev

    def _get_plan_or_404(self, incident_id: str, plan_id: str) -> dict[str, Any]:
        plan = self.audit_store.get_plan(plan_id)
        if plan is None or plan.get("incident_id") != incident_id:
            raise RecordNotFoundError("plan", plan_id)
        return plan

    @staticmethod
    def _signal_signature(flag_counts: dict[str, int] | None, service_id: str) -> str:
        if not flag_counts:
            return f"-:{service_id}"
        top_flag = min(flag_counts.items(), key=lambda kv: (-int(kv[1]), str(kv[0])))[0]
        return f"{top_flag}:{service_id}"

    def _dataset_decision_clock(self, meta: dict[str, Any] | None) -> datetime:
        if meta:
            ctx = meta.get("context", {})
            if ctx.get("decision_time"):
                return datetime.fromisoformat(str(ctx["decision_time"])).astimezone(UTC)
            win_end = meta.get("window", {}).get("end")
            if win_end and meta.get("origin") == TelemetryOrigin.FIXTURE:
                return datetime.fromisoformat(str(win_end)).astimezone(UTC)
        return self.clock.now_utc()

    def update_slo(self, service_id: str, patch: dict[str, Any]) -> SLOConfig:
        cur = self.slo_configs[service_id]
        exclusions = cur.exclusions
        if "exclusions" in patch and patch["exclusions"] is not None:
            ex_map = dict(patch["exclusions"])
            exclusions = tuple(
                ExclusionRuleSpec(id=r.id, enabled=bool(ex_map.get(r.id, r.enabled)), match_field=r.match_field)
                for r in cur.exclusions
            )
        raw_bm = str(patch.get("budgeting_method", cur.budgeting_method.value))
        raw_lb = str(patch.get("lookback_mode", cur.lookback_mode.value))
        if raw_lb == "rolling_72h":
            raw_lb = cur.lookback_mode.value
        try:
            bm = BudgetingMethod(raw_bm)
            lb = LookbackMode(raw_lb)
        except ValueError as exc:
            raise InvalidInputError("Invalid SLO enum parameter", str(exc)) from exc

        updated = SLOConfig(
            id=cur.id,
            service_id=cur.service_id,
            measured_at=cur.measured_at,
            edge_path=cur.edge_path,
            objective=float(patch.get("objective", cur.objective)),
            window_days=int(patch.get("window_days", cur.window_days)),
            budgeting_method=bm,
            lookback_mode=lb,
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
            "budget_remaining_ratio": self.service_budgets.get(service_id, 1.0),
            "sli_requests": asdict(sli_reqs) if sli_reqs else None,
            "sli_metrics": asdict(sli_mets),
        }

    def evaluate_and_record(
        self,
        dataset_id: str,
        service_id: str,
        source: str | None = None,
        request_id: str | None = None,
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

        changes = self.fixture_repo.list_changes(dataset_id) if source != "live" else []
        logs = log_p.list_logs(dataset_id)

        # Layer 1 Input Guardrail scan across untrusted logs & change messages
        injection_findings: list[dict[str, str]] = []
        for lg in logs:
            _, f_log = sanitize_untrusted_text(lg.message, lg.id)
            for item in f_log:
                injection_findings.append({"source_id": item.source_id, "signal": "log", "matched": item.matched_text})
        for chg in changes:
            _, f_chg = sanitize_untrusted_text(chg.message, chg.commit_sha or chg.id)
            for item in f_chg:
                injection_findings.append({"source_id": item.source_id, "signal": "change_event", "matched": item.matched_text})

        primary_sli = res.sli_requests or res.sli_metrics
        sig = self._signal_signature(res.correlation.response_flag_counts, service_id)
        prior_corrs = tuple(self.audit_store.list_corrections(sig))
        attr = attribute_incident(
            dataset_id=dataset_id,
            service_id=service_id,
            sli_report=primary_sli,
            correlation=res.correlation,
            changes=changes,
            context=ctx,
            prior_corrections=prior_corrs,
        )
        evidence_backed_candidates = (
            [
                asdict(candidate)
                for candidate in attr.ranked_candidates
                if candidate.score > 0
                and any(
                    not signal.startswith("R14 correction model")
                    for signal in candidate.supporting_signals
                )
            ]
            if attr.claim is not None
            else []
        )
        root_cause_ml_advisory = self.ml_models.rank_root_causes(
            evidence_backed_candidates,
            res.correlation.detected_failure_modes,
        )

        existing_count = len(self.audit_store.list_incidents())
        self._inc_seq = max(self._inc_seq + 1, existing_count + 1)
        inc_id = f"INC-{self._inc_seq:03d}"
        if self.audit_store.get_incident(inc_id) is not None:
            inc_id = f"INC-{uuid.uuid4().hex[:6].upper()}"
        now_iso = self.clock.now_utc().isoformat()

        # A demo with no SLO breach is an indicator, not an unattributed incident.
        is_demo_submission = bool(meta and meta.get("source_kind") == "demo_submission")
        is_fault_sim = bool(meta and meta.get("source_kind") in ("fault_injection", "demo_submission"))
        if is_demo_submission and not res.incident_recommended:
            final_status = IncidentStatus.DETECTED
            final_sev = res.recommended_severity
            final_reason = res.severity_reason
        elif attr.status == IncidentStatus.NEEDS_REVIEW:
            final_status = IncidentStatus.NEEDS_REVIEW
            if is_fault_sim and res.incident_recommended:
                final_sev = res.recommended_severity
                final_reason = res.severity_reason
            else:
                final_sev = attr.severity
                final_reason = attr.severity_reason
        elif not res.incident_recommended and res.recommended_severity.value == "SEV-3":
            final_status = IncidentStatus.DETECTED
            final_sev = res.recommended_severity
            final_reason = res.severity_reason
        else:
            final_status = attr.status
            final_sev = attr.severity
            final_reason = attr.severity_reason

        inc_record: dict[str, Any] = {
            "id": inc_id,
            "dataset_id": dataset_id,
            "service_id": service_id,
            "origin": res.origin.value,
            "origin_badge": res.origin_badge,
            "status": final_status.value,
            "processing_state": final_status.value,
            "decision_state": "PENDING_HUMAN",
            "severity": final_sev.value,
            "severity_reason": final_reason,
            "certainty_level": attr.certainty_level,
            "autonomy_level": AutonomyLevel.L0.value if self.kill_switch else self.default_autonomy.value,
            "incident_recommended": res.incident_recommended,
            "sli_summary": asdict(primary_sli),
            "correlation": asdict(res.correlation),
            "attributed_cause": asdict(attr.claim) if attr.claim else None,
            "ruled_out": list(attr.claim.ruled_out) if attr.claim else [],
            "ranked_candidates": [asdict(c) for c in attr.ranked_candidates],
            "root_cause_ml_advisory": root_cause_ml_advisory,
            "sources_searched": list(attr.sources_searched),
            "missing_evidence": list(attr.missing_evidence),
            "blast_radius": attr.blast_radius,
            "prompt_injections": injection_findings,
            "reasoning_trace": None,
            "cause_removed": False,
            "symptom_resolved": False,
            "recovery_verified": False,
            "error_budget_consumed": primary_sli.budget_consumed_ratio,
            "error_budget_remaining": max(
                0.0,
                self.service_budgets.get(service_id, 1.0) - primary_sli.budget_consumed_ratio,
            ),
            "transactions": meta.get("transactions") if meta else None,
            "closures": [],
            "reopened_count": 0,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        self.audit_store.save_incident(inc_record)
        correlation_payload = {"request_id": request_id} if request_id else {}
        if root_cause_ml_advisory["status"] == "ranked":
            self._append_event(
                inc_id,
                inc_id,
                "ml_root_cause_advisory",
                "synthetic-ml-adapter",
                "Experimental ML reordered already evidence-backed candidates; attribution and safety decisions are unchanged.",
                {
                    "model_version": root_cause_ml_advisory["model_version"],
                    "candidate_count": len(root_cause_ml_advisory["ranked_candidates"]),
                    **correlation_payload,
                },
            )
        self._append_event(
            inc_id,
            inc_id,
            "incident_detected" if res.incident_recommended else "indicator_computed",
            "platform-observer",
            f"[{res.origin_badge}] {final_reason}",
            {"status": final_status.value, "severity": final_sev.value, **correlation_payload},
        )
        for inj in injection_findings:
            self._append_event(
                inc_id,
                inc_id,
                "prompt_injection_detected",
                "input-guardrail",
                f"Quarantined injection in {inj['signal']} {inj['source_id']}: {inj['matched']}",
                {**inj, **correlation_payload},
            )
        if attr.claim:
            self._append_event(
                inc_id,
                inc_id,
                "cause_attributed",
                "attribution-engine",
                attr.claim.narrative,
                {"status": final_status.value, **correlation_payload},
            )
        elif final_status == IncidentStatus.NEEDS_REVIEW:
            self._append_event(
                inc_id,
                inc_id,
                "cause_declined",
                "attribution-engine",
                final_reason,
                {"missing_evidence": list(attr.missing_evidence), **correlation_payload},
            )
        if attr.influenced_by_corrections:
            self._append_event(
                inc_id,
                inc_id,
                "learning_influence_applied",
                "r14-correction-ranker",
                f"Applied reviewed operator corrections to {len(attr.ranked_candidates)} candidate scores",
                {
                    "correction_ids": list(attr.influenced_by_corrections),
                    "training_examples": attr.learning_example_count,
                    **correlation_payload,
                    "candidate_adjustments": [
                        {
                            "change_id": candidate.change_id,
                            "field_path": candidate.field_path,
                            "score_adjustment": candidate.learning_adjustment,
                        }
                        for candidate in attr.ranked_candidates
                        if candidate.learning_adjustment
                    ],
                },
            )

        return {
            "origin": res.origin.value,
            "origin_badge": res.origin_badge,
            "incident": inc_record,
            "sli_requests": asdict(res.sli_requests) if res.sli_requests else None,
            "sli_metrics": asdict(res.sli_metrics),
            "correlation": asdict(res.correlation),
            "attribution": asdict(attr),
        }

    def ingest_demo_telemetry(
        self,
        payload: dict[str, Any],
        request_id: str,
        principal: Principal,
    ) -> dict[str, Any]:
        service_id = str(payload["service_id"])
        if service_id not in self.slo_configs:
            raise RecordNotFoundError("service", service_id)

        change_event = payload.get("change_event")
        meta = self.fixture_repo.create_demo_dataset(
            request_id=request_id,
            service_id=service_id,
            window_minutes=int(payload["window_minutes"]),
            request_count=int(payload["request_count"]),
            error_count=int(payload["error_count"]),
            p99_latency_ms=int(payload["p99_latency_ms"]),
            response_flag=payload.get("response_flag"),
            error_message=payload.get("error_message"),
            trace_id=payload.get("trace_id"),
            change_event=change_event,
        )
        result = self.evaluate_and_record(
            meta["dataset_id"],
            service_id,
            source="fixture",
            request_id=request_id,
        )
        incident = result["incident"]
        self._append_event(
            incident["id"],
            incident["id"],
            "demo_run_completed",
            principal.email,
            "Backend completed evaluation of operator-submitted simulated telemetry",
            {
                "request_id": request_id,
                "dataset_id": meta["dataset_id"],
                "input": payload,
                "incident_id": incident["id"],
            },
        )
        return {
            **result,
            "request_id": request_id,
            "dataset_id": meta["dataset_id"],
        }

    def list_demo_runs(self) -> list[dict[str, Any]]:
        events = self.audit_store.list_events()
        incidents = {str(item["id"]): item for item in self.audit_store.list_incidents()}
        completed_runs = [
            event for event in events if event.get("event_type") == "demo_run_completed"
        ]
        runs: list[dict[str, Any]] = []
        for event in reversed(completed_runs[-25:]):
            payload = event.get("payload") or {}
            request_id = str(payload.get("request_id") or "")
            incident_id = str(payload.get("incident_id") or event.get("incident_id") or "")
            incident = incidents.get(incident_id)
            if not incident:
                continue
            linked_events = [
                {
                    "event_id": linked.get("event_id"),
                    "event_type": linked.get("event_type"),
                    "actor": linked.get("actor"),
                    "timestamp": linked.get("timestamp"),
                    "note": linked.get("note"),
                }
                for linked in events
                if linked.get("incident_id") == incident_id
                and (linked.get("payload") or {}).get("request_id") == request_id
            ]
            runs.append(
                {
                    "request_id": request_id,
                    "dataset_id": payload.get("dataset_id"),
                    "submitted_at": event.get("timestamp"),
                    "input": payload.get("input") or {},
                    "incident": {
                        "id": incident_id,
                        "service_id": incident.get("service_id"),
                        "origin_badge": incident.get("origin_badge"),
                        "status": incident.get("status"),
                        "severity": incident.get("severity"),
                        "severity_reason": incident.get("severity_reason"),
                        "attributed_cause": incident.get("attributed_cause"),
                        "missing_evidence": incident.get("missing_evidence") or [],
                    },
                    "events": linked_events,
                }
            )
        return runs

    def _get_incident_or_404(self, incident_id: str) -> dict[str, Any]:
        inc = self.audit_store.get_incident(incident_id)
        if inc is None:
            raise RecordNotFoundError("incident", incident_id)
        return inc

    def _find_target_change(self, inc: dict[str, Any]) -> tuple[ChangeEvent | None, list[ChangeEvent]]:
        ds_id = inc["dataset_id"]
        changes = self.fixture_repo.list_changes(ds_id)
        claim = inc.get("attributed_cause") or {}
        cid = claim.get("change_event_id")
        target_ev = next((c for c in changes if (c.commit_sha or c.id) == cid), None)
        return target_ev, changes

    def confirm_attribution(
        self,
        incident_id: str,
        payload: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        target_obj = str(payload.get("object_name") or (inc.get("attributed_cause") or {}).get("object_name") or inc["service_id"])
        if principal.role == "SERVICE_OWNER":
            svc_meta = next((s for s in CHALLENGE_SERVICES if s["id"] == target_obj), None)
            if target_obj not in principal.allowed_services and (not svc_meta or svc_meta["owning_team"] != principal.team):
                raise ForbiddenRoleError(f"confirm attribution for {target_obj}", f"SERVICE_OWNER ({target_obj}), SRE_ONCALL, PLATFORM_ENGINEER")

        decision = payload.get("decision", "confirm")
        if decision not in ("confirm", "decline"):
            raise InvalidInputError("Invalid attribution decision", "decision must be 'confirm' or 'decline'")
        correction_id: str | None = None
        if decision == "decline":
            if inc["status"] != IncidentStatus.NEEDS_REVIEW.value:
                assert_valid_transition(IncidentStatus(inc["status"]), IncidentStatus.NEEDS_REVIEW)
            inc["status"] = IncidentStatus.NEEDS_REVIEW.value
            inc["decision_state"] = "DECLINED_REVIEW"
            original_claim = inc.get("attributed_cause") or {}
            inc["attributed_cause"] = None
            inc["ruled_out"] = []
            self._append_event(incident_id, incident_id, "cause_declined", principal.email, str(payload.get("rationale", "Declined attribution")))
        else:
            prev_claim = inc.get("attributed_cause") or {}
            new_claim = {
                "object_kind": payload["object_kind"],
                "object_name": payload["object_name"],
                "field_path": payload["field"],
                "previous_value": payload.get("previous_value"),
                "current_value": payload.get("current_value"),
                "change_event_id": payload["change_event"],
                "ruled_out": payload.get("ruled_out", []),
                "evidence_ids": prev_claim.get("evidence_ids", []),
                "narrative": f"Confirmed by {principal.email}: {payload['object_kind']}/{payload['object_name']} {payload['field']}",
            }
            original_claim = prev_claim
            if prev_claim and (
                prev_claim.get("object_kind") != new_claim["object_kind"]
                or prev_claim.get("object_name") != new_claim["object_name"]
                or prev_claim.get("field_path") != new_claim["field_path"]
            ):
                sig = self._signal_signature(inc.get("correlation", {}).get("response_flag_counts"), inc["service_id"])
                correction_id = f"COR-{uuid.uuid4().hex[:12].upper()}"
                self.audit_store.add_correction(
                    {
                        "correction_id": correction_id,
                        "correction_type": "attribution",
                        "incident_id": incident_id,
                        "service_id": inc["service_id"],
                        "signal_signature": sig,
                        "original_json": prev_claim,
                        "corrected_json": {
                            "object_kind": new_claim["object_kind"],
                            "object_name": new_claim["object_name"],
                            "field": new_claim["field_path"],
                        },
                        "rationale": payload.get("rationale", "Operator corrected attribution"),
                        "actor": principal.email,
                        "actor_role": principal.role,
                    }
                )
                self._append_event(incident_id, incident_id, "correction_recorded", principal.email, str(payload.get("rationale", "Correction recorded")))

            inc["attributed_cause"] = new_claim
            inc["ruled_out"] = list(new_claim["ruled_out"])
            if inc["status"] in (IncidentStatus.DETECTED.value, IncidentStatus.ATTRIBUTING.value, IncidentStatus.NEEDS_REVIEW.value):
                inc["status"] = IncidentStatus.ATTRIBUTED.value
            inc["decision_state"] = "CONFIRMED"
            self._append_event(incident_id, incident_id, "cause_attributed", principal.email, new_claim["narrative"], {"status": inc["status"]})

        inc["updated_at"] = self.clock.now_utc().isoformat()
        feedback_claim = original_claim or {}
        evidence_ids = list(feedback_claim.get("evidence_ids") or [])
        correlation_evidence = (inc.get("correlation") or {}).get("evidence_items") or []
        valid_evidence_ids = {
            str(item.get("id"))
            for item in correlation_evidence
            if isinstance(item, dict) and item.get("id")
        }
        evidence_path_valid = (
            bool(evidence_ids) and all(str(evidence_id) in valid_evidence_ids for evidence_id in evidence_ids)
            if feedback_claim
            else None
        )
        attribution_correct = (
            decision == "confirm"
            and bool(feedback_claim)
            and feedback_claim.get("object_kind") == payload.get("object_kind")
            and feedback_claim.get("object_name") == payload.get("object_name")
            and feedback_claim.get("field_path") == payload.get("field")
            if feedback_claim
            else None
        )
        sig = self._signal_signature(inc.get("correlation", {}).get("response_flag_counts"), inc["service_id"])
        feedback = {
            "feedback_id": f"LEARN-{uuid.uuid4().hex[:12].upper()}",
            "incident_id": incident_id,
            "service_id": inc["service_id"],
            "signal_signature": sig,
            "attribution_correct": attribution_correct,
            "correct_abstention": payload.get("abstention_correct") if decision == "decline" else None,
            "evidence_path_valid": evidence_path_valid,
            "correction_id": correction_id if decision == "confirm" else None,
            "initial_prediction": {
                "object_kind": feedback_claim.get("object_kind"),
                "object_name": feedback_claim.get("object_name"),
                "field_path": feedback_claim.get("field_path"),
                "evidence_ids": evidence_ids,
                "abstained": not bool(feedback_claim),
            },
            "operator_decision": decision,
            "operator_rationale": str(payload.get("rationale", "")),
            "actor": principal.email,
        }
        self.audit_store.add_learning_feedback(feedback)
        self._append_event(
            incident_id,
            incident_id,
            "learning_feedback_recorded",
            principal.email,
            "Recorded operator-reviewed R14 outcome labels",
            feedback,
        )
        self.audit_store.save_incident(inc)
        return inc

    def patch_incident(self, incident_id: str, payload: dict[str, Any], principal: Principal) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        if payload.get("severity"):
            try:
                sev_enum = Severity(str(payload["severity"]))
            except ValueError as exc:
                raise InvalidInputError("Invalid severity value", f"Allowed: {[s.value for s in Severity]}") from exc
            inc["severity"] = sev_enum.value
            inc["severity_reason"] = str(payload.get("severity_reason") or "Updated by operator")
            self._append_event(incident_id, incident_id, "severity_changed", principal.email, inc["severity_reason"], {"severity": inc["severity"]})

        target_status_raw = payload.get("status")
        if target_status_raw:
            cur = IncidentStatus(inc["status"])
            try:
                tgt = IncidentStatus(str(target_status_raw))
            except ValueError as exc:
                raise InvalidInputError("Invalid incident status", f"Allowed: {[s.value for s in IncidentStatus]}") from exc
            assert_valid_transition(cur, tgt)
            if cur == IncidentStatus.RESOLVED and tgt == IncidentStatus.ATTRIBUTING:
                inc["reopened_count"] += 1
                inc["recovery_verified"] = False
                inc["cause_removed"] = False
                inc["symptom_resolved"] = False
                inc["decision_state"] = "REOPENED"
                self._append_event(incident_id, incident_id, "incident_reopened", principal.email, str(payload.get("reason", "Reopened")), {"status": tgt.value})
            elif cur == IncidentStatus.ESCALATED and tgt == IncidentStatus.PLANNING:
                inc["decision_state"] = "RESUMED"
            inc["status"] = tgt.value

        inc["updated_at"] = self.clock.now_utc().isoformat()
        self.audit_store.save_incident(inc)
        return inc

    def create_plan(self, incident_id: str, payload: dict[str, Any], principal: Principal) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        cur = IncidentStatus(inc["status"])
        if cur != IncidentStatus.PLANNING:
            assert_valid_transition(cur, IncidentStatus.PLANNING)
            inc["status"] = IncidentStatus.PLANNING.value

        target_ev, changes = self._find_target_change(inc)
        claim = inc.get("attributed_cause") or {}
        target_str = f"{claim.get('object_kind', 'DestinationRule')}/{claim.get('object_name', inc['service_id'])}"
        patch_plan = build_field_level_patch_plan(target_ev, changes)
        if inc.get("dataset_id") and self.fixture_repo.get_dataset_meta(inc["dataset_id"]):
            rem_attempt = self.fixture_repo.get_dataset_meta(inc["dataset_id"])["context"].get("remediation_attempt", {})
            if rem_attempt.get("applied_value") == "0":
                patch_plan["to_value"] = "0"

        self._sync_runtime_controls()
        exec_mode = str(payload.get("execution_mode") or ("git_pr" if self.active_adapters["remediation"] == "git_pr" else "out_of_band"))
        ladder_actions = build_ordered_ladder_candidates(
            tuple(inc["correlation"].get("detected_failure_modes", ())),
            target_str,
            patch_plan,
        )
        chosen = next((a for a in ladder_actions if a["ladder_level"] == "roll_back"), ladder_actions[0])

        meta = self.fixture_repo.get_dataset_meta(inc["dataset_id"])
        ctx_dict = meta.get("context", {}) if meta else {}
        now_dt = self._dataset_decision_clock(meta)
        safety_req = SafetyActionRequest(
            action=chosen["action"],
            ladder_level=LadderLevel(chosen["ladder_level"]),
            target=target_str,
            idempotency_key=f"plan-preview-{incident_id}",
            idempotency_class=IdempotencyClass(chosen["idempotency_class"]),
            reversible=bool(chosen["reversible"]),
            blast_radius_services=tuple(inc["blast_radius"].get("affected_services", [inc["service_id"]])),
            execution_mode=exec_mode,
        )
        safety_res = self.safety_chain.evaluate(
            safety_req,
            SafetyContext(
                now_utc=now_dt,
                current_status=IncidentStatus.PLANNING,
                autonomy_level=AutonomyLevel.L0 if self.kill_switch else AutonomyLevel(inc["autonomy_level"]),
                kill_switch=self.kill_switch,
                human_approved=False,
                target_change=target_ev,
                controllers=tuple(ctx_dict.get("controllers", ())),
                sync_windows=tuple(ctx_dict.get("sync_windows", ())),
            ),
        )

        impact = simulate_remediation_impact(
            ladder_level=LadderLevel(chosen["ladder_level"]),
            observed_error_rate=float(inc["sli_summary"].get("user_visible_error_rate", 0.0)),
            observed_rps=100.0,
            p99_latency_ms=float(inc["sli_summary"].get("p99_latency_ms", 55.0)),
            affected_services=tuple(inc["blast_radius"].get("affected_services", [inc["service_id"]])),
            risks=(safety_res.blocking_reason,) if safety_res.blocking_reason else (),
        )

        self._plan_seq += 1
        plan_id = f"PLAN-{self._plan_seq:03d}"
        if self.audit_store.get_plan(plan_id) is not None:
            plan_id = f"PLAN-{uuid.uuid4().hex[:6].upper()}"
        req_appr = not safety_res.allowed
        plan_record = {
            "id": plan_id,
            "incident_id": incident_id,
            "ladder_level": chosen["ladder_level"],
            "execution_mode": exec_mode,
            "patch_plan": patch_plan,
            "actions": ladder_actions,
            "chosen_action": chosen,
            "idempotency_class": chosen["idempotency_class"],
            "reversibility": "reversible" if chosen["reversible"] else "irreversible",
            "blast_radius": inc["blast_radius"],
            "safety_chain": [asdict(d) for d in safety_res.decisions],
            "blocking_guard": safety_res.blocking_guard,
            "blocking_reason": safety_res.blocking_reason,
            "impact_estimate": {**asdict(impact), "origin_badge": impact.origin.ui_badge},
            "requires_approval": req_appr,
            "approval_state": "PENDING" if req_appr else "NOT_REQUIRED",
            "approved_by": None,
            "created_at": self.clock.now_utc().isoformat(),
        }
        self.audit_store.save_plan(plan_record)
        inc["latest_plan_id"] = plan_id
        inc["status"] = IncidentStatus.AWAITING_APPROVAL.value if req_appr else IncidentStatus.EXECUTING.value
        inc["updated_at"] = self.clock.now_utc().isoformat()
        self.audit_store.save_incident(inc)

        self._append_event(plan_id, incident_id, "plan_proposed", principal.email, f"Proposed {chosen['ladder_level']} ({exec_mode})", {"status": inc["status"]})
        if req_appr:
            self._append_event(plan_id, incident_id, "approval_requested", principal.email, safety_res.blocking_reason or "Human approval required")

        return {"incident": inc, "plan": plan_record}

    def approve_plan(self, incident_id: str, payload: dict[str, Any], principal: Principal) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        if IncidentStatus(inc["status"]) in (IncidentStatus.RESOLVED, IncidentStatus.VERIFYING):
            raise InvalidStateTransitionError(inc["status"], "APPROVAL")
        plan_id = payload["plan_id"]
        plan = self._get_plan_or_404(incident_id, plan_id)
        decision = payload["decision"]
        if decision not in ("approve", "edit_and_approve", "reject", "escalate"):
            raise InvalidInputError(
                "Invalid approval decision",
                "decision must be one of: approve, edit_and_approve, reject, escalate",
            )
        rationale = str(payload.get("rationale") or "")

        cur_approval = plan["approval_state"]
        if cur_approval not in ("PENDING", "NOT_REQUIRED"):
            same_approve = decision in ("approve", "edit_and_approve") and cur_approval in ("APPROVED", "EDITED_APPROVED")
            same_other = decision.upper() == cur_approval
            if same_approve or same_other:
                self._append_event(
                    plan_id,
                    incident_id,
                    "approval_replayed",
                    principal.email,
                    f"Duplicate approval '{decision}' suppressed; original state {cur_approval} preserved",
                    {"duplicate_approval": True, "approved_by": plan.get("approved_by")},
                )
                return {"incident": inc, "plan": plan, "duplicate_approval": True}
            raise InvalidStateTransitionError(cur_approval, decision.upper())

        if decision in ("approve", "edit_and_approve"):
            if decision == "edit_and_approve" and payload.get("edited_actions"):
                original_actions = list(plan.get("actions", []))
                plan["actions"] = payload["edited_actions"]
                plan["approval_state"] = "EDITED_APPROVED"
                self.audit_store.add_correction(
                    {
                        "correction_id": f"COR-{len(self.audit_store.list_all_corrections()) + 1:03d}",
                        "incident_id": incident_id,
                        "correction_type": "plan",
                        "service_id": inc["service_id"],
                        "signal_signature": f"plan:{inc['service_id']}",
                        "original_json": {"actions": original_actions},
                        "corrected_json": {"actions": payload["edited_actions"]},
                        "rationale": rationale,
                        "actor": principal.email,
                        "actor_role": principal.role,
                    }
                )
                self._append_event(plan_id, incident_id, "correction_recorded", principal.email, f"Plan edited before approval: {rationale}")
            else:
                plan["approval_state"] = "APPROVED"
            plan["approved_by"] = principal.email
            plan["approval_rationale"] = rationale
            inc["decision_state"] = "APPROVED"
            if inc["status"] == IncidentStatus.AWAITING_APPROVAL.value:
                inc["status"] = IncidentStatus.EXECUTING.value
            self.audit_store.enqueue_outbox(incident_id, "notify", {"incident_id": incident_id, "plan_id": plan_id, "decision": decision})
        elif decision == "reject":
            plan["approval_state"] = "REJECTED"
            inc["status"] = IncidentStatus.NEEDS_REVIEW.value
            inc["decision_state"] = "REJECTED"
            self._append_event(plan_id, incident_id, "action_refused", principal.email, f"Plan rejected: {rationale}")
        elif decision == "escalate":
            plan["approval_state"] = "BLOCKED"
            inc["status"] = IncidentStatus.ESCALATED.value
            inc["decision_state"] = "ESCALATED"
            self._append_event(plan_id, incident_id, "incident_escalated", principal.email, f"Escalated during approval: {rationale}")

        self.audit_store.save_plan(plan)
        inc["updated_at"] = self.clock.now_utc().isoformat()
        self.audit_store.save_incident(inc)
        return {"incident": inc, "plan": plan}

    def execute_action_step_4_5(
        self,
        incident_id: str,
        payload: dict[str, Any],
        principal: Principal,
    ) -> tuple[int, dict[str, Any]]:
        """Executes steps 4-5 of §12 validation order (Steps 1-3 already checked before auth)."""
        self._sync_runtime_controls()
        inc = self._get_incident_or_404(incident_id)
        plan = self._get_plan_or_404(incident_id, payload["plan_id"])

        cur_status = IncidentStatus(inc["status"])
        if cur_status not in (IncidentStatus.PLANNING, IncidentStatus.AWAITING_APPROVAL, IncidentStatus.EXECUTING):
            raise InvalidStateTransitionError(cur_status.value, IncidentStatus.EXECUTING.value)

        target_ev, _ = self._find_target_change(inc)
        meta = self.fixture_repo.get_dataset_meta(inc["dataset_id"])
        ctx_dict = meta.get("context", {}) if meta else {}
        now_dt = self._dataset_decision_clock(meta)
        human_approved = plan["approval_state"] in ("APPROVED", "EDITED_APPROVED")

        ladder = LadderLevel.ROLL_BACK if "roll" in payload["action"] or "revert" in payload["action"] else LadderLevel.CIRCUIT_BREAK
        safety_req = SafetyActionRequest(
            action=payload["action"],
            ladder_level=ladder,
            target=payload["target"],
            idempotency_key=payload["idempotency_key"],
            idempotency_class=IdempotencyClass(plan["idempotency_class"]),
            reversible=True,
            blast_radius_services=tuple(inc["blast_radius"].get("affected_services", [inc["service_id"]])),
            execution_mode=plan["execution_mode"],
        )
        safety_res = self.safety_chain.evaluate(
            safety_req,
            SafetyContext(
                now_utc=now_dt,
                current_status=cur_status,
                autonomy_level=AutonomyLevel.L0 if self.kill_switch else AutonomyLevel(inc["autonomy_level"]),
                kill_switch=self.kill_switch,
                human_approved=human_approved,
                target_change=target_ev,
                controllers=tuple(ctx_dict.get("controllers", ())),
                sync_windows=tuple(ctx_dict.get("sync_windows", ())),
            ),
        )
        if not safety_res.allowed and safety_res.error is not None:
            self._append_event(
                payload["action_id"],
                incident_id,
                "action_refused",
                principal.email,
                f"[{safety_res.blocking_guard}] {safety_res.blocking_reason}",
                {"guard": safety_res.blocking_guard},
            )
            raise safety_res.error

        # Execute Saga (or non-mutating Dry-Run preview)
        port = self._active_remediation_port()
        patch_params = dict(plan["patch_plan"])
        if plan["execution_mode"] == "git_pr":
            steps = [("open_revert_pr", patch_params), ("controller_sync", {"app": "infra-mesh"})]
        else:
            steps = [(payload["action"], patch_params)]

        if bool(payload.get("dry_run", False)):
            dry_steps = []
            all_ok = True
            for step_name, params in steps:
                dry_out = port.dry_run(step_name, payload["target"], params)
                all_ok = all_ok and bool(dry_out.get("ok", True))
                dry_steps.append({"step": step_name, "target": payload["target"], "params": params, "dry_run": dry_out})
            dry_saga = {
                "succeeded": all_ok,
                "dry_run": True,
                "escalated": False,
                "steps": dry_steps,
                "compensations_executed": [],
            }
            self._append_event(
                payload["action_id"],
                incident_id,
                "indicator_computed",
                principal.email,
                f"[DRY-RUN] Previewed {payload['action']} on {payload['target']} ({len(dry_steps)} step(s) validated; state unchanged)",
                {"dry_run": True, "saga": dry_saga},
            )
            return 200, {"replayed": False, "dry_run": True, "incident": inc, "saga": dry_saga}

        saga_res = execute_remediation_saga(steps, payload["target"], port, payload["idempotency_key"])
        if saga_res["succeeded"]:
            inc["status"] = IncidentStatus.VERIFYING.value
            inc["processing_state"] = "EXECUTED"
            self._append_event(
                payload["action_id"],
                incident_id,
                "action_executed",
                principal.email,
                f"Executed {payload['action']} on {payload['target']}",
                {"status": IncidentStatus.VERIFYING.value, "saga": saga_res},
            )
        else:
            inc["status"] = IncidentStatus.ESCALATED.value
            inc["decision_state"] = "ESCALATED"
            self._append_event(
                payload["action_id"],
                incident_id,
                "incident_escalated",
                principal.email,
                f"Remediation failed at {saga_res.get('failed_step')}: {saga_res.get('failure_reason')}",
                {"status": IncidentStatus.ESCALATED.value, "saga": saga_res},
            )

        inc["updated_at"] = self.clock.now_utc().isoformat()
        self.audit_store.save_incident(inc)
        self.audit_store.enqueue_outbox(incident_id, "verify_recovery", {"incident_id": incident_id, "action_id": payload["action_id"]})
        response_body = {"replayed": False, "incident": inc, "saga": saga_res}
        self.audit_store.save_idempotency(
            {
                "idempotency_key": payload["idempotency_key"],
                "incident_id": incident_id,
                "action_id": payload["action_id"],
                "actor_id": principal.email,
                "status_code": 200,
                "response_json": response_body,
                "replay_count": 0,
            }
        )
        return 200, response_body

    def verify_incident(self, incident_id: str, payload: dict[str, Any], principal: Principal) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        if IncidentStatus(inc["status"]) != IncidentStatus.VERIFYING:
            raise InvalidStateTransitionError(inc["status"], IncidentStatus.VERIFYING.value)

        split = verify_recovery_split(
            cause_removed=bool(payload["cause_removed"]),
            symptom_resolved=bool(payload["symptom_resolved"]),
            retry_amp=float(inc["blast_radius"].get("load_amplification", 1.0)),
        )
        inc["cause_removed"] = split["cause_removed"]
        inc["symptom_resolved"] = split["symptom_resolved"]
        inc["recovery_verified"] = split["verified"]
        inc["status"] = split["next_status"]
        if split["verified"] and inc.get("transactions"):
            tx = dict(inc["transactions"])
            newly_recovered = int(tx.get("failed", 0)) + int(tx.get("stuck", 0))
            tx["failed"] = 0
            tx["stuck"] = 0
            tx["pending"] = 0
            tx["recovered"] = int(tx.get("recovered", 0)) + newly_recovered
            inc["transactions"] = tx
            meta = self.fixture_repo.get_dataset_meta(inc["dataset_id"])
            if meta and "transactions" in meta:
                meta["transactions"] = dict(tx)
        inc["updated_at"] = self.clock.now_utc().isoformat()
        self.audit_store.save_incident(inc)

        ev_type = "recovery_verified" if split["verified"] else ("incident_escalated" if split["next_status"] == IncidentStatus.ESCALATED.value else "indicator_computed")
        self._append_event(incident_id, incident_id, ev_type, principal.email, split["note"], split)
        return {**split, "incident": inc}

    def close_incident(self, incident_id: str, payload: dict[str, Any], principal: Principal) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        assert_can_close(IncidentStatus(inc["status"]), bool(inc.get("recovery_verified")), incident_id)

        consumed = float(inc.get("error_budget_consumed", 0.0))
        svc = inc["service_id"]
        self.service_budgets[svc] = max(0.0, self.service_budgets.get(svc, 1.0) - consumed)
        inc["error_budget_remaining"] = self.service_budgets[svc]
        inc["status"] = IncidentStatus.RESOLVED.value
        inc["decision_state"] = "CLOSED"
        now_iso = self.clock.now_utc().isoformat()
        inc["closed_at"] = now_iso
        inc["updated_at"] = now_iso
        inc["closures"].append(
            {
                "closed_by": principal.email,
                "closed_at": now_iso,
                "summary": str(payload.get("summary") or "Verified recovery closure"),
                "budget_consumed": consumed,
            }
        )
        self.audit_store.save_incident(inc)
        self._append_event(
            incident_id,
            incident_id,
            "incident_resolved",
            principal.email,
            f"Closed by {principal.email}; error budget consumed={consumed:.4%}",
            {"status": IncidentStatus.RESOLVED.value, "budget_consumed": consumed},
        )
        return {"incident": inc}

    def reasoning_status(self) -> dict[str, Any]:
        self._sync_runtime_controls()
        return {
            "active_adapter": self.active_adapters.get("reasoning", "cascade"),
            "providers": probe_reasoning_providers(self.agent_raw),
        }

    def analyze_incident(
        self,
        incident_id: str,
        principal: Principal,
        mode_override: str | None = None,
        fault_id: str | None = None,
    ) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        ds_id = inc["dataset_id"]
        svc = inc["service_id"]
        meta = self.fixture_repo.get_dataset_meta(ds_id)
        use_live = meta is None
        m_port, l_port, t_port, _ = self._ports_for_source("live" if use_live else "fixture")

        metrics = m_port.list_metrics(ds_id, svc)
        logs = l_port.list_logs(ds_id)
        spans = t_port.list_spans(ds_id)
        changes = self.fixture_repo.list_changes(ds_id) if not use_live else []
        target_ev, all_changes = self._find_target_change(inc)

        valid_ids = sorted(
            {m.id for m in metrics}
            | {lg.id for lg in logs}
            | {sp.id for sp in spans}
            | {c.id for c in changes}
            | {c.commit_sha for c in changes if c.commit_sha}
            | {str(ev["id"]) for ev in inc.get("correlation", {}).get("evidence_items", []) if ev.get("id")}
        )
        sig = self._signal_signature(inc.get("correlation", {}).get("response_flag_counts"), svc)
        prior_corrs = self.audit_store.list_corrections(sig)
        patch_plan = build_field_level_patch_plan(target_ev, all_changes) if target_ev else {}
        exec_mode = "git_pr" if self.active_adapters.get("remediation") == "git_pr" else "simulated"
        mode = mode_override or self.active_adapters.get("reasoning", "cascade")

        if mode == "fault":
            # Ensure Scenario A baseline IDs (MET-A4, LOG-A1, SPN-A3, CFG-014) are present when running Scenario R
            sc_a = self.fixture_repo.get_dataset_meta("scenario-A-corrected")
            if sc_a is not None:
                base_ids = (
                    {m.id for m in self.fixture_repo.list_metrics("scenario-A-corrected")}
                    | {lg.id for lg in self.fixture_repo.list_logs("scenario-A-corrected")}
                    | {sp.id for sp in self.fixture_repo.list_spans("scenario-A-corrected")}
                    | {c.id for c in self.fixture_repo.list_changes("scenario-A-corrected")}
                )
                valid_ids = sorted(set(valid_ids) | base_ids)

        prompt_payload = {
            "incident_id": incident_id,
            "service_id": svc,
            "origin_badge": inc["origin_badge"],
            "severity": inc["severity"],
            "certainty_level": inc["certainty_level"],
            "detected_failure_modes": inc.get("correlation", {}).get("detected_failure_modes", []),
            "valid_evidence_ids": valid_ids,
            "attributed_cause": inc.get("attributed_cause"),
            "suggested_patch": patch_plan,
            "execution_mode": exec_mode,
            "autonomy_level": inc["autonomy_level"],
            "kill_switch": self.kill_switch,
            "prior_corrections": prior_corrs,
        }
        analysis = self.reasoning_cascade.analyze_incident(
            prompt_payload,
            mode=mode,
            fault_id=fault_id,
            role=principal.role,
        )
        analysis["origin_badge"] = inc["origin_badge"]
        analysis["prior_corrections_applied"] = [str(c.get("correction_id")) for c in prior_corrs if c.get("correction_id")]
        inc["reasoning_trace"] = analysis
        inc["updated_at"] = self.clock.now_utc().isoformat()
        self.audit_store.save_incident(inc)

        self.audit_store.save_trajectory_step(
            incident_id,
            TrajectoryStep(
                step_index=self.audit_store.next_trajectory_step_index(incident_id),
                agent_role=principal.role,
                provider_used=str(analysis["provider_used"]),
                input_digest=f"{ds_id}:{svc}:{mode}",
                reasoning_summary=f"provider={analysis['provider_used']} blocked={analysis['blocked_by_guardrails']}",
                tool_name=f"reasoning:{analysis['provider_used']}",
                arguments={"mode": mode, "fault_id": fault_id},
                result={"blocked": analysis["blocked_by_guardrails"], "proposal": analysis.get("structured_proposal")},
                guardrail_decisions=tuple(analysis.get("guardrail_checks", [])),
                duration_ms=int(sum(a.get("latency_ms", 0) for a in analysis.get("cascade_attempts", []))),
            ),
        )
        self._append_event(
            incident_id,
            incident_id,
            "guardrail_rejected" if analysis["blocked_by_guardrails"] else "indicator_computed",
            f"reasoning:{analysis['provider_used']}",
            f"Reasoning via {analysis['provider_used']} ({analysis['model_used']}) blocked={analysis['blocked_by_guardrails']}",
            {"cascade_attempts": analysis["cascade_attempts"], "blocked": analysis["blocked_by_guardrails"]},
        )
        self.audit_store.enqueue_outbox(incident_id, "run_agent", {"incident_id": incident_id, "provider": analysis["provider_used"]})
        return {"incident": inc, "analysis": analysis}

    def toggle_kill_switch(self, enabled: bool, principal: Principal) -> dict[str, Any]:
        self._sync_runtime_controls()
        self.kill_switch = enabled
        new_level = AutonomyLevel.L0.value if enabled else self.default_autonomy.value
        self.audit_store.save_runtime_controls(
            self.kill_switch, self.default_autonomy.value, self.active_adapters, updated_by=principal.email
        )
        for inc in self.audit_store.list_incidents():
            if inc["status"] not in (IncidentStatus.RESOLVED.value,):
                inc["autonomy_level"] = new_level
                self.audit_store.save_incident(inc)
        self._append_event("runtime-controls", "GLOBAL", "severity_changed", principal.email, f"Kill switch set to {enabled} (autonomy={new_level})")
        return {"kill_switch": self.kill_switch, "autonomy_level": new_level}

    def swap_adapters(self, updates: dict[str, str], principal: Principal) -> dict[str, str]:
        self._sync_runtime_controls()
        for k, v in updates.items():
            self.active_adapters[k] = v
        self.audit_store.save_runtime_controls(
            self.kill_switch, self.default_autonomy.value, self.active_adapters, updated_by=principal.email
        )
        self._append_event(
            "runtime-controls",
            "GLOBAL",
            "indicator_computed",
            principal.email,
            f"Swapped active adapters: {updates}",
            {"active_adapters": dict(self.active_adapters)},
        )
        return dict(self.active_adapters)

    def calibration_summary(self) -> dict[str, Any]:
        incs = self.audit_store.list_incidents()
        corrs = self.audit_store.list_all_corrections()
        feedback = self.audit_store.list_learning_feedback()
        evs = self.audit_store.list_events()
        metrics = compute_calibration_metrics(incs, corrs, evs, feedback)
        ranker = OperatorCorrectionRanker.train(corrs)
        return {
            "metrics": metrics,
            "corrections": corrs,
            "learning_feedback": feedback,
            "learning_model": {
                "name": "operator-correction logistic ranker",
                "training_corrections": len(ranker.correction_ids),
                "training_examples": ranker.example_count,
                "latest_adjustments": [
                    event.get("payload", {})
                    for event in evs
                    if event.get("event_type") == "learning_influence_applied"
                ][-5:],
            },
        }

    def admin_telemetry(self) -> dict[str, Any]:
        self._sync_runtime_controls()
        incs = self.audit_store.list_incidents()
        evs = self.audit_store.list_events()
        hbs = self.audit_store.list_worker_heartbeats()
        q = self.audit_store.queue_stats()
        alerts = evaluate_platform_alerts(incs, evs, hbs, q, self.clock.now_utc())
        sec_types = {"prompt_injection_detected", "guardrail_blocked", "action_refused"}
        sec_feed = [e for e in reversed(evs) if e.get("event_type") in sec_types][:30]
        return {
            "instance_id": os.getenv("INSTANCE_ID", "api-local"),
            "active_adapters": self.active_adapters,
            "kill_switch": self.kill_switch,
            "http": self.meta_telemetry.status_summary(),
            "endpoints": self.meta_telemetry.endpoint_stats(),
            "worker_heartbeats": hbs,
            "outbox_queue": q,
            "alerts": alerts,
            "circuit_breakers": {
                "prometheus": self.prom_adapter.breaker.status_dict(),
                "loki": self.loki_adapter.breaker.status_dict(),
                "tempo": self.tempo_adapter.breaker.status_dict(),
                "ollama": self.reasoning_cascade.ollama.breaker.status_dict(),
            },
            "security_feed": sec_feed,
        }

    def export_prometheus_metrics(self) -> bytes:
        incs = self.audit_store.list_incidents()
        evs = self.audit_store.list_events()
        hbs = self.audit_store.list_worker_heartbeats()
        q = self.audit_store.queue_stats()
        alerts = evaluate_platform_alerts(incs, evs, hbs, q, self.clock.now_utc())
        active_cnt = sum(1 for i in incs if i.get("status") != IncidentStatus.RESOLVED.value)
        firing_cnt = sum(1 for a in alerts if a.get("state") == "FIRING")
        return self.meta_telemetry.export_prometheus(active_cnt, firing_cnt, int(q.get("pending_count", 0)))

    def pir_for_incident(self, incident_id: str) -> dict[str, Any]:
        inc = self._get_incident_or_404(incident_id)
        evs = self.audit_store.list_events(incident_id)
        plans = self.audit_store.list_plans_for_incident(incident_id)
        cal = self.calibration_summary()["metrics"]
        return render_pir_bundle(inc, evs, plans, cal)

    def incident_timeline_series(self, incident_id: str, buckets: int = 30) -> dict[str, Any]:
        """Build time-series buckets (error split, latency, scrape gaps, resets) + causal change markers."""
        inc = self._get_incident_or_404(incident_id)
        ds_id = str(inc["dataset_id"])
        svc = str(inc["service_id"])
        meta = self.fixture_repo.get_dataset_meta(ds_id)
        use_live = meta is None
        m_port, _, _, _ = self._ports_for_source("live" if use_live else "fixture")

        reqs = m_port.list_requests(ds_id, svc)
        mets = m_port.list_metrics(ds_id, svc)
        changes = self.fixture_repo.list_changes(ds_id) if not use_live else []

        points: list[dict[str, Any]] = []
        resolution = "10s"

        if reqs:
            min_ts = min(r.ts_utc for r in reqs)
            max_ts = max(r.ts_utc for r in reqs)
            span_s = max((max_ts - min_ts).total_seconds() + 1.0, float(buckets))
            step_s = span_s / buckets
            resolution = f"{max(1, round(step_s))}s"

            grouped: list[list[Any]] = [[] for _ in range(buckets)]
            for r in reqs:
                idx = min(buckets - 1, max(0, int((r.ts_utc - min_ts).total_seconds() / step_s)))
                grouped[idx].append(r)

            for b_idx, b_reqs in enumerate(grouped):
                b_ts = min_ts.timestamp() + b_idx * step_s
                ts_iso = datetime.fromtimestamp(b_ts, tz=UTC).isoformat()
                raw_tot = len(b_reqs)
                raw_err = sum(1 for r in b_reqs if r.outcome == "error")
                uv_reqs = [r for r in b_reqs if not r.is_canary and not r.mesh_rejected and r.attempt_number <= 1]
                uv_tot = len(uv_reqs)
                uv_err = sum(1 for r in uv_reqs if r.outcome == "error")
                lats = sorted(r.latency_ms for r in (uv_reqs or b_reqs))
                p99 = float(lats[min(len(lats) - 1, int(0.99 * len(lats)))]) if lats else 0.0
                points.append(
                    {
                        "ts": ts_iso,
                        "label": datetime.fromtimestamp(b_ts + 6 * 3600, tz=UTC).strftime("%H:%M:%S"),
                        "raw_error_rate": round(raw_err / max(raw_tot, 1), 4),
                        "user_visible_error_rate": round(uv_err / max(uv_tot, 1), 4),
                        "p99_latency_ms": round(p99, 1),
                        "requests": raw_tot,
                        "scrape_gap": False,
                        "counter_reset": False,
                    }
                )
        else:
            resolution = "1m (last 60m of 72h)"
            series_mets = [m for m in mets if m.series_points and m.metric_type != "gauge"]
            n_pts = max((len(m.series_points) for m in series_mets), default=0)
            tail_len = min(60, n_pts)
            if tail_len > 0:
                start_i = n_pts - tail_len
                ref_pts = series_mets[0].series_points
                ok_d = [0.0] * tail_len
                err_d = [0.0] * tail_len
                gaps = [False] * tail_len
                resets = [False] * tail_len
                le300_d = [0.0] * tail_len
                cnt_d = [0.0] * tail_len

                for m in series_mets:
                    pts = m.series_points
                    if len(pts) < n_pts:
                        continue
                    labels = m.labels
                    if m.name == "istio_requests_total" and "pod" in labels:
                        continue
                    if m.name == "istio_requests_total" and labels.get("route") == "/v1/payments/payout":
                        continue

                    prev_val = pts[start_i - 1][1] if start_i > 0 else None
                    for local_i in range(tail_len):
                        _, cur_val = pts[start_i + local_i]
                        if cur_val is None:
                            gaps[local_i] = True
                            continue
                        if prev_val is None:
                            delta = 0.0
                        elif cur_val < prev_val:
                            resets[local_i] = True
                            delta = float(cur_val)
                        else:
                            delta = float(cur_val - prev_val)
                        prev_val = cur_val

                        if (
                            m.name == "istio_requests_total"
                            and labels.get("destination_service") == svc
                            and labels.get("reporter") == "destination"
                            and labels.get("response_code") == "200"
                        ):
                            ok_d[local_i] += delta
                        elif m.name == "istio_requests_total" and (
                            (labels.get("source_workload") == svc and str(labels.get("response_code", "")).startswith("5"))
                            or (labels.get("destination_service") == svc and labels.get("response_code") == "500")
                        ):
                            err_d[local_i] += delta
                        elif m.name == "istio_request_duration_milliseconds_bucket" and labels.get("le") == "300":
                            le300_d[local_i] += delta
                        elif m.name == "istio_request_duration_milliseconds_count":
                            cnt_d[local_i] += delta

                for local_i in range(tail_len):
                    ts_dt = ref_pts[start_i + local_i][0]
                    tot = ok_d[local_i] + err_d[local_i]
                    err_r = err_d[local_i] / max(tot, 1.0)
                    slow_share = 1.0 - (le300_d[local_i] / cnt_d[local_i]) if cnt_d[local_i] > 0 else 0.0
                    est_p99 = round(55.0 + max(0.0, slow_share) * 850.0, 1)
                    points.append(
                        {
                            "ts": ts_dt.isoformat(),
                            "label": (ts_dt.astimezone(UTC)).strftime("%H:%M"),
                            "raw_error_rate": round(err_r, 4),
                            "user_visible_error_rate": round(err_r, 4),
                            "p99_latency_ms": est_p99,
                            "requests": round(tot),
                            "scrape_gap": gaps[local_i],
                            "counter_reset": resets[local_i],
                        }
                    )

        attributed_id = (inc.get("attributed_cause") or {}).get("change_event_id")
        markers = [
            {
                "id": c.commit_sha or c.id,
                "source": c.source,
                "object_label": f"{c.object_kind or c.source}/{c.object_name or 'config'}",
                "field_path": c.field_path,
                "occurred_at": c.occurred_at.isoformat(),
                "synced_at": c.synced_at.isoformat() if c.synced_at else None,
                "is_emergency": bool(c.is_emergency or c.change_record_id),
                "is_attributed_cause": (c.commit_sha or c.id) == attributed_id,
                "summary": f"{c.previous_value or '?'} -> {c.current_value or '?'}" if c.field_path else c.message[:60],
            }
            for c in changes
        ]
        sli_sum = inc.get("sli_summary") or {}
        return {
            "incident_id": incident_id,
            "dataset_id": ds_id,
            "origin_badge": inc["origin_badge"],
            "resolution": resolution,
            "points": points,
            "change_markers": markers,
            "series_diagnostics": {
                "scrape_gap_detected": bool(sli_sum.get("scrape_gap_detected", False)),
                "scrape_gap_minutes": int(sli_sum.get("scrape_gap_minutes", 0)),
                "counter_resets_detected": int(sli_sum.get("counter_resets_detected", 0)),
            },
        }
