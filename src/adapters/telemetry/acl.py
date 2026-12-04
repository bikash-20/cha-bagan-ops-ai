"""Anti-Corruption Layer (ACL) normalizing fixture, OTLP, Prometheus, Loki, and Tempo payloads."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from domain_core.models import (
    ChangeEvent,
    LogLine,
    MetricSeries,
    RequestObservation,
    TelemetryOrigin,
    TraceSpan,
)


def compute_obs_key(signal_type: str, entity_id: str, ts_iso: str, content: str) -> str:
    """Deterministic deduplication key so Collector catch-up / replay never double-counts."""
    digest = hashlib.sha256(f"{signal_type}|{entity_id}|{ts_iso}|{content}".encode()).hexdigest()
    return f"{signal_type}:{digest[:24]}"


def normalize_otlp_attributes(raw_attrs: list[dict[str, Any]] | dict[str, Any]) -> dict[str, Any]:
    """Normalize OTLP key/value pairs and legacy semantic conventions (http.status_code, Service_Name)."""
    attrs: dict[str, Any] = {}
    if isinstance(raw_attrs, dict):
        attrs = dict(raw_attrs)
    else:
        for item in raw_attrs:
            k = item.get("key")
            v_obj = item.get("value", {})
            if not k:
                continue
            if "intValue" in v_obj:
                attrs[k] = int(v_obj["intValue"])
            elif "doubleValue" in v_obj:
                attrs[k] = float(v_obj["doubleValue"])
            elif "boolValue" in v_obj:
                attrs[k] = bool(v_obj["boolValue"])
            else:
                attrs[k] = str(v_obj.get("stringValue", ""))

    if "http.status_code" in attrs and "http.response.status_code" not in attrs:
        attrs["http.response.status_code"] = attrs["http.status_code"]
    if "Service_Name" in attrs and "service.name" not in attrs:
        attrs["service.name"] = attrs["Service_Name"]
    return attrs


def parse_compact_requests(
    doc: dict[str, Any], origin: TelemetryOrigin
) -> list[tuple[str, RequestObservation]]:
    start = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    cols = doc["request_observations"]["columns"]
    out: list[tuple[str, RequestObservation]] = []
    for n, row in enumerate(doc["request_observations"]["rows"], start=1):
        rec = dict(zip(cols, row))
        ts = start + timedelta(seconds=int(rec["timestamp"]))
        obs_id = f"REQ-{n:05d}"
        obs_key = compute_obs_key("request", obs_id, ts.isoformat(), json.dumps(row))
        out.append(
            (
                obs_key,
                RequestObservation(
                    id=obs_id,
                    ts_utc=ts,
                    route=str(rec["route"]),
                    service_id=str(rec["service"]),
                    outcome=str(rec["outcome"]),
                    attempt_number=int(rec["attempt_number"]),
                    is_canary=bool(rec["is_canary"]),
                    mesh_rejected=bool(rec["mesh_rejected"]),
                    latency_ms=int(rec["latency_ms"]),
                    origin=origin,
                ),
            )
        )
    return out


def parse_part1_metrics(
    doc: dict[str, Any], origin: TelemetryOrigin
) -> list[tuple[str, MetricSeries]]:
    out: list[tuple[str, MetricSeries]] = []
    for m in doc.get("metric_series", []):
        mtype = "gauge" if ("active" in m["name"] or "ready" in m["name"] or m["name"] == "up") else "counter"
        labels = {str(k): str(v) for k, v in m["labels"].items()}
        ws = datetime.fromisoformat(m["window_start"]).astimezone(UTC)
        we = datetime.fromisoformat(m["window_end"]).astimezone(UTC)
        obs_key = compute_obs_key("metric", m["id"], ws.isoformat(), json.dumps(labels, sort_keys=True))
        out.append(
            (
                obs_key,
                MetricSeries(
                    id=m["id"],
                    name=m["name"],
                    metric_type=mtype,
                    labels=labels,
                    window_start=ws,
                    window_end=we,
                    value_scalar=float(m["value"]),
                    origin=origin,
                ),
            )
        )
    return out


def parse_part1_logs_and_spans(
    doc: dict[str, Any],
) -> tuple[list[tuple[str, LogLine]], list[tuple[str, TraceSpan]]]:
    logs: list[tuple[str, LogLine]] = []
    for lg in doc.get("log_lines", []):
        ts = datetime.fromisoformat(lg["timestamp"]).astimezone(UTC)
        obs_key = compute_obs_key("log", lg["id"], ts.isoformat(), lg["message"])
        logs.append(
            (
                obs_key,
                LogLine(
                    id=lg["id"],
                    ts_utc=ts,
                    service_id=lg["service"],
                    level=lg["level"],
                    message=lg["message"],
                    trace_id=lg.get("trace_id"),
                    request_id=lg.get("request_id"),
                    response_flags=lg.get("response_flags"),
                    reporter=lg.get("reporter"),
                    upstream_cluster=lg.get("upstream_cluster"),
                ),
            )
        )
    base_ts = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    spans: list[tuple[str, TraceSpan]] = []
    for sp in doc.get("trace_spans", []):
        attrs = normalize_otlp_attributes(sp.get("attributes", {}))
        obs_key = compute_obs_key("span", sp["id"], base_ts.isoformat(), sp["trace_id"] + sp["span_id"])
        spans.append(
            (
                obs_key,
                TraceSpan(
                    id=sp["id"],
                    trace_id=sp["trace_id"],
                    span_id=sp["span_id"],
                    parent_span_id=sp.get("parent_span_id"),
                    service_id=sp["service"],
                    span_kind=sp["span_kind"],
                    status_code=sp["status_code"],
                    start_ts_utc=base_ts,
                    duration_ms=float(attrs.get("duration_ms", 40.0)),
                    attributes=attrs,
                ),
            )
        )
    return logs, spans


def parse_part2_counters(
    doc: dict[str, Any], origin: TelemetryOrigin
) -> list[tuple[str, MetricSeries]]:
    start = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    end = datetime.fromisoformat(doc["window"]["end"]).astimezone(UTC)
    step = int(doc["window"]["step_seconds"])
    out: list[tuple[str, MetricSeries]] = []
    for idx, c in enumerate(doc.get("counters", []), start=1):
        labels = {str(k): str(v) for k, v in c["labels"].items()}
        pts = tuple((start + timedelta(minutes=i), val) for i, val in enumerate(c["values"]))
        mtype = str(c.get("type", "counter"))
        if "_bucket" in c["name"]:
            mtype = "histogram_bucket"
        elif c["name"].endswith("_count"):
            mtype = "histogram_count"
        mid = f"M72-{idx:03d}"
        obs_key = compute_obs_key("metric_72h", c["name"], start.isoformat(), json.dumps(labels, sort_keys=True))
        out.append(
            (
                obs_key,
                MetricSeries(
                    id=mid,
                    name=c["name"],
                    metric_type=mtype,
                    labels=labels,
                    window_start=start,
                    window_end=end + timedelta(seconds=step),
                    series_points=pts,
                    origin=origin,
                ),
            )
        )
    return out


def parse_otlp_payload(
    traces_payload: dict[str, Any],
    logs_payload: dict[str, Any],
) -> tuple[list[tuple[str, LogLine]], list[tuple[str, TraceSpan]]]:
    logs: list[tuple[str, LogLine]] = []
    l_idx = 0
    for rl in logs_payload.get("resourceLogs", []):
        res_attrs = normalize_otlp_attributes(rl.get("resource", {}).get("attributes", []))
        svc = str(res_attrs.get("service.name", "unknown"))
        for sl in rl.get("scopeLogs", []):
            for rec in sl.get("logRecords", []):
                l_idx += 1
                ts = datetime.fromtimestamp(int(rec["timeUnixNano"]) / 1e9, tz=UTC)
                attrs = normalize_otlp_attributes(rec.get("attributes", []))
                msg = str(rec.get("body", {}).get("stringValue", ""))
                lid = f"OLOG-{l_idx:03d}"
                obs_key = compute_obs_key("otlp_log", svc, ts.isoformat(), msg)
                logs.append(
                    (
                        obs_key,
                        LogLine(
                            id=lid,
                            ts_utc=ts,
                            service_id=svc,
                            level=str(rec.get("severityText", "INFO")).lower(),
                            message=msg,
                            trace_id=rec.get("traceId"),
                            attributes=attrs,
                        ),
                    )
                )

    spans: list[tuple[str, TraceSpan]] = []
    s_idx = 0
    raw_batches = traces_payload.get("resourceSpans") or traces_payload.get("batches") or []
    for rs in raw_batches:
        res_attrs = normalize_otlp_attributes(rs.get("resource", {}).get("attributes", []))
        svc = str(res_attrs.get("service.name", "unknown"))
        for sl in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            for sp in sl.get("spans", []):
                s_idx += 1
                attrs = normalize_otlp_attributes(sp.get("attributes", []))
                start_ns = int(sp["startTimeUnixNano"])
                end_ns = int(sp["endTimeUnixNano"])
                raw_kind = sp.get("kind", 1)
                kind = {
                    2: "SERVER",
                    3: "CLIENT",
                    "SPAN_KIND_SERVER": "SERVER",
                    "SPAN_KIND_CLIENT": "CLIENT",
                }.get(raw_kind, "INTERNAL")
                raw_code = sp.get("status", {}).get("code")
                status = "ERROR" if raw_code in (2, "STATUS_CODE_ERROR") else "OK"
                sid = f"OSPN-{s_idx:03d}"
                obs_key = compute_obs_key("otlp_span", svc, str(start_ns), sp["traceId"] + sp["spanId"])
                spans.append(
                    (
                        obs_key,
                        TraceSpan(
                            id=sid,
                            trace_id=sp["traceId"],
                            span_id=sp["spanId"],
                            parent_span_id=sp.get("parentSpanId") or None,
                            service_id=svc,
                            span_kind=kind,
                            status_code=status,
                            start_ts_utc=datetime.fromtimestamp(start_ns / 1e9, tz=UTC),
                            duration_ms=max(0.0, (end_ns - start_ns) / 1e6),
                            attributes=attrs,
                        ),
                    )
                )
    return logs, spans


def parse_change_events(doc: dict[str, Any]) -> list[ChangeEvent]:
    events: list[ChangeEvent] = []
    for r in doc.get("config_revisions", []):
        events.append(
            ChangeEvent(
                id=r["id"],
                source="git",
                occurred_at=datetime.fromisoformat(r["committed_at"]).astimezone(UTC),
                merged_at=datetime.fromisoformat(r["merged_at"]).astimezone(UTC) if r.get("merged_at") else None,
                synced_at=datetime.fromisoformat(r["synced_at"]).astimezone(UTC) if r.get("synced_at") else None,
                repository=r.get("repository"),
                path=r.get("path"),
                object_kind=r.get("object_kind"),
                object_name=r.get("object_name"),
                field_path=r.get("field"),
                previous_value=r.get("previous_value"),
                current_value=r.get("current_value"),
                commit_sha=r.get("commit_sha"),
                author=r.get("author"),
                message=r.get("message", ""),
                is_emergency=bool(r.get("is_emergency", False)),
            )
        )
    for idx, c in enumerate(doc.get("change_events", []), start=1):
        events.append(
            ChangeEvent(
                id=c.get("id") or f"CHG-{idx:03d}",
                source=c["source"],
                occurred_at=datetime.fromisoformat(c["at"]).astimezone(UTC),
                repository=c.get("repo"),
                path=c.get("path"),
                object_name=c.get("resource") or c.get("app") or c.get("flag"),
                field_path=c.get("field"),
                previous_value=c.get("previous"),
                current_value=c.get("current") or c.get("value"),
                commit_sha=c.get("sha") or c.get("revision"),
                author=c.get("author") or c.get("user") or c.get("actor"),
                merged_by=c.get("merged_by"),
                service_account=c.get("user") if str(c.get("user", "")).startswith("system:serviceaccount") else None,
                signed=c.get("signed"),
                squash=c.get("squash"),
                message=str(c.get("message") or c.get("note") or c.get("event") or ""),
                is_emergency=bool(c.get("is_emergency", False)),
                change_record_id=c.get("change_record"),
            )
        )
    events.sort(key=lambda e: e.occurred_at)
    return events


def parse_prometheus_matrix(
    payload: dict[str, Any], window_start: datetime, window_end: datetime
) -> list[MetricSeries]:
    """Convert Prometheus HTTP query_range matrix response into MEASURED MetricSeries."""
    series: list[MetricSeries] = []
    for idx, item in enumerate(payload.get("data", {}).get("result", []), start=1):
        labels = dict(item.get("metric", {}))
        name = labels.pop("__name__", "unknown_metric")
        pts = tuple(
            (datetime.fromtimestamp(float(ts), tz=UTC), float(val) if val != "NaN" else None)
            for ts, val in item.get("values", [])
        )
        mtype = "gauge" if "active" in name or "ready" in name else "counter"
        series.append(
            MetricSeries(
                id=f"PROM-{idx:03d}",
                name=name,
                metric_type=mtype,
                labels=labels,
                window_start=window_start,
                window_end=window_end,
                series_points=pts,
                origin=TelemetryOrigin.MEASURED,
            )
        )
    return series


def parse_loki_streams(payload: dict[str, Any]) -> list[LogLine]:
    """Convert Loki query_range stream response into normalized LogLine records."""
    logs: list[LogLine] = []
    idx = 0
    for stream_obj in payload.get("data", {}).get("result", []):
        stream_labels = dict(stream_obj.get("stream", {}))
        svc = stream_labels.get("service_name") or stream_labels.get("service") or "unknown"
        lvl = str(stream_labels.get("severity_text", "info")).lower()
        for ts_ns_str, line in stream_obj.get("values", []):
            idx += 1
            ts = datetime.fromtimestamp(int(ts_ns_str) / 1e9, tz=UTC)
            msg = line
            tid = None
            attrs = dict(stream_labels)
            if line.startswith("{"):
                try:
                    parsed = json.loads(line)
                    msg = str(parsed.get("body") or parsed.get("msg") or line)
                    tid = parsed.get("traceid") or parsed.get("traceId") or parsed.get("trace_id")
                    attrs.update(normalize_otlp_attributes(parsed.get("attributes", {})))
                except ValueError:
                    pass
            logs.append(
                LogLine(
                    id=f"LOKI-{idx:03d}",
                    ts_utc=ts,
                    service_id=svc,
                    level=lvl,
                    message=msg,
                    trace_id=tid,
                    attributes=attrs,
                )
            )
    return logs
