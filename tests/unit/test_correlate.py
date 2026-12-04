"""TDD tests for pure domain_core multi-signal correlator and Observe+Correlate stage (R9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from domain_core.correlate import correlate_signals
from domain_core.models import LogLine, MetricSeries, TelemetryOrigin, TraceSpan
from domain_core.slo import (
    BurnTierSpec,
    ExclusionRuleSpec,
    SLOConfig,
    evaluate_metrics_72h,
    evaluate_part1_metrics_sli,
)


def _default_slo() -> SLOConfig:
    return SLOConfig(
        id="slo-payments-api",
        service_id="payments-api",
        measured_at="gateway-edge",
        edge_path=True,
        objective=0.999,
        window_days=30,
        exclusions=(
            ExclusionRuleSpec(id="canary-route", enabled=True, match_field="is_canary"),
            ExclusionRuleSpec(id="mesh-local-rate-limit", enabled=True, match_field="mesh_rejected"),
            ExclusionRuleSpec(id="retried-attempt", enabled=True, match_field="attempt_number_gt_1"),
        ),
        burn_tiers=(
            BurnTierSpec(tier=1, long_minutes=60, short_minutes=5, factor=14.4, action="page"),
        ),
    )


def _load_adv_metrics(path: Path) -> list[MetricSeries]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    start = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    end = datetime.fromisoformat(doc["window"]["end"]).astimezone(UTC)
    step = int(doc["window"]["step_seconds"])
    out: list[MetricSeries] = []
    for idx, c in enumerate(doc["counters"], start=1):
        pts = tuple((start + timedelta(minutes=i), val) for i, val in enumerate(c["values"]))
        out.append(
            MetricSeries(
                id=f"M72-{idx:03d}",
                name=c["name"],
                metric_type=c.get("type", "counter"),
                labels={str(k): str(v) for k, v in c["labels"].items()},
                window_start=start,
                window_end=end + timedelta(seconds=step),
                series_points=pts,
                origin=TelemetryOrigin.FIXTURE,
            )
        )
    return out

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = ROOT / "fixtures"


def _load_part1_signals(path: Path) -> tuple[list[MetricSeries], list[LogLine], list[TraceSpan], dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    metrics = [
        MetricSeries(
            id=m["id"],
            name=m["name"],
            metric_type="gauge" if "active" in m["name"] or "ready" in m["name"] else "counter",
            labels={str(k): str(v) for k, v in m["labels"].items()},
            window_start=datetime.fromisoformat(m["window_start"]).astimezone(UTC),
            window_end=datetime.fromisoformat(m["window_end"]).astimezone(UTC),
            value_scalar=float(m["value"]),
            origin=TelemetryOrigin.FIXTURE,
        )
        for m in doc["metric_series"]
    ]
    logs = [
        LogLine(
            id=lg["id"],
            ts_utc=datetime.fromisoformat(lg["timestamp"]).astimezone(UTC),
            service_id=lg["service"],
            level=lg["level"],
            message=lg["message"],
            trace_id=lg.get("trace_id"),
            request_id=lg.get("request_id"),
            response_flags=lg.get("response_flags"),
            reporter=lg.get("reporter"),
            upstream_cluster=lg.get("upstream_cluster"),
        )
        for lg in doc["log_lines"]
    ]
    base_ts = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    spans = [
        TraceSpan(
            id=sp["id"],
            trace_id=sp["trace_id"],
            span_id=sp["span_id"],
            parent_span_id=sp.get("parent_span_id"),
            service_id=sp["service"],
            span_kind=sp["span_kind"],
            status_code=sp["status_code"],
            start_ts_utc=base_ts,
            duration_ms=float(sp["attributes"].get("duration_ms", 40.0)),
            attributes=dict(sp.get("attributes", {})),
        )
        for sp in doc["trace_spans"]
    ]
    return metrics, logs, spans, doc.get("context", {})


def _load_adv_otlp(path: Path) -> tuple[list[MetricSeries], list[LogLine], list[TraceSpan], dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    metrics = _load_adv_metrics(path)
    logs: list[LogLine] = []
    l_idx = 0
    for rl in doc["otlp"]["logs"].get("resourceLogs", []):
        svc = next((a["value"]["stringValue"] for a in rl["resource"]["attributes"] if a["key"] == "service.name"), "unknown")
        for sl in rl.get("scopeLogs", []):
            for rec in sl.get("logRecords", []):
                l_idx += 1
                attrs = {a["key"]: a["value"].get("stringValue", "") for a in rec.get("attributes", [])}
                logs.append(
                    LogLine(
                        id=f"OLOG-{l_idx:03d}",
                        ts_utc=datetime.fromtimestamp(int(rec["timeUnixNano"]) / 1e9, tz=UTC),
                        service_id=svc,
                        level=rec.get("severityText", "INFO").lower(),
                        message=rec["body"]["stringValue"],
                        trace_id=rec.get("traceId"),
                        attributes=attrs,
                    )
                )
    spans: list[TraceSpan] = []
    s_idx = 0
    for rs in doc["otlp"]["traces"].get("resourceSpans", []):
        svc = next((a["value"]["stringValue"] for a in rs["resource"]["attributes"] if a["key"] == "service.name"), "unknown")
        for sl in rs.get("scopeSpans", []):
            for sp in sl.get("spans", []):
                s_idx += 1
                attrs = {
                    a["key"]: (int(a["value"]["intValue"]) if "intValue" in a["value"] else a["value"].get("stringValue", ""))
                    for a in sp.get("attributes", [])
                }
                if "http.status_code" in attrs and "http.response.status_code" not in attrs:
                    attrs["http.response.status_code"] = attrs["http.status_code"]
                start_ns = int(sp["startTimeUnixNano"])
                end_ns = int(sp["endTimeUnixNano"])
                kind = {2: "SERVER", 3: "CLIENT"}.get(int(sp["kind"]), "INTERNAL")
                status = "ERROR" if sp.get("status", {}).get("code") == 2 else "OK"
                spans.append(
                    TraceSpan(
                        id=f"OSPN-{s_idx:03d}",
                        trace_id=sp["traceId"],
                        span_id=sp["spanId"],
                        parent_span_id=sp.get("parentSpanId") or None,
                        service_id=svc,
                        span_kind=kind,
                        status_code=status,
                        start_ts_utc=datetime.fromtimestamp(start_ns / 1e9, tz=UTC),
                        duration_ms=(end_ns - start_ns) / 1e6,
                        attributes=attrs,
                    )
                )
    return metrics, logs, spans, doc.get("context", {})


def test_correlate_orphan_client_span_broken_traceparent_and_uo() -> None:
    # Scenario I: UO at source reporter, orphan CLIENT spans (missing ledger-service SERVER), broken traceparent
    m_i, l_i, s_i, ctx_i = _load_adv_otlp(FIXTURES / "advanced" / "scenario-I.json")
    sli_i = evaluate_metrics_72h("ds-I", m_i, _default_slo(), origin=TelemetryOrigin.FIXTURE)
    corr_i = correlate_signals("ds-I", "payments-api", m_i, l_i, s_i, ctx_i, sli_i, origin=TelemetryOrigin.FIXTURE)
    assert corr_i.response_flag_counts.get("UO", 0) > 0
    assert len(corr_i.orphan_client_spans) >= 1
    assert "broken_traceparent_detected" in corr_i.pipeline_faults_detected
    assert "upstream_pool_or_queue_overflow" in corr_i.detected_failure_modes
    assert any(ev.signal_type == "metric" for ev in corr_i.evidence_items)
    assert any(ev.signal_type == "trace" for ev in corr_i.evidence_items)


def test_correlate_distinguishes_caller_uo_from_genuine_upstream_503_and_blind_spot() -> None:
    # Scenario L: genuine 503 at both reporters + SERVER errors + db log
    m_l, l_l, s_l, ctx_l = _load_adv_otlp(FIXTURES / "advanced" / "scenario-L.json")
    sli_l = evaluate_metrics_72h("ds-L", m_l, _default_slo(), origin=TelemetryOrigin.FIXTURE)
    corr_l = correlate_signals("ds-L", "payments-api", m_l, l_l, s_l, ctx_l, sli_l, origin=TelemetryOrigin.FIXTURE)
    assert "upstream_application_or_dependency_error" in corr_l.detected_failure_modes
    assert "upstream_pool_or_queue_overflow" not in corr_l.detected_failure_modes

    # Scenario P: traces=0, logs=0, scrape gap -> explicit evidence gaps
    m_p, l_p, s_p, ctx_p = _load_adv_otlp(FIXTURES / "advanced" / "scenario-P.json")
    sli_p = evaluate_metrics_72h("ds-P", m_p, _default_slo(), origin=TelemetryOrigin.FIXTURE)
    corr_p = correlate_signals("ds-P", "payments-api", m_p, l_p, s_p, ctx_p, sli_p, origin=TelemetryOrigin.FIXTURE)
    assert "otlp_traces_absent" in corr_p.evidence_gaps
    assert "otlp_logs_absent" in corr_p.evidence_gaps
    assert "scrape_gap_present" in corr_p.evidence_gaps

    # Variant stats-missing: pending_overflow absent under proxyStatsMatcher
    m_sm, l_sm, s_sm, ctx_sm = _load_adv_otlp(FIXTURES / "advanced" / "variants" / "stats-missing.json")
    sli_sm = evaluate_metrics_72h("ds-sm", m_sm, _default_slo(), origin=TelemetryOrigin.FIXTURE)
    corr_sm = correlate_signals("ds-sm", "payments-api", m_sm, l_sm, s_sm, ctx_sm, sli_sm, origin=TelemetryOrigin.FIXTURE)
    assert "proxy_stats_missing:upstream_rq_pending_overflow" in corr_sm.evidence_gaps

    # Variant ambient-waypoint: reporter=waypoint
    m_aw, l_aw, s_aw, ctx_aw = _load_adv_otlp(FIXTURES / "advanced" / "variants" / "ambient-waypoint.json")
    sli_aw = evaluate_metrics_72h("ds-aw", m_aw, _default_slo(), origin=TelemetryOrigin.FIXTURE)
    corr_aw = correlate_signals("ds-aw", "payments-api", m_aw, l_aw, s_aw, ctx_aw, sli_aw, origin=TelemetryOrigin.FIXTURE)
    assert corr_aw.reporter_breakdown.get("waypoint", 0) > 0

    # Part I Scenario A + E pod crash
    m_a, l_a, s_a, ctx_a = _load_part1_signals(FIXTURES / "corrected" / "scenario-A.compact.json")
    sli_a = evaluate_part1_metrics_sli("ds-A", m_a, _default_slo())
    corr_a = correlate_signals("ds-A", "payments-api", m_a, l_a, s_a, ctx_a, sli_a, origin=TelemetryOrigin.FIXTURE)
    assert corr_a.joined_traces >= 1
    assert "upstream_pool_or_queue_overflow" in corr_a.detected_failure_modes

    m_e, l_e, s_e, ctx_e = _load_part1_signals(FIXTURES / "corrected" / "scenario-E.compact.json")
    sli_e = evaluate_part1_metrics_sli("ds-E", m_e, _default_slo())
    corr_e = correlate_signals("ds-E", "payments-api", m_e, l_e, s_e, ctx_e, sli_e, origin=TelemetryOrigin.FIXTURE)
    assert "pod_crashloop_replica" in corr_e.detected_failure_modes
