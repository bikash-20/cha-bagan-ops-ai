"""Fixture & Fault-Injection Telemetry Repository implementing MetricsQuery, LogQuery, TraceQuery, ChangeEventPort."""

from __future__ import annotations

import json
import random
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from adapters.telemetry.acl import (
    compute_obs_key,
    parse_change_events,
    parse_compact_requests,
    parse_otlp_payload,
    parse_part1_logs_and_spans,
    parse_part1_metrics,
    parse_part2_counters,
)
from domain_core.models import (
    ChangeEvent,
    LogLine,
    MetricSeries,
    RequestObservation,
    TelemetryOrigin,
    TraceSpan,
)


class FixtureTelemetryRepository:
    """In-memory repository for fixtures and [SIMULATED] fault-injection runs with obs_key deduplication."""

    def __init__(self, fixtures_dir: Path) -> None:
        self._fixtures_dir = fixtures_dir
        self._lock = threading.RLock()
        self._datasets: dict[str, dict[str, Any]] = {}
        self._requests: dict[str, dict[str, RequestObservation]] = {}
        self._requests_by_svc: dict[tuple[str, str], list[RequestObservation]] = {}
        self._metrics: dict[str, dict[str, MetricSeries]] = {}
        self._logs: dict[str, dict[str, LogLine]] = {}
        self._spans: dict[str, dict[str, TraceSpan]] = {}
        self._changes: dict[str, list[ChangeEvent]] = {}

    def get_dataset_meta(self, dataset_id: str) -> dict[str, Any] | None:
        meta = self._datasets.get(dataset_id)
        if meta is not None:
            return meta
        # Auto-rehydrate deterministic fixture dataset IDs across HA replicas or restarts
        try:
            if dataset_id.startswith("variant-"):
                return self.load_scenario("I", variant=dataset_id.removeprefix("variant-"), dataset_id=dataset_id)
            if dataset_id.startswith("scenario-"):
                tail = dataset_id.removeprefix("scenario-")
                if "-" in tail:
                    scen, mode = tail.split("-", 1)
                    if mode in ("corrected", "raw", "part1", "live"):
                        return self.load_scenario(scen, reading_mode=mode, dataset_id=dataset_id)
                elif len(tail) == 1:
                    return self.load_scenario(tail, dataset_id=dataset_id)
            if dataset_id.startswith("sim-"):
                return self._rehydrate_sim_dataset(dataset_id)
        except FileNotFoundError:
            return None
        return None

    def _rehydrate_sim_dataset(self, dataset_id: str) -> dict[str, Any] | None:
        """Deterministically reconstruct synthetic fault-injection dataset across HA replicas."""
        if "--" in dataset_id:
            parts = dataset_id.removeprefix("sim-").split("--")
            if len(parts) == 5:
                svc, ftype, dur_s, rps_s, ts_s = parts
                try:
                    dur = max(1, int(dur_s.removesuffix("m")))
                    rps = max(1, int(rps_s.removesuffix("rps")))
                    ts_epoch = int(ts_s)
                    return self.inject_fault(
                        service_id=svc,
                        fault_type=ftype,
                        duration_minutes=dur,
                        rps=rps,
                        dataset_id=dataset_id,
                        end_timestamp=ts_epoch,
                    )
                except ValueError:
                    return None
        # Fallback for legacy sim-{service_id}-{fault_type}-{ts}
        known_faults = ("100_percent_failure", "increased_latency", "service_unavailable", "tx_failure")
        body = dataset_id.removeprefix("sim-")
        for ftype in known_faults:
            marker = f"-{ftype}-"
            if marker in body:
                svc, ts_s = body.split(marker, 1)
                if svc and ts_s.isdigit():
                    return self.inject_fault(
                        service_id=svc,
                        fault_type=ftype,
                        dataset_id=dataset_id,
                        end_timestamp=int(ts_s),
                    )
        return None

    def list_datasets(self) -> list[dict[str, Any]]:
        return list(self._datasets.values())

    def load_scenario(
        self,
        scenario: str,
        reading_mode: str = "corrected",
        variant: str | None = None,
        dataset_id: str | None = None,
    ) -> dict[str, Any]:
        if variant:
            path = self._fixtures_dir / "advanced" / "variants" / f"{variant}.json"
            source_kind = "part2_variant"
            ds_id = dataset_id or f"variant-{variant}"
        elif scenario.upper() in {"I", "J", "K", "L", "M", "N", "O", "P", "Q"}:
            path = self._fixtures_dir / "advanced" / f"scenario-{scenario.upper()}.json"
            source_kind = "part2_advanced"
            ds_id = dataset_id or f"scenario-{scenario.upper()}"
        else:
            sid = scenario.upper()
            base = self._fixtures_dir / "corrected" if reading_mode == "corrected" else self._fixtures_dir
            path = base / f"scenario-{sid}.compact.json"
            source_kind = "part1_corrected" if reading_mode == "corrected" else "part1_compact"
            ds_id = dataset_id or f"scenario-{sid}-{reading_mode}"

        if not path.exists():
            raise FileNotFoundError(f"Fixture not found: {path}")

        with self._lock:
            existing_meta = self._datasets.get(ds_id)
            if existing_meta is not None:
                return existing_meta

            doc = json.loads(path.read_text(encoding="utf-8"))
            origin = TelemetryOrigin.FIXTURE

            req_map = self._requests.setdefault(ds_id, {})
            met_map = self._metrics.setdefault(ds_id, {})
            log_map = self._logs.setdefault(ds_id, {})
            spn_map = self._spans.setdefault(ds_id, {})

            if "request_observations" in doc:
                for k, r in parse_compact_requests(doc, origin=origin):
                    req_map.setdefault(k, r)
                for k, m in parse_part1_metrics(doc, origin=origin):
                    met_map.setdefault(k, m)
                l_items, s_items = parse_part1_logs_and_spans(doc)
                for k, lg in l_items:
                    log_map.setdefault(k, lg)
                for k, sp in s_items:
                    spn_map.setdefault(k, sp)
            else:
                for k, m in parse_part2_counters(doc, origin=origin):
                    met_map.setdefault(k, m)
                l_items, s_items = parse_otlp_payload(doc["otlp"]["traces"], doc["otlp"]["logs"])
                for k, lg in l_items:
                    log_map.setdefault(k, lg)
                for k, sp in s_items:
                    spn_map.setdefault(k, sp)

            self._changes[ds_id] = parse_change_events(doc)
            meta = {
                "dataset_id": ds_id,
                "title": doc.get("title", scenario),
                "scenario_code": variant or scenario.upper(),
                "source_kind": source_kind,
                "reading_mode": reading_mode,
                "origin": origin,
                "origin_badge": origin.ui_badge,
                "window": doc["window"],
                "context": doc.get("context", {}),
                "counts": {
                    "requests": len(req_map),
                    "metrics": len(met_map),
                    "logs": len(log_map),
                    "spans": len(spn_map),
                    "changes": len(self._changes[ds_id]),
                },
            }
            self._datasets[ds_id] = meta
            return meta

    def create_demo_dataset(
        self,
        *,
        request_id: str,
        service_id: str,
        window_minutes: int,
        request_count: int,
        error_count: int,
        p99_latency_ms: int,
        response_flag: str | None = None,
        error_message: str | None = None,
        trace_id: str | None = None,
        change_event: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create explicitly simulated request-level inputs for the operator demo."""
        dataset_id = f"demo-{request_id.replace('-', '')}"
        now = datetime.now(UTC)
        start = now - timedelta(minutes=window_minutes)
        duration_seconds = window_minutes * 60
        slow_request_count = max(1, (request_count + 49) // 50)
        fast_latency_ms = min(p99_latency_ms, 100)

        requests: dict[str, RequestObservation] = {}
        for index in range(request_count):
            request_key = f"{request_id}-req-{index + 1}"
            timestamp = start + timedelta(seconds=duration_seconds * index / max(request_count - 1, 1))
            latency = (
                p99_latency_ms
                if index >= request_count - slow_request_count
                else fast_latency_ms
            )
            requests[request_key] = RequestObservation(
                id=request_key,
                ts_utc=timestamp,
                route="/demo/incident",
                service_id=service_id,
                outcome="error" if index < error_count else "success",
                attempt_number=1,
                is_canary=False,
                mesh_rejected=False,
                latency_ms=latency,
                origin=TelemetryOrigin.SIMULATED,
            )

        logs: dict[str, LogLine] = {}
        if error_message or response_flag:
            log_id = f"{request_id}-log"
            logs[log_id] = LogLine(
                id=log_id,
                ts_utc=now,
                service_id=service_id,
                level="error" if error_count else "info",
                message=error_message or f"Operator supplied proxy response flag: {response_flag}",
                trace_id=trace_id.lower() if trace_id else None,
                request_id=request_id,
                response_flags=response_flag,
                attributes={"demo.synthetic": True},
            )

        spans: dict[str, TraceSpan] = {}
        if trace_id:
            span_id = uuid.uuid4().hex[:16]
            spans[span_id] = TraceSpan(
                id=f"{request_id}-span",
                trace_id=trace_id.lower(),
                span_id=span_id,
                parent_span_id=None,
                service_id=service_id,
                span_kind="SERVER",
                status_code="ERROR" if error_count else "OK",
                start_ts_utc=start,
                duration_ms=float(p99_latency_ms),
                attributes={
                    "demo.synthetic": True,
                    "http.route": "/demo/incident",
                    **({"response_flags": response_flag} if response_flag else {}),
                },
            )

        changes: list[ChangeEvent] = []
        if change_event:
            changes.append(
                ChangeEvent(
                    id=f"{request_id}-change",
                    source=str(change_event["source"]),
                    occurred_at=now,
                    object_kind=str(change_event["object_kind"]),
                    object_name=str(change_event["object_name"]),
                    field_path=str(change_event["field_path"]),
                    previous_value=change_event.get("previous_value"),
                    current_value=change_event.get("current_value"),
                    message="Operator-supplied simulated change event",
                    author="demo-operator",
                )
            )

        with self._lock:
            self._requests[dataset_id] = requests
            self._requests_by_svc[(dataset_id, service_id)] = list(requests.values())
            self._metrics[dataset_id] = {}
            self._logs[dataset_id] = logs
            self._spans[dataset_id] = spans
            self._changes[dataset_id] = changes
            meta = {
                "dataset_id": dataset_id,
                "title": f"Operator-submitted demo telemetry for {service_id}",
                "scenario_code": "DEMO",
                "source_kind": "demo_submission",
                "reading_mode": "manual",
                "origin": TelemetryOrigin.SIMULATED,
                "origin_badge": TelemetryOrigin.SIMULATED.ui_badge,
                "service_id": service_id,
                "window": {"start": start.isoformat(), "end": now.isoformat()},
                "context": {"demo_submission": True},
                "counts": {
                    "requests": len(requests),
                    "metrics": 0,
                    "logs": len(logs),
                    "spans": len(spans),
                    "changes": len(changes),
                },
            }
            self._datasets[dataset_id] = meta
            return meta

    def inject_fault(
        self,
        service_id: str,
        fault_type: str,
        merchant_id: str | None = None,
        duration_minutes: int = 5,
        rps: int = 10,
        dataset_id: str | None = None,
        end_timestamp: int | None = None,
    ) -> dict[str, Any]:
        """Inject a controlled [SIMULATED] fault dataset separate from [MEASURED] production data."""
        ts_epoch = end_timestamp if end_timestamp is not None else int(datetime.now(UTC).timestamp())
        ds_id = dataset_id or f"sim-{service_id}--{fault_type}--{duration_minutes}m--{rps}rps--{ts_epoch}"
        end_ts = datetime.fromtimestamp(ts_epoch, tz=UTC)
        start_ts = end_ts - timedelta(minutes=duration_minutes)
        total = duration_minutes * 60 * rps
        rng = random.Random(ds_id)

        req_map = self._requests.setdefault(ds_id, {})
        met_map = self._metrics.setdefault(ds_id, {})
        log_map = self._logs.setdefault(ds_id, {})
        spn_map = self._spans.setdefault(ds_id, {})

        pending_tx = 0
        stuck_tx = 0
        failed_tx = 0
        recovered_tx = 0

        for n in range(1, total + 1):
            offset_sec = (n - 1) // rps
            ts = start_ts + timedelta(seconds=offset_sec)
            outcome = "error" if fault_type in ("100_percent_failure", "service_unavailable", "tx_failure") else "success"
            latency = int(rng.gauss(1400, 180)) if fault_type == "increased_latency" else (6 if outcome == "error" else 48)
            if fault_type == "tx_failure":
                if n % 5 == 0:
                    stuck_tx += 1
                elif n % 7 == 0:
                    pending_tx += 1
                else:
                    failed_tx += 1
            elif outcome == "error":
                failed_tx += 1
            else:
                recovered_tx += 1

            obs_id = f"REQ-{n:05d}"
            req = RequestObservation(
                id=obs_id,
                ts_utc=ts,
                route="/v1/payments/charge",
                service_id=service_id,
                outcome=outcome,
                attempt_number=1,
                is_canary=False,
                mesh_rejected=False,
                latency_ms=max(1, latency),
                origin=TelemetryOrigin.SIMULATED,
            )
            req_map[compute_obs_key("sim_req", obs_id, ts.isoformat(), fault_type)] = req

        flag = "UH" if fault_type == "service_unavailable" else ("UT" if fault_type == "increased_latency" else "UO")
        m_tot = MetricSeries(
            id="MET-SIM-1",
            name="http_requests_total",
            metric_type="counter",
            labels={"service": service_id, "source": "gateway-edge", "origin": "simulated"},
            window_start=start_ts,
            window_end=end_ts,
            value_scalar=float(total),
            origin=TelemetryOrigin.SIMULATED,
        )
        m_err = MetricSeries(
            id="MET-SIM-2",
            name="http_requests_errors_total",
            metric_type="counter",
            labels={"service": service_id, "source": "gateway-edge", "origin": "simulated"},
            window_start=start_ts,
            window_end=end_ts,
            value_scalar=float(failed_tx + stuck_tx),
            origin=TelemetryOrigin.SIMULATED,
        )
        met_map["sim:1"] = m_tot
        met_map["sim:2"] = m_err

        trace_id = f"simtrace-{ds_id[-8:]}"
        log_map["sim:log1"] = LogLine(
            id="LOG-SIM-1",
            ts_utc=end_ts,
            service_id=service_id,
            level="error",
            message=f"[SIMULATED FAULT] {fault_type} injected on {service_id}" + (f" merchant={merchant_id}" if merchant_id else ""),
            trace_id=trace_id,
            response_flags=flag,
            reporter="source",
        )
        spn_map["sim:spn1"] = TraceSpan(
            id="SPN-SIM-1",
            trace_id=trace_id,
            span_id="sim-cli-1",
            parent_span_id="sim-root-1",
            service_id=service_id,
            span_kind="CLIENT",
            status_code="ERROR",
            start_ts_utc=end_ts,
            duration_ms=1400.0 if fault_type == "increased_latency" else 8.0,
            attributes={"http.response.status_code": 503, "response_flags": flag, "telemetry.origin": "simulated"},
        )
        self._changes[ds_id] = []

        meta = {
            "dataset_id": ds_id,
            "title": f"Simulated Fault: {fault_type} on {service_id}",
            "scenario_code": None,
            "source_kind": "fault_injection",
            "reading_mode": "live",
            "origin": TelemetryOrigin.SIMULATED,
            "origin_badge": TelemetryOrigin.SIMULATED.ui_badge,
            "service_id": service_id,
            "merchant_id": merchant_id,
            "window": {"start": start_ts.isoformat(), "end": end_ts.isoformat(), "requests_per_second": rps},
            "context": {"injected_fault": fault_type, "merchant_id": merchant_id, "origin": "simulated"},
            "transactions": {
                "pending": pending_tx,
                "stuck": stuck_tx,
                "failed": failed_tx,
                "recovered": recovered_tx,
            },
        }
        self._datasets[ds_id] = meta
        return meta

    def list_requests(self, dataset_id: str, service_id: str) -> list[RequestObservation]:
        self.get_dataset_meta(dataset_id)
        cache_key = (dataset_id, service_id)
        with self._lock:
            cached = self._requests_by_svc.get(cache_key)
            if cached is not None:
                return cached
            built = [r for r in self._requests.get(dataset_id, {}).values() if r.service_id == service_id]
            if dataset_id in self._datasets:
                self._requests_by_svc[cache_key] = built
            return built

    def list_metrics(self, dataset_id: str, service_id: str | None = None) -> list[MetricSeries]:
        self.get_dataset_meta(dataset_id)
        return list(self._metrics.get(dataset_id, {}).values())

    def list_logs(
        self, dataset_id: str, service_id: str | None = None, trace_id: str | None = None
    ) -> list[LogLine]:
        self.get_dataset_meta(dataset_id)
        logs = list(self._logs.get(dataset_id, {}).values())
        if service_id:
            logs = [lg for lg in logs if lg.service_id == service_id]
        if trace_id:
            logs = [lg for lg in logs if lg.trace_id == trace_id]
        return logs

    def list_spans(
        self, dataset_id: str, service_id: str | None = None, trace_id: str | None = None
    ) -> list[TraceSpan]:
        self.get_dataset_meta(dataset_id)
        spans = list(self._spans.get(dataset_id, {}).values())
        if service_id:
            spans = [sp for sp in spans if sp.service_id == service_id]
        if trace_id:
            spans = [sp for sp in spans if sp.trace_id == trace_id]
        return spans

    def list_changes(
        self,
        dataset_id: str,
        sources: tuple[str, ...] = ("git", "gitops", "k8s_audit", "feature_flag"),
    ) -> list[ChangeEvent]:
        self.get_dataset_meta(dataset_id)
        return [c for c in self._changes.get(dataset_id, []) if c.source in sources]
