"""API & Outbox Worker integration tests for R13 Meta-OTel, R14 Calibration/PIR, R17 Outbox, and Errata #5 budget display."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.container import PlatformContainer
from api.main import create_app
from worker.main import run_once


def test_meta_otel_prometheus_calibration_pir_outbox_and_scenario_a_budget(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parent.parent.parent
    ctr = PlatformContainer.from_root(root, git_repo_dir=tmp_path / "gitops")
    client = TestClient(create_app(ctr))

    sre_token = client.post("/api/v1/auth/demo-switch", json={"persona_id": "sre-oncall"}).json()["access_token"]
    sre_hdr = {"Authorization": f"Bearer {sre_token}"}

    # Scenario A exposes short-window Tier 1 burn AND ~98.36% live remaining budget before closure
    ds_a = client.post("/api/v1/datasets/load", json={"scenario": "A", "reading_mode": "corrected"}).json()["dataset_id"]
    ev = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_a, "service_id": "payments-api"}).json()
    inc = ev["incident"]
    assert inc["sli_summary"]["tier_evaluations"][0]["short_burn"] >= 14.4
    assert 0.98 < inc["error_budget_remaining"] < 0.99

    # Run reasoning cascade (enqueues outbox message) and drain via worker
    ana = client.post(f"/api/v1/incidents/{inc['id']}/analyze", headers=sre_hdr, json={"mode": "rules"})
    assert ana.status_code == 200
    assert ctr.audit_store.queue_stats()["pending_count"] >= 1

    tick = run_once(store=ctr.audit_store, worker_id="worker-test-1")
    assert tick["processed"] >= 1
    assert ctr.audit_store.queue_stats()["pending_count"] == 0

    # Admin Telemetry & §14B Alerts
    admin = client.get("/api/v1/admin/telemetry")
    assert admin.status_code == 200
    adm = admin.json()
    assert adm["outbox_queue"]["done_count"] >= 1
    alerts = {a["alert_name"]: a["state"] for a in adm["alerts"]}
    assert alerts["SLOBurnThresholdExceeded"] == "FIRING"
    assert alerts["WorkerStalledOrQueueBacklog"] == "CLEARED"

    # Prometheus /metrics endpoint
    met = client.get("/metrics")
    assert met.status_code == 200
    assert "cha_bagan_http_requests_total" in met.text
    assert "cha_bagan_active_incidents" in met.text

    # Calibration & PIR export
    cal = client.get("/api/v1/calibration")
    assert cal.status_code == 200
    assert cal.json()["metrics"]["evidence_path_validity"] is None

    pir_md = client.get(f"/api/v1/incidents/{inc['id']}/pir?format=markdown")
    assert pir_md.status_code == 200
    assert f"# Post-Incident Review — {inc['id']}" in pir_md.text
    assert "98.36% remaining" in pir_md.text

    # Worker Stall -> FIRING alert -> run_once clears it cleanly
    ctr.audit_store.worker_heartbeats["worker-test-1"]["last_beat_at"] = "2020-01-01T00:00:00+00:00"
    stalled_alerts = {a["alert_name"]: a["state"] for a in client.get("/api/v1/admin/telemetry").json()["alerts"]}
    assert stalled_alerts["WorkerStalledOrQueueBacklog"] == "FIRING"
    run_once(store=ctr.audit_store, worker_id="worker-test-1")
    recovered_alerts = {a["alert_name"]: a["state"] for a in client.get("/api/v1/admin/telemetry").json()["alerts"]}
    assert recovered_alerts["WorkerStalledOrQueueBacklog"] == "CLEARED"

    # R14 Learning Loop: operator correction on INC-001 influences subsequent INC-002 attribution & reasoning
    orig_field = inc["attributed_cause"]["field_path"]
    alt_field = (
        "trafficPolicy.connectionPool.tcp.maxConnections"
        if orig_field != "trafficPolicy.connectionPool.tcp.maxConnections"
        else "trafficPolicy.connectionPool.http.http1MaxPendingRequests"
    )
    corr = client.post(
        f"/api/v1/incidents/{inc['id']}/attribution",
        headers=sre_hdr,
        json={
            "decision": "confirm",
            "object_kind": "DestinationRule",
            "object_name": "ledger-service",
            "field": alt_field,
            "previous_value": "200",
            "current_value": "20",
            "change_event": "a41f9c2",
            "rationale": "Explicit pool limit field prioritized",
        },
    )
    assert corr.status_code == 200
    feedback = ctr.audit_store.list_learning_feedback()
    assert feedback[-1]["attribution_correct"] is False
    assert feedback[-1]["evidence_path_valid"] is True
    assert feedback[-1]["correction_id"]
    reviewed_pir = client.get(f"/api/v1/incidents/{inc['id']}/pir?format=markdown")
    assert "Attribution correct: **No**" in reviewed_pir.text
    assert "Evidence path valid: **Yes**" in reviewed_pir.text
    assert feedback[-1]["correction_id"] in reviewed_pir.text
    ev2 = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_a, "service_id": "payments-api"}).json()
    inc2_id = ev2["incident"]["id"]
    assert len(ev2["attribution"]["influenced_by_corrections"]) >= 1
    assert ev2["attribution"]["learning_example_count"] >= 2
    assert any(candidate["learning_adjustment"] for candidate in ev2["attribution"]["ranked_candidates"])
    ana2 = client.post(f"/api/v1/incidents/{inc2_id}/analyze", headers=sre_hdr, json={"mode": "rules"}).json()
    assert len(ana2["analysis"]["prior_corrections_applied"]) >= 1
    updated_calibration = client.get("/api/v1/calibration").json()
    assert updated_calibration["metrics"]["corrections_recorded"] >= 1
    assert updated_calibration["metrics"]["attribution_precision"] == 0.0
    assert updated_calibration["learning_model"]["training_examples"] >= 2


def test_r14_records_explicit_abstention_review(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parent.parent.parent
    ctr = PlatformContainer.from_root(root, git_repo_dir=tmp_path / "gitops")
    client = TestClient(create_app(ctr))
    sre_token = client.post("/api/v1/auth/demo-switch", json={"persona_id": "sre-oncall"}).json()["access_token"]
    sre_hdr = {"Authorization": f"Bearer {sre_token}"}

    dataset_id = client.post("/api/v1/datasets/load", json={"scenario": "P"}).json()["dataset_id"]
    incident = client.post(
        "/api/v1/incidents/evaluate",
        json={"dataset_id": dataset_id, "service_id": "payments-api"},
    ).json()["incident"]
    decision = client.post(
        f"/api/v1/incidents/{incident['id']}/attribution",
        headers=sre_hdr,
        json={
            "decision": "decline",
            "object_kind": "DestinationRule",
            "object_name": "payments-api",
            "field": "trafficPolicy.connectionPool.tcp.maxConnections",
            "change_event": "manual-review",
            "abstention_correct": True,
            "rationale": "Traces and logs are absent; withholding a cause is correct",
        },
    )

    assert decision.status_code == 200
    assert decision.json()["attributed_cause"] is None
    outcome = ctr.audit_store.list_learning_feedback()[-1]
    assert outcome["attribution_correct"] is None
    assert outcome["correct_abstention"] is True
    assert outcome["evidence_path_valid"] is None
    assert "Abstention correct: **Yes**" in client.get(
        f"/api/v1/incidents/{incident['id']}/pir?format=markdown"
    ).text
    metrics = client.get("/api/v1/calibration").json()["metrics"]
    assert metrics["correct_abstention_rate"] == 1.0
    assert metrics["abstention_reviews"] == 1

    attributed_dataset = client.post(
        "/api/v1/datasets/load",
        json={"scenario": "A", "reading_mode": "corrected"},
    ).json()["dataset_id"]
    attributed = client.post(
        "/api/v1/incidents/evaluate",
        json={"dataset_id": attributed_dataset, "service_id": "payments-api"},
    ).json()["incident"]
    rejected = client.post(
        f"/api/v1/incidents/{attributed['id']}/attribution",
        headers=sre_hdr,
        json={
            "decision": "decline",
            "object_kind": "DestinationRule",
            "object_name": attributed["attributed_cause"]["object_name"],
            "field": attributed["attributed_cause"]["field_path"],
            "change_event": attributed["attributed_cause"]["change_event_id"],
            "abstention_correct": False,
            "rationale": "The evidence does not justify this specific claim",
        },
    )
    assert rejected.status_code == 200
    assert rejected.json()["attributed_cause"] is None
    rejected_outcome = ctr.audit_store.list_learning_feedback()[-1]
    assert rejected_outcome["attribution_correct"] is False
    assert rejected_outcome["correct_abstention"] is False
