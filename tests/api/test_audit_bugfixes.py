"""Regression tests verifying all backend audit bug fixes (B1-B7)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from adapters.telemetry.fixture_adapter import FixtureTelemetryRepository
from api.container import PlatformContainer
from api.main import create_app


def _client(tmp_path: Path) -> tuple[TestClient, PlatformContainer]:
    root = Path(__file__).resolve().parent.parent.parent
    ctr = PlatformContainer.from_root(root, git_repo_dir=tmp_path / "gitops-audit")
    return TestClient(create_app(ctr)), ctr


def _token(client: TestClient, persona_id: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/demo-switch", json={"persona_id": persona_id})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_gitops_contention_alert_fires_and_clears_and_event_ids_correct(tmp_path: Path) -> None:
    """B1: _append_event sets incident_id=INC-xxx and §14B GitOpsSelfHealContention fires on action_refused."""
    client, _ = _client(tmp_path)
    sre_hdr = _token(client, "sre-oncall")
    plat_hdr = _token(client, "platform-mesh")
    admin_hdr = _token(client, "admin-ops")

    ds_g = client.post("/api/v1/datasets/load", json={"scenario": "G", "reading_mode": "corrected"}).json()["dataset_id"]
    inc_g = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_g, "service_id": "payments-api"}).json()["incident"]["id"]
    plan_g = client.post(f"/api/v1/incidents/{inc_g}/plans", headers=sre_hdr, json={"execution_mode": "out_of_band"}).json()["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_g}/approvals", headers=sre_hdr, json={"plan_id": plan_g, "decision": "approve"})

    refused = client.post(
        f"/api/v1/incidents/{inc_g}/actions",
        headers=sre_hdr,
        json={
            "plan_id": plan_g,
            "action_id": "ACT-G-CONTENTION",
            "action": "roll_back",
            "target": "DestinationRule/ledger-service",
            "idempotency_key": "idem-b1-g",
            "dry_run": False,
        },
    )
    assert refused.status_code == 409
    assert refused.json()["error"] == "CONTROLLER_CONTENTION"

    # Verify event has entity_id=ACT-G-CONTENTION and incident_id=inc_g
    act_hist = client.get("/api/v1/history/ACT-G-CONTENTION").json()["events"]
    assert len(act_hist) == 1
    assert act_hist[0]["incident_id"] == inc_g
    assert act_hist[0]["entity_id"] == "ACT-G-CONTENTION"

    # §14B Alert #3 (GitOpsSelfHealContention) MUST now be FIRING!
    adm = client.get("/api/v1/admin/telemetry").json()
    alerts = {a["alert_name"]: a for a in adm["alerts"]}
    assert alerts["GitOpsSelfHealContention"]["state"] == "FIRING"
    assert inc_g in alerts["GitOpsSelfHealContention"]["evidence_json"]["incident_ids"]

    # Remediate via GitOps PR Saga and close via PLATFORM_ADMIN (B7) -> alert clears!
    client.patch("/api/v1/controls/adapters", headers=plat_hdr, json={"remediation": "git_pr"})
    plan_pr = client.post(f"/api/v1/incidents/{inc_g}/plans", headers=sre_hdr, json={"execution_mode": "git_pr"}).json()["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_g}/approvals", headers=sre_hdr, json={"plan_id": plan_pr, "decision": "approve"})
    client.post(
        f"/api/v1/incidents/{inc_g}/actions",
        headers=sre_hdr,
        json={
            "plan_id": plan_pr,
            "action_id": "ACT-G-PR",
            "action": "open_revert_pr",
            "target": "DestinationRule/ledger-service",
            "idempotency_key": "idem-b1-pr",
            "dry_run": False,
        },
    )
    client.post(f"/api/v1/incidents/{inc_g}/verification", headers=sre_hdr, json={"cause_removed": True, "symptom_resolved": True})
    closed = client.post(f"/api/v1/incidents/{inc_g}/closure", headers=admin_hdr, json={"summary": "Admin closed after PR saga"})
    assert closed.status_code == 200
    assert closed.json()["incident"]["status"] == "RESOLVED"

    alerts_after = {a["alert_name"]: a for a in client.get("/api/v1/admin/telemetry").json()["alerts"]}
    assert alerts_after["GitOpsSelfHealContention"]["state"] == "CLEARED"


def test_72h_rolling_slo_recompute_and_enum_validation_422(tmp_path: Path) -> None:
    """B2: Recomputing SLO with lookback_mode='rolling_72h' succeeds (200), invalid enums return 422."""
    client, _ = _client(tmp_path)
    sre_hdr = _token(client, "sre-oncall")

    ds_i = client.post("/api/v1/datasets/load", json={"scenario": "I"}).json()["dataset_id"]
    inc_i = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_i, "service_id": "payments-api"}).json()["incident"]
    assert inc_i["sli_summary"]["lookback_mode"] == "rolling_72h"

    patch_ok = client.patch(
        "/api/v1/slo/payments-api",
        json={"objective": 0.99, "lookback_mode": "rolling_72h", "exclusions": {"canary-route": True}},
    )
    assert patch_ok.status_code == 200

    assert client.patch("/api/v1/slo/payments-api", json={"lookback_mode": "bogus_mode"}).status_code == 422
    assert client.patch("/api/v1/slo/payments-api", json={"budgeting_method": "bogus"}).status_code == 422
    assert client.patch(f"/api/v1/incidents/{inc_i['id']}", headers=sre_hdr, json={"severity": "SEV-99"}).status_code == 422
    assert client.patch(f"/api/v1/incidents/{inc_i['id']}", headers=sre_hdr, json={"status": "BOGUS"}).status_code == 422


def test_dry_run_preview_edit_and_approve_plans_list_and_idempotency_conflict(tmp_path: Path) -> None:
    """B3, B4, B5, B7: Dry-run does not mutate status/key; edit_and_approve preserves original_json; plans endpoint works."""
    client, ctr = _client(tmp_path)
    sre_hdr = _token(client, "sre-oncall")

    ds_a = client.post("/api/v1/datasets/load", json={"scenario": "A", "reading_mode": "corrected"}).json()["dataset_id"]
    inc_a = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_a, "service_id": "payments-api"}).json()["incident"]["id"]
    ds_b = client.post("/api/v1/datasets/load", json={"scenario": "E", "reading_mode": "corrected"}).json()["dataset_id"]
    inc_b = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_b, "service_id": "payments-api"}).json()["incident"]["id"]

    p_res = client.post(f"/api/v1/incidents/{inc_a}/plans", headers=sre_hdr, json={"execution_mode": "simulated"}).json()
    plan_id = p_res["plan"]["id"]
    orig_actions = p_res["plan"]["actions"]

    # GET /api/v1/incidents/{id}/plans returns persisted plans
    plans_list = client.get(f"/api/v1/incidents/{inc_a}/plans")
    assert plans_list.status_code == 200
    assert len(plans_list.json()["plans"]) == 1

    # edit_and_approve preserves original_actions != edited_actions
    edited = [{"ladder_level": "roll_back", "action": "roll_back", "target": "DestinationRule/ledger-service", "custom_note": "narrowed"}]
    appr = client.post(
        f"/api/v1/incidents/{inc_a}/approvals",
        headers=sre_hdr,
        json={"plan_id": plan_id, "decision": "edit_and_approve", "edited_actions": edited, "rationale": "Narrowed scope"},
    )
    assert appr.status_code == 200
    corrs = ctr.audit_store.list_all_corrections()
    assert corrs[-1]["original_json"]["actions"] == orig_actions
    assert corrs[-1]["corrected_json"]["actions"] == edited

    # Dry-run previews Saga without moving incident to VERIFYING or consuming idempotency_key
    dry = client.post(
        f"/api/v1/incidents/{inc_a}/actions",
        headers=sre_hdr,
        json={
            "plan_id": plan_id,
            "action_id": "ACT-DRY",
            "action": "roll_back",
            "target": "DestinationRule/ledger-service",
            "idempotency_key": "shared-idem-key",
            "dry_run": True,
        },
    )
    assert dry.status_code == 200
    assert dry.json()["dry_run"] is True
    assert dry.json()["incident"]["status"] == "EXECUTING"

    # Real execution with same key now transitions to VERIFYING
    real = client.post(
        f"/api/v1/incidents/{inc_a}/actions",
        headers=sre_hdr,
        json={
            "plan_id": plan_id,
            "action_id": "ACT-REAL",
            "action": "roll_back",
            "target": "DestinationRule/ledger-service",
            "idempotency_key": "shared-idem-key",
            "dry_run": False,
        },
    )
    assert real.status_code == 200
    assert real.json()["incident"]["status"] == "VERIFYING"

    # Replay increments persisted replay_count
    rep = client.post(
        f"/api/v1/incidents/{inc_a}/actions",
        headers=sre_hdr,
        json={
            "plan_id": plan_id,
            "action_id": "ACT-REAL",
            "action": "roll_back",
            "target": "DestinationRule/ledger-service",
            "idempotency_key": "shared-idem-key",
            "dry_run": False,
        },
    )
    assert rep.status_code == 200 and rep.json()["replayed"] is True
    assert ctr.audit_store.get_idempotency("shared-idem-key")["replay_count"] == 1

    # Reusing same idempotency_key on a DIFFERENT incident raises 409 IDEMPOTENCY_KEY_CONFLICT
    plan_b = client.post(f"/api/v1/incidents/{inc_b}/plans", headers=sre_hdr, json={"execution_mode": "simulated"}).json()["plan"]["id"]
    conflict = client.post(
        f"/api/v1/incidents/{inc_b}/actions",
        headers=sre_hdr,
        json={
            "plan_id": plan_b,
            "action_id": "ACT-B",
            "action": "roll_back",
            "target": "Pod/payments-api",
            "idempotency_key": "shared-idem-key",
            "dry_run": False,
        },
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_simulated_dataset_rehydrates_across_fresh_replica() -> None:
    """B6: Fresh replica FixtureTelemetryRepository deterministically rehydrates sim-... dataset IDs."""
    root = Path(__file__).resolve().parent.parent.parent / "fixtures"
    repo1 = FixtureTelemetryRepository(root)
    sim1 = repo1.inject_fault("payments-api", "tx_failure", merchant_id="M-1007", duration_minutes=2, rps=8)
    ds_id = sim1["dataset_id"]

    repo2 = FixtureTelemetryRepository(root)
    rehydrated = repo2.get_dataset_meta(ds_id)
    assert rehydrated is not None
    assert rehydrated["transactions"] == sim1["transactions"]
    assert len(repo2.list_requests(ds_id, "payments-api")) == len(repo1.list_requests(ds_id, "payments-api"))


def test_incident_timeline_series_and_sse_stream_once(tmp_path: Path) -> None:
    """Verify causal time-series buckets (Part I & 72h Part II) and SSE platform_sync stream."""
    client, _ = _client(tmp_path)

    # Part I Scenario A timeline series + attributed causal marker
    ds_a = client.post("/api/v1/datasets/load", json={"scenario": "A", "reading_mode": "corrected"}).json()["dataset_id"]
    inc_a = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_a, "service_id": "payments-api"}).json()["incident"]["id"]
    ts_a = client.get(f"/api/v1/incidents/{inc_a}/timeline-series")
    assert ts_a.status_code == 200
    body_a = ts_a.json()
    assert len(body_a["points"]) == 30
    assert any(m["is_attributed_cause"] for m in body_a["change_markers"])

    # Part II 72h Scenario I timeline series (last 60m with scrape_gap / counter_reset / change markers)
    ds_i = client.post("/api/v1/datasets/load", json={"scenario": "I"}).json()["dataset_id"]
    inc_i = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_i, "service_id": "payments-api"}).json()["incident"]["id"]
    ts_i = client.get(f"/api/v1/incidents/{inc_i}/timeline-series")
    assert ts_i.status_code == 200
    body_i = ts_i.json()
    assert len(body_i["points"]) == 60
    assert body_i["series_diagnostics"]["scrape_gap_detected"] is True
    assert body_i["series_diagnostics"]["scrape_gap_minutes"] >= 2
    assert any(m["is_attributed_cause"] for m in body_i["change_markers"])

    # SSE stream (?once=true) yields valid text/event-stream frame
    sse = client.get("/api/v1/events/stream?once=true")
    assert sse.status_code == 200
    assert "text/event-stream" in sse.headers["content-type"]
    assert "event: platform_sync" in sse.text

