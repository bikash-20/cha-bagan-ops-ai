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
    assert cal.json()["metrics"]["evidence_path_validity"] == 1.0

    pir_md = client.get(f"/api/v1/incidents/{inc['id']}/pir?format=markdown")
    assert pir_md.status_code == 200
    assert f"# Post-Incident Review — {inc['id']}" in pir_md.text
    assert "98.36% remaining" in pir_md.text
