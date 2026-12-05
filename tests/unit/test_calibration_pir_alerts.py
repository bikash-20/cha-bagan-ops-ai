"""Unit tests for R14 calibration metrics, §14B platform alerts firing/clearing, and PIR generation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from domain_core.calibration import (
    compute_calibration_metrics,
    evaluate_platform_alerts,
    render_pir_bundle,
)


def test_calibration_alerts_firing_and_clearing_and_pir_bundle() -> None:
    now = datetime(2026, 12, 4, 16, 0, tzinfo=UTC)
    incidents = [
        {
            "id": "INC-001",
            "service_id": "payments-api",
            "origin_badge": "SIMULATED",
            "status": "ATTRIBUTED",
            "severity": "SEV-1",
            "severity_reason": "Tier 1 burn",
            "certainty_level": "HIGH_EVIDENCE_CORROBORATED",
            "incident_recommended": True,
            "missing_evidence": [],
            "error_budget_consumed": 0.0164,
            "error_budget_remaining": 0.9836,
            "sli_summary": {"active_tier": None, "burn_rate_5m_single": 142.0, "user_visible_error_rate": 0.142, "user_visible_errors": 4260, "user_visible_total": 30000, "internal_error_rate": 0.142, "amplification_factor": 1.0, "p99_latency_ms": 58.0},
            "attributed_cause": {
                "object_kind": "DestinationRule",
                "object_name": "ledger-service",
                "field_path": "trafficPolicy.connectionPool.tcp.maxConnections",
                "previous_value": "200",
                "current_value": "20",
                "change_event_id": "a41f9c2",
                "evidence_ids": ["MET-A4", "LOG-A1"],
                "narrative": "Pool reduction triggered UO.",
            },
            "ruled_out": ["payments-api healthy"],
            "created_at": now.isoformat(),
            "closed_at": None,
        },
        {
            "id": "INC-002",
            "service_id": "payments-api",
            "origin_badge": "SIMULATED",
            "status": "NEEDS_REVIEW",
            "severity": "UNATTRIBUTED",
            "severity_reason": "Blind spot",
            "certainty_level": "INSUFFICIENT_EVIDENCE",
            "incident_recommended": True,
            "missing_evidence": ["otlp_traces_absent"],
            "attributed_cause": None,
            "sli_summary": {"scrape_gap_detected": True, "burn_rate_5m_single": 0.0},
        },
    ]
    events = [
        {"incident_id": "INC-001", "event_type": "action_refused", "actor": "sre", "note": "Controller contention self-heal"},
    ]

    cal = compute_calibration_metrics(incidents, corrections=[], events=events)
    assert cal["attribution_precision"] is None
    assert cal["correct_abstention_rate"] is None
    assert cal["evidence_path_validity"] is None

    reviewed = compute_calibration_metrics(
        incidents,
        corrections=[],
        events=events,
        learning_feedback=[
            {
                "attribution_correct": False,
                "correct_abstention": True,
                "evidence_path_valid": True,
            },
            {
                "attribution_correct": True,
                "correct_abstention": None,
                "evidence_path_valid": False,
            },
        ],
    )
    assert reviewed["attribution_precision"] == 0.5
    assert reviewed["attribution_reviews"] == 2
    assert reviewed["correct_abstention_rate"] == 1.0
    assert reviewed["abstention_reviews"] == 1
    assert reviewed["evidence_path_validity"] == 0.5

    # Stale worker + burning incident + contention + scrape gap -> all 4 alerts FIRING
    stale_hbs = [{"worker_id": "worker-1", "last_beat_at": (now - timedelta(seconds=25)).isoformat()}]
    firing = {a["alert_name"]: a["state"] for a in evaluate_platform_alerts(incidents, events, stale_hbs, {"pending_count": 0, "oldest_age_sec": 0.0}, now)}
    assert firing["SLOBurnThresholdExceeded"] == "FIRING"
    assert firing["WorkerStalledOrQueueBacklog"] == "FIRING"
    assert firing["GitOpsSelfHealContention"] == "FIRING"
    assert firing["TelemetryScrapeGapNoData"] == "FIRING"

    # Once incidents RESOLVED and worker heartbeat fresh -> all 4 alerts CLEARED
    resolved = [{**i, "status": "RESOLVED"} for i in incidents]
    fresh_hbs = [{"worker_id": "worker-1", "last_beat_at": (now - timedelta(seconds=2)).isoformat()}]
    cleared = {a["alert_name"]: a["state"] for a in evaluate_platform_alerts(resolved, events, fresh_hbs, {"pending_count": 0, "oldest_age_sec": 0.0}, now)}
    assert all(v == "CLEARED" for v in cleared.values())

    pir = render_pir_bundle(incidents[0], events, plans=[], calibration=cal)
    assert "# Post-Incident Review — INC-001" in pir["markdown"]
    assert "UTC+6" in pir["markdown"]
    assert "98.36% remaining" in pir["markdown"]
