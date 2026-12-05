"""R14 Calibration Metrics, §14B Platform Alerts, and Post-Incident Review (PIR) generator (Pure domain_core)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

BST_TZ = UTC


def _to_bst_iso(iso_ts: str | None) -> str:
    if not iso_ts:
        return "N/A"
    try:
        dt = datetime.fromisoformat(iso_ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        bst = dt.astimezone(UTC) + timedelta(hours=6)
        return bst.strftime("%Y-%m-%d %H:%M:%S UTC+6")
    except ValueError:
        return iso_ts


def compute_calibration_metrics(
    incidents: list[dict[str, Any]],
    corrections: list[dict[str, Any]],
    events: list[dict[str, Any]],
    learning_feedback: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute R14 calibration only from explicit operator-reviewed outcome labels."""
    total = len(incidents)
    attributed = [i for i in incidents if i.get("attributed_cause")]
    abstained = [i for i in incidents if i.get("status") == "NEEDS_REVIEW" or i.get("severity") == "UNATTRIBUTED"]

    feedback = learning_feedback or []

    def reviewed_rate(key: str) -> tuple[float | None, int]:
        labels = [row[key] for row in feedback if row.get(key) is not None]
        if not labels:
            return None, 0
        return round(sum(label is True for label in labels) / len(labels), 4), len(labels)

    attr_precision, attr_review_count = reviewed_rate("attribution_correct")
    correct_abstain_rate, abstain_review_count = reviewed_rate("correct_abstention")
    ev_validity, evidence_review_count = reviewed_rate("evidence_path_valid")

    reused_count = sum(
        1
        for e in events
        if e.get("event_type") == "learning_influence_applied"
    )

    return {
        "total_incidents": total,
        "attributed_count": len(attributed),
        "abstained_count": len(abstained),
        "attribution_precision": attr_precision,
        "attribution_reviews": attr_review_count,
        "correct_abstention_rate": correct_abstain_rate,
        "abstention_reviews": abstain_review_count,
        "evidence_path_validity": ev_validity,
        "evidence_path_reviews": evidence_review_count,
        "feedback_records": len(feedback),
        "corrections_recorded": len(corrections),
        "corrections_reused_events": reused_count,
    }


