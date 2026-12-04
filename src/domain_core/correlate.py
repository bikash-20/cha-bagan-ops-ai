"""Pure domain_core multi-signal correlator across Metrics, Logs, and Traces (R7, R9)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from domain_core.models import EvidenceItem, LogLine, MetricSeries, TelemetryOrigin, TraceSpan
from domain_core.slo import SLIReport


@dataclass(frozen=True, slots=True)
class CorrelationReport:
    dataset_id: str
    service_id: str
    origin: TelemetryOrigin
    origin_badge: str
    joined_traces: int
    orphan_client_spans: tuple[str, ...]
    broken_traceparent_spans: tuple[str, ...]
    dangling_parent_spans: tuple[str, ...]
    response_flag_counts: dict[str, int]
    reporter_breakdown: dict[str, int]
    detected_failure_modes: tuple[str, ...]
    affected_routes: tuple[str, ...]
    affected_pods: tuple[str, ...]
    affected_upstreams: tuple[str, ...]
    evidence_items: tuple[EvidenceItem, ...]
    evidence_gaps: tuple[str, ...]
    pipeline_faults_detected: tuple[str, ...]
    queries_executed: dict[str, str] = field(default_factory=dict)


def _recent_counter_delta(m: MetricSeries) -> float:
    if m.value_scalar is not None:
        return float(m.value_scalar)
    if not m.series_points:
        return 0.0
    vals = [v for _, v in m.series_points if v is not None]
    if not vals:
        return 0.0
    if m.metric_type == "gauge":
        return float(vals[-1])
    if len(vals) == 1:
        return float(vals[0])
    start_idx = max(0, len(vals) - 31)
    delta = 0.0
    for a, b in zip(vals[start_idx:], vals[start_idx + 1 :]):
        delta += b if b < a else (b - a)
    if delta == 0.0 and len(vals) > 31:
        # Look back up to 4 hours for delayed-peak saturation before trough (e.g. Scenario J)
        lookback_idx = max(0, len(vals) - 241)
        for a, b in zip(vals[lookback_idx:], vals[lookback_idx + 1 :]):
            delta += b if b < a else (b - a)
    return delta


def _infer_log_flag(log: LogLine) -> str | None:
    if log.response_flags and log.response_flags != "-":
        return log.response_flags
    msg = log.message
    parsed_msg = msg
    if msg.startswith("{"):
        try:
            obj = json.loads(msg)
            parsed_msg = str(obj.get("msg", "")) + " " + str(obj.get("reason", ""))
        except ValueError:
            parsed_msg = msg
    low = parsed_msg.lower()
    if "overflow" in low:
        return "UO"
    if "no healthy upstream" in low:
        return "UH"
    if "local_rate_limited" in low:
        return "RL"
    if "retry exhausted" in low:
        return "URX"
    if "deadline" in low or "timeout" in low:
        return "UT"
    if "connection termination" in low or "crashloopbackoff" in low:
        return "UC"
    return None


def correlate_signals(
    dataset_id: str,
    service_id: str,
    metrics: list[MetricSeries],
    logs: list[LogLine],
    spans: list[TraceSpan],
    context: dict[str, Any],
    sli_report: SLIReport,
    origin: TelemetryOrigin = TelemetryOrigin.FIXTURE,
) -> CorrelationReport:
    """Join metrics, logs, and traces by trace_id/request_id/labels without hardcoding scenarios."""
    flag_counts: dict[str, int] = {}
    reporter_counts: dict[str, int] = {}
    affected_pods: set[str] = set()
    affected_upstreams: set[str] = set()
    affected_routes: set[str] = set()
    evidence: list[EvidenceItem] = []

    metric_names = {m.name for m in metrics}
    cx_overflow_val = 0.0
    pending_overflow_val = 0.0
    active_overflow_val = 0.0
    ejections_active_val = 0.0
    rate_limited_val = 0.0
    retry_val = 0.0
    dest_503_val = 0.0
    source_503_val = 0.0
    unhealthy_pods_count = 0

    for m in metrics:
        val = _recent_counter_delta(m)
        rep = m.labels.get("reporter")
        rf = m.labels.get("response_flags")
        if rep and m.labels.get("response_code", "").startswith(("4", "5")) and val > 0:
            reporter_counts[rep] = reporter_counts.get(rep, 0) + int(val)
        if rf and rf != "-" and val > 0:
            flag_counts[rf] = flag_counts.get(rf, 0) + int(val)

        if m.name == "istio_requests_total" and val > 0:
            if rep == "destination" and m.labels.get("response_code") == "503":
                dest_503_val += val
                if m.labels.get("destination_service"):
                    affected_upstreams.add(m.labels["destination_service"])
            if rep in ("source", "waypoint") and m.labels.get("response_code") == "503":
                source_503_val += val
                if m.labels.get("destination_service"):
                    affected_upstreams.add(m.labels["destination_service"])
            if m.labels.get("route") and str(m.labels.get("response_code", "")).startswith("5"):
                affected_routes.add(m.labels["route"])

        if m.name == "envoy_cluster_upstream_cx_overflow" and val > 0:
            cx_overflow_val += val
            evidence.append(EvidenceItem("metric", m.id, f"upstream_cx_overflow={int(val)}", f'increase({m.name}{{}}[30m])', None, dict(m.labels)))
        elif m.name == "envoy_cluster_upstream_rq_pending_overflow" and val > 0:
            pending_overflow_val += val
            evidence.append(EvidenceItem("metric", m.id, f"upstream_rq_pending_overflow={int(val)}", f'increase({m.name}{{}}[30m])', None, dict(m.labels)))
        elif m.name == "envoy_cluster_upstream_rq_active_overflow" and val > 0:
            active_overflow_val += val
            evidence.append(EvidenceItem("metric", m.id, f"upstream_rq_active_overflow={int(val)}", f'increase({m.name}{{}}[30m])', None, dict(m.labels)))
        elif m.name == "envoy_cluster_outlier_detection_ejections_active" and val > 0:
            ejections_active_val = max(ejections_active_val, val)
            evidence.append(EvidenceItem("metric", m.id, f"outlier_ejections_active={int(val)}", m.name, None, dict(m.labels)))
        elif m.name == "envoy_http_local_rate_limited" and val > 0:
            rate_limited_val += val
            evidence.append(EvidenceItem("metric", m.id, f"local_rate_limited={int(val)}", m.name, None, dict(m.labels)))
        elif m.name == "envoy_cluster_upstream_rq_retry" and val > 0:
            retry_val += val
            evidence.append(EvidenceItem("metric", m.id, f"upstream_rq_retry={int(val)}", m.name, None, dict(m.labels)))
        elif m.name == "kube_pod_status_ready" and val == 0 and m.labels.get("pod"):
            unhealthy_pods_count += 1
            affected_pods.add(m.labels["pod"])
            evidence.append(EvidenceItem("metric", m.id, f"pod {m.labels['pod']} not ready", m.name, None, dict(m.labels)))
        elif m.name == "http_requests_errors_total" and val > 0:
            evidence.append(EvidenceItem("metric", m.id, f"{m.name}={int(val)}", m.name, None, dict(m.labels)))
        elif m.name == "istio_requests_total" and rf in ("UO", "UH", "RL", "URX") and val > 0:
            evidence.append(EvidenceItem("metric", m.id, f"istio_requests_total[{rf}]={int(val)}", f'sum(increase(istio_requests_total{{response_flags="{rf}"}}[30m]))', None, dict(m.labels)))

    # Inspect logs
    trace_logs: dict[str, list[LogLine]] = {}
    has_db_saturation_log = False
    has_crashloop_log = False
    for lg in logs:
        if lg.trace_id:
            trace_logs.setdefault(lg.trace_id, []).append(lg)
        inferred = _infer_log_flag(lg)
        if inferred:
            flag_counts[inferred] = flag_counts.get(inferred, 0) + 1
        low_msg = lg.message.lower()
        if "db pool exhausted" in low_msg or "pool" in low_msg and "postgresql" in str(lg.attributes).lower():
            has_db_saturation_log = True
            affected_upstreams.add(lg.service_id)
        if "crashloopbackoff" in low_msg:
            has_crashloop_log = True
        if lg.level in ("warn", "error", "fatal"):
            evidence.append(
                EvidenceItem(
                    "log",
                    lg.id,
                    f"[{lg.service_id}] {lg.message[:140]}",
                    f'{{service_name="{lg.service_id}"}} |= `{lg.trace_id or ""}`',
                    lg.trace_id,
                    {"response_flags": inferred or "-", **lg.attributes},
                )
            )

    # Inspect spans and join traces
    spans_by_trace: dict[str, list[TraceSpan]] = {}
    all_span_ids = {sp.span_id for sp in spans}
    for sp in spans:
        spans_by_trace.setdefault(sp.trace_id, []).append(sp)
        rf = sp.attributes.get("response_flags")
        if rf and rf != "-" and sp.status_code == "ERROR":
            flag_counts[str(rf)] = flag_counts.get(str(rf), 0) + 1
        if sp.attributes.get("k8s.pod.name"):
            affected_pods.add(str(sp.attributes["k8s.pod.name"]))
        if sp.attributes.get("http.route") and sp.status_code == "ERROR":
            affected_routes.add(str(sp.attributes["http.route"]))

    joined_traces = 0
    orphan_clients: list[str] = []
    broken_traceparents: list[str] = []
    dangling_parents: list[str] = []
    has_upstream_server_error_span = False
    has_slow_upstream_server_span = False

    for tid, tspans in spans_by_trace.items():
        if tid in trace_logs or len(tspans) >= 2:
            joined_traces += 1
        span_ids_in_trace = {s.span_id for s in tspans}
        parent_ids_in_trace = {s.parent_span_id for s in tspans if s.parent_span_id}
        has_server_root = any(s.span_kind == "SERVER" and s.parent_span_id is None for s in tspans)

        for sp in tspans:
            if sp.span_kind == "SERVER" and sp.service_id != service_id and sp.status_code == "ERROR":
                has_upstream_server_error_span = True
                affected_upstreams.add(sp.service_id)
            if sp.span_kind == "SERVER" and sp.service_id != service_id and sp.duration_ms > 300.0:
                has_slow_upstream_server_span = True
                affected_upstreams.add(sp.service_id)
            if sp.span_kind == "CLIENT":
                if sp.parent_span_id is None and has_server_root:
                    broken_traceparents.append(sp.id)
                if sp.parent_span_id and sp.parent_span_id not in all_span_ids:
                    dangling_parents.append(sp.id)
                has_child_server = any(
                    c.parent_span_id == sp.span_id and c.span_kind == "SERVER"
                    for c in tspans
                )
                if sp.status_code == "ERROR" and not has_child_server:
                    orphan_clients.append(sp.id)
                    target = str(sp.attributes.get("server.address", ""))
                    if target:
                        affected_upstreams.add(target)
                    evidence.append(
                        EvidenceItem(
                            "trace",
                            sp.id,
                            f"Orphan CLIENT error span {sp.service_id} -> {target or 'upstream'} (flag={sp.attributes.get('response_flags', '-')})",
                            f'{{trace:id="{tid}"}}',
                            tid,
                            dict(sp.attributes),
                        )
                    )
                elif sp.status_code == "ERROR":
                    evidence.append(
                        EvidenceItem(
                            "trace",
                            sp.id,
                            f"Failing CLIENT span {sp.service_id} -> {sp.attributes.get('server.address', 'upstream')}",
                            f'{{trace:id="{tid}"}}',
                            tid,
                            dict(sp.attributes),
                        )
                    )
            elif sp.status_code == "ERROR" or sp.duration_ms > 300.0:
                evidence.append(
                    EvidenceItem(
                        "trace",
                        sp.id,
                        f"Span {sp.service_id} {sp.span_kind} status={sp.status_code} dur={sp.duration_ms:.0f}ms",
                        f'{{trace:id="{tid}"}}',
                        tid,
                        dict(sp.attributes),
                    )
                )
        if not span_ids_in_trace.intersection(parent_ids_in_trace) and len(tspans) > 1 and any(s.parent_span_id for s in tspans):
            dangling_parents.append(tspans[0].id)

    # Classify failure modes from observed signals
    modes: list[str] = []
    if flag_counts.get("UO", 0) > 0 or pending_overflow_val > 0 or active_overflow_val > 0:
        modes.append("upstream_pool_or_queue_overflow")
    if flag_counts.get("UH", 0) > 0 or ejections_active_val > 0:
        modes.append("upstream_host_ejection")
    if flag_counts.get("RL", 0) > 0 or rate_limited_val > 0:
        modes.append("mesh_local_rate_limit")
    if flag_counts.get("URX", 0) > 0 or retry_val > 0:
        modes.append("retry_amplification_or_exhaustion")
    if unhealthy_pods_count > 0 or has_crashloop_log:
        modes.append("pod_crashloop_replica")
    if has_db_saturation_log or (
        "upstream_pool_or_queue_overflow" not in modes
        and "upstream_host_ejection" not in modes
        and (has_upstream_server_error_span or (dest_503_val > 0 and source_503_val > 0))
    ):
        modes.append("upstream_application_or_dependency_error")
    if not sli_report.latency_sli_ok or has_slow_upstream_server_span:
        modes.append("latency_degradation_gray_failure")

    # Evidence gaps & R7 pipeline faults
    gaps: list[str] = []
    pipeline_faults: list[str] = []
    if len(spans) == 0:
        gaps.append("otlp_traces_absent")
    if len(logs) == 0:
        gaps.append("otlp_logs_absent")
    if sli_report.scrape_gap_detected:
        gaps.append("scrape_gap_present")

    regex_str = " ".join(context.get("proxy_stats_matcher", {}).get("inclusionRegexps", []))
    if (
        (flag_counts.get("UO", 0) > 0 or cx_overflow_val > 0)
        and "envoy_cluster_upstream_rq_pending_overflow" not in metric_names
        and regex_str
        and "pending" not in regex_str
    ):
        gaps.append("proxy_stats_missing:upstream_rq_pending_overflow")

    if broken_traceparents:
        pipeline_faults.append("broken_traceparent_detected")
    if dangling_parents:
        pipeline_faults.append("split_tail_sampler_incomplete_traces")
        gaps.append("partial_traces_due_to_split_tail_sampler")

    if not evidence:
        gaps.append("no_concrete_error_evidence_found")

    queries = {
        "promql_errors": f'sum by (reporter, response_flags, destination_service) (increase(istio_requests_total{{source_workload="{service_id}", response_code=~"5.."}}[30m]))',
        "logql": f'{{service_name="{service_id}"}} |= "overflow" or "503" or "db pool"',
        "traceql": "{status=error}",
    }

    return CorrelationReport(
        dataset_id=dataset_id,
        service_id=service_id,
        origin=origin,
        origin_badge=origin.ui_badge,
        joined_traces=joined_traces,
        orphan_client_spans=tuple(dict.fromkeys(orphan_clients)),
        broken_traceparent_spans=tuple(dict.fromkeys(broken_traceparents)),
        dangling_parent_spans=tuple(dict.fromkeys(dangling_parents)),
        response_flag_counts=flag_counts,
        reporter_breakdown=reporter_counts,
        detected_failure_modes=tuple(modes),
        affected_routes=tuple(sorted(affected_routes)),
        affected_pods=tuple(sorted(affected_pods)),
        affected_upstreams=tuple(sorted(affected_upstreams)),
        evidence_items=tuple(evidence[:30]),
        evidence_gaps=tuple(dict.fromkeys(gaps)),
        pipeline_faults_detected=tuple(dict.fromkeys(pipeline_faults)),
        queries_executed=queries,
    )