def evaluate_platform_alerts(
    incidents: list[dict[str, Any]],
    events: list[dict[str, Any]],
    worker_heartbeats: list[dict[str, Any]],
    queue_stats: dict[str, Any],
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Evaluate mandatory §14B alerts (3 core + scrape gap) with clear FIRING/CLEARED states."""
    alerts: list[dict[str, Any]] = []

    # 1. Service SLO Burn Threshold Exceeded
    burning = [
        i
        for i in incidents
        if i.get("status") != "RESOLVED"
        and i.get("incident_recommended")
        and (
            (i.get("sli_summary") or {}).get("active_tier") is not None
            or float((i.get("sli_summary") or {}).get("burn_rate_5m_single", 0.0)) >= 14.4
        )
    ]
    alerts.append(
        {
            "alert_id": "ALT-SLO-BURN",
            "alert_name": "SLOBurnThresholdExceeded",
            "state": "FIRING" if burning else "CLEARED",
            "condition_text": "Unresolved incident with burn >= 14.4x or active multi-window burn tier",
            "observation_win": "5m / 1h dual-window",
            "recovery_cond": "All active incidents resolved or burn rate below tier threshold",
            "evidence_json": {"burning_incident_ids": [i["id"] for i in burning]},
        }
    )

    # 2. Worker Stall / Outbox Queue Backlog
    stale_workers: list[str] = []
    for hb in worker_heartbeats:
        ts_raw = hb.get("last_beat_at")
        if ts_raw:
            dt = datetime.fromisoformat(str(ts_raw))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            if (now_utc - dt).total_seconds() > 15.0:
                stale_workers.append(str(hb.get("worker_id", "worker")))

    depth = int(queue_stats.get("pending_count", 0))
    oldest_age = float(queue_stats.get("oldest_age_sec", 0.0))
    worker_firing = bool(stale_workers) or oldest_age > 30.0 or depth >= 10
    alerts.append(
        {
            "alert_id": "ALT-WORKER-STALL",
            "alert_name": "WorkerStalledOrQueueBacklog",
            "state": "FIRING" if worker_firing else "CLEARED",
            "condition_text": "Worker heartbeat >15s stale or outbox queue oldest_age >30s / depth >= 10",
            "observation_win": "15s heartbeat / 30s queue age",
            "recovery_cond": "Worker heartbeat fresh (<=15s) and pending outbox drained",
            "evidence_json": {
                "stale_workers": stale_workers,
                "pending_count": depth,
                "oldest_age_sec": round(oldest_age, 2),
                "registered_workers": len(worker_heartbeats),
            },
        }
    )

    # 3. GitOps Self-Heal Contention
    contention_evs = [
        ev
        for ev in events
        if ev.get("event_type") == "action_refused"
        and (
            (ev.get("payload") or {}).get("guard") in ("self_heal_ownership", "sync_window")
            or "contention" in str(ev.get("note", "")).lower()
            or "self-heal" in str(ev.get("note", "")).lower()
            or "flux kustomization" in str(ev.get("note", "")).lower()
        )
        and any(
            i.get("id") in (ev.get("incident_id"), ev.get("entity_id")) and i.get("status") != "RESOLVED"
            for i in incidents
        )
    ]
    contention_inc_ids = sorted(
        {
            str(i["id"])
            for ev in contention_evs
            for i in incidents
            if i.get("id") in (ev.get("incident_id"), ev.get("entity_id")) and i.get("status") != "RESOLVED"
        }
    )
    alerts.append(
        {
            "alert_id": "ALT-GITOPS-CONTENTION",
            "alert_name": "GitOpsSelfHealContention",
            "state": "FIRING" if contention_evs else "CLEARED",
            "condition_text": "Safety Chain refused direct out-of-band remediation against active self-heal controller",
            "observation_win": "Immediate on action_refused",
            "recovery_cond": "Remediated cleanly via Git PR or affected incident resolved",
            "evidence_json": {"incident_ids": contention_inc_ids},
        }
    )

    # 4. Telemetry Scrape Gap / No-Data
    gap_incs = [
        i
        for i in incidents
        if i.get("status") != "RESOLVED" and bool((i.get("sli_summary") or {}).get("scrape_gap_detected"))
    ]
    alerts.append(
        {
            "alert_id": "ALT-SCRAPE-GAP",
            "alert_name": "TelemetryScrapeGapNoData",
            "state": "FIRING" if gap_incs else "CLEARED",
            "condition_text": "Missing TSDB samples detected in 72h window (>= 2m gap)",
            "observation_win": "72h series inspect",
            "recovery_cond": "Gap incident resolved or scrape continuity restored",
            "evidence_json": {"incident_ids": [i["id"] for i in gap_incs]},
        }
    )

    return alerts


def render_pir_bundle(
    incident: dict[str, Any],
    events: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    calibration: dict[str, Any],
) -> dict[str, Any]:
    """Generate structured R14 Post-Incident Review (PIR) in both JSON and Markdown."""
    claim = incident.get("attributed_cause") or {}
    sli = incident.get("sli_summary") or {}
    inc_id = str(incident["id"])
    learning_events = [event for event in events if event.get("event_type") == "learning_feedback_recorded"]
    influence_events = [event for event in events if event.get("event_type") == "learning_influence_applied"]

    def label(value: Any, *, unknown: str) -> str:
        if value is None:
            return unknown
        return "Yes" if value is True else "No"

    root_cause_summary = (
        f"{claim.get('object_kind')}/{claim.get('object_name')} field `{claim.get('field_path')}` "
        f"({claim.get('previous_value')} -> {claim.get('current_value')}, change `{claim.get('change_event_id')}`)"
        if claim
        else f"Unattributed / Abstained ({incident.get('status')}): {incident.get('severity_reason')}"
    )

    lines = [
        f"# Post-Incident Review — {inc_id} ({incident.get('service_id')})",
        "",
        f"- **Severity:** {incident.get('severity')} ({incident.get('severity_reason')})",
        f"- **Telemetry Provenance:** `[{incident.get('origin_badge')}]`",
        f"- **Current Status:** `{incident.get('status')}` (Certainty: `{incident.get('certainty_level')}`)",
        f"- **Opened (BST):** {_to_bst_iso(incident.get('created_at'))}",
        f"- **Closed (BST):** {_to_bst_iso(incident.get('closed_at'))}",
        "",
        "## 1. Customer & SLO Impact",
        (
            f"- **User-Visible Error Rate:** {float(sli.get('user_visible_error_rate', 0.0)) * 100:.2f}% "
            f"({sli.get('user_visible_errors', 0)}/{sli.get('user_visible_total', 0)} reqs)"
        ),
        (
            f"- **Internal Error Rate:** {float(sli.get('internal_error_rate', 0.0)) * 100:.2f}% "
            f"(Retry amplification: {float(sli.get('amplification_factor', 1.0)):.2f}x)"
        ),
        f"- **P99 Latency:** {float(sli.get('p99_latency_ms', 0.0)):.1f} ms",
        (
            f"- **30d Error Budget Consumed:** {float(incident.get('error_budget_consumed', 0.0)) * 100:.2f}% "
            f"({float(incident.get('error_budget_remaining', 1.0)) * 100:.2f}% remaining)"
        ),
        "",
        "## 2. Root Cause & Ruled-Out Alternatives",
        f"- **Attributed Cause:** {root_cause_summary}",
        f"- **Narrative:** {claim.get('narrative', 'No automated causal claim emitted.')}",
    ]
    for r in incident.get("ruled_out") or []:
        lines.append(f"  - Ruled out: {r}")

    lines.extend(
        [
            "",
            "## 3. Safety Checks, Remediation & Verification Split",
            f"- **Plans Proposed:** {len(plans)}",
            f"- **Cause Removed:** `{incident.get('cause_removed')}` | **Symptom Resolved:** `{incident.get('symptom_resolved')}` | **Verified:** `{incident.get('recovery_verified')}`",
            "",
            "## 4. Platform Calibration Snapshot (R14)",
            f"- Attribution Precision: {calibration.get('attribution_precision') if calibration.get('attribution_precision') is not None else 'Not enough reviewed labels'}",
            f"- Correct Abstention Rate: {calibration.get('correct_abstention_rate') if calibration.get('correct_abstention_rate') is not None else 'Not enough reviewed labels'}",
            f"- Evidence Path Validity: {calibration.get('evidence_path_validity') if calibration.get('evidence_path_validity') is not None else 'Not enough reviewed labels'}",
            "",
            "",
            "## 5. Learning Review & Subsequent Influence (R14)",
        ]
    )
    if learning_events:
        for event in learning_events:
            outcome = event.get("payload") or {}
            lines.extend(
                [
                    f"- Attribution correct: **{label(outcome.get('attribution_correct'), unknown='Not labeled')}**",
                    f"- Abstention correct: **{label(outcome.get('correct_abstention'), unknown='Not labeled')}**",
                    f"- Evidence path valid: **{label(outcome.get('evidence_path_valid'), unknown='Not checked')}**",
                    (
                        f"- Operator decision: `{outcome.get('operator_decision', 'unknown')}` · "
                        f"Correction: `{outcome.get('correction_id') or 'none'}` · "
                        f"Reviewed by {event.get('actor', 'operator')}"
                    ),
                    f"- Operator rationale: {outcome.get('operator_rationale') or 'Not provided'}",
                ]
            )
    else:
        lines.append("- No operator learning review has been recorded for this incident.")
    for event in influence_events:
        outcome = event.get("payload") or {}
        adjustments = outcome.get("candidate_adjustments") or []
        lines.append(
            f"- Later decision used {outcome.get('training_examples', 0)} reviewed candidate labels from "
            f"{', '.join(outcome.get('correction_ids') or []) or 'no identified correction'}."
        )
        for adjustment in adjustments:
            lines.append(
                f"  - Candidate `{adjustment.get('change_id')}` `{adjustment.get('field_path')}` "
                f"score adjustment: {adjustment.get('score_adjustment', 0):+} points."
            )
    lines.extend(["", "## 6. Audit Timeline (UTC+6 / BST)"])
    for ev in events:
        lines.append(
            f"- `{_to_bst_iso(ev.get('timestamp'))}` — **{ev.get('event_type')}** ({ev.get('actor')}): {ev.get('note')}"
        )

    markdown = "\n".join(lines) + "\n"
    return {
        "incident_id": inc_id,
        "origin_badge": incident.get("origin_badge"),
        "root_cause": root_cause_summary,
        "status": incident.get("status"),
        "calibration": calibration,
        "markdown": markdown,
    }
