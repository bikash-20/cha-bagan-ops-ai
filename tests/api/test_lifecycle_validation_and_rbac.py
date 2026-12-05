"""TDD API tests for Attribute -> Safety -> Approval -> Remediation -> Verification -> Closure and §12 validation order."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.container import PlatformContainer
from api.main import create_app


def _client(tmp_path: Path) -> TestClient:
    root = Path(__file__).resolve().parent.parent.parent
    ctr = PlatformContainer.from_root(root, git_repo_dir=tmp_path / "gitops-repo")
    return TestClient(create_app(ctr))


def _token(client: TestClient, persona_id: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/demo-switch", json={"persona_id": persona_id})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_full_lifecycle_validation_order_idempotent_replay_and_rbac(tmp_path: Path) -> None:
    client = _client(tmp_path)
    sre_hdr = _token(client, "sre-oncall")
    owner_hdr = _token(client, "ledger-owner")
    pay_owner_hdr = _token(client, "payments-owner")
    mgr_hdr = _token(client, "eng-manager")
    admin_hdr = _token(client, "admin-ops")

    # Quick-toggle endpoint returns the 2 primary demo roles + full 6 personas
    personas = client.get("/api/v1/auth/personas").json()
    assert len(personas["quick_toggle"]) == 2
    assert {p["role"] for p in personas["quick_toggle"]} == {"SRE_ONCALL", "SERVICE_OWNER"}
    assert len(personas["all_personas"]) == 6

    # Load Scenario F (human changed 22m ago + EMERGENCY-1142)
    ds_f = client.post("/api/v1/datasets/load", json={"scenario": "F", "reading_mode": "corrected"}).json()["dataset_id"]
    ev_f = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_f, "service_id": "payments-api"}).json()
    inc_id = ev_f["incident"]["id"]
    assert ev_f["incident"]["status"] == "ATTRIBUTED"

    # Unauthenticated mutation fails with 401
    assert client.post(f"/api/v1/incidents/{inc_id}/plans", json={}).status_code == 401

    # Ledger SERVICE_OWNER can confirm attribution on TEAM-LEDGER, but cannot close global incident (403)
    attr_res = client.post(
        f"/api/v1/incidents/{inc_id}/attribution",
        headers=owner_hdr,
        json={
            "decision": "confirm",
            "object_kind": "DestinationRule",
            "object_name": "ledger-service",
            "field": "trafficPolicy.connectionPool.tcp.maxConnections",
            "previous_value": "200",
            "current_value": "20",
            "change_event": "f3e8d21",
            "ruled_out": ["payments-api pods healthy"],
            "rationale": "Confirmed by TEAM-LEDGER owner",
        },
    )
    assert attr_res.status_code == 200
    # Cross-team SERVICE_OWNER cannot confirm attribution for TEAM-LEDGER, nor close incidents (403)
    cross_team = client.post(
        f"/api/v1/incidents/{inc_id}/attribution",
        headers=pay_owner_hdr,
        json={
            "decision": "confirm",
            "object_kind": "DestinationRule",
            "object_name": "ledger-service",
            "field": "trafficPolicy.connectionPool.tcp.maxConnections",
            "previous_value": "200",
            "current_value": "20",
            "change_event": "f3e8d21",
            "ruled_out": [],
            "rationale": "Wrong team attempt",
        },
    )
    assert cross_team.status_code == 403
    assert client.post(f"/api/v1/incidents/{inc_id}/closure", headers=owner_hdr, json={"summary": "owner cannot close"}).status_code == 403

    # Engineering manager is strictly read-only (403)
    assert client.post(f"/api/v1/incidents/{inc_id}/plans", headers=mgr_hdr, json={}).status_code == 403

    # SRE creates remediation plan -> held AWAITING_APPROVAL due to human-recency + emergency
    plan_res = client.post(
        f"/api/v1/incidents/{inc_id}/plans",
        headers=sre_hdr,
        json={"execution_mode": "out_of_band"},
    )
    assert plan_res.status_code == 200
    plan_id = plan_res.json()["plan"]["id"]
    assert plan_res.json()["incident"]["status"] == "AWAITING_APPROVAL"
    assert plan_res.json()["plan"]["impact_estimate"]["origin_badge"] == "SIMULATED"

    # §12 Check 1: Unapproved action submission against Scenario F fails with 409 RECENT_HUMAN_CHANGE and writes action_refused
    action_body = {
        "plan_id": plan_id,
        "action_id": "ACT-001",
        "action": "roll_back",
        "target": "DestinationRule/ledger-service",
        "idempotency_key": "revert-f-001",
        "dry_run": False,
    }
    refused = client.post(f"/api/v1/incidents/{inc_id}/actions", headers=sre_hdr, json=action_body)
    assert refused.status_code == 409
    assert refused.json()["error"] == "RECENT_HUMAN_CHANGE"
    assert "tanvir.ahmed" in refused.json()["detail"]

    # §12 Step 1 (422) runs BEFORE Step 2 (404) & Step 4 (401)
    assert client.post("/api/v1/incidents/INC-MISSING/actions", json={"action_id": "X"}).status_code == 422
    # §12 Check 2: Unknown incident/plan returns 404 RECORD_NOT_FOUND
    assert client.post("/api/v1/incidents/INC-MISSING/actions", headers=sre_hdr, json=action_body).status_code == 404

    # §12 Check 3: Closure without recorded verification returns 409 VERIFICATION_REQUIRED
    unverified_close = client.post(
        f"/api/v1/incidents/{inc_id}/closure",
        headers=sre_hdr,
        json={"summary": "close early"},
    )
    assert unverified_close.status_code == 409
    assert unverified_close.json()["error"] == "VERIFICATION_REQUIRED"

    # §12 Check 4: SRE approves plan -> executes action once -> moves to VERIFYING
    appr = client.post(
        f"/api/v1/incidents/{inc_id}/approvals",
        headers=sre_hdr,
        json={"plan_id": plan_id, "decision": "approve", "rationale": "Emergency mitigated, safe to restore pool"},
    )
    assert appr.status_code == 200

    # SERVICE_OWNER cannot execute action (403)
    assert client.post(f"/api/v1/incidents/{inc_id}/actions", headers=owner_hdr, json=action_body).status_code == 403

    executed = client.post(f"/api/v1/incidents/{inc_id}/actions", headers=sre_hdr, json=action_body)
    assert executed.status_code == 200
    assert executed.json()["replayed"] is False
    assert executed.json()["incident"]["status"] == "VERIFYING"

    # §12 Check 5: Verify -> Human Closure -> RESOLVED
    ver = client.post(
        f"/api/v1/incidents/{inc_id}/verification",
        headers=sre_hdr,
        json={"cause_removed": True, "symptom_resolved": True},
    )
    assert ver.status_code == 200 and ver.json()["verified"] is True

    closed = client.post(
        f"/api/v1/incidents/{inc_id}/closure",
        headers=sre_hdr,
        json={"summary": "Restored DestinationRule maxConnections 20 -> 200"},
    )
    assert closed.status_code == 200
    assert closed.json()["incident"]["status"] == "RESOLVED"

    # CRITICAL §12 Validation Order: Replaying same idempotency_key AFTER RESOLVED must return 200 action_replayed, NOT 409!
    replayed = client.post(f"/api/v1/incidents/{inc_id}/actions", headers=sre_hdr, json=action_body)
    assert replayed.status_code == 200
    assert replayed.json()["replayed"] is True

    # Audit trail preserves action_refused, action_executed, recovery_verified, incident_resolved, and action_replayed
    hist = client.get(f"/api/v1/history/{inc_id}").json()["events"]
    etypes = [e["event_type"] for e in hist]
    assert "action_refused" in etypes
    assert "action_executed" in etypes
    assert "recovery_verified" in etypes
    assert "incident_resolved" in etypes
    assert "action_replayed" in etypes

    # Reopen resolved incident preserves closure record
    reopened = client.patch(
        f"/api/v1/incidents/{inc_id}",
        headers=sre_hdr,
        json={"status": "ATTRIBUTING", "reason": "Late regression detected"},
    )
    assert reopened.status_code == 200
    assert reopened.json()["reopened_count"] == 1
    assert len(reopened.json()["closures"]) == 1

    # Kill Switch check: toggling Kill Switch blocks execution with 409 KILL_SWITCH_ACTIVE
    assert client.post("/api/v1/controls/kill-switch", headers=owner_hdr, json={"enabled": True}).status_code == 403
    assert client.post("/api/v1/controls/kill-switch", headers=admin_hdr, json={"enabled": True}).status_code == 200
    ds_a = client.post("/api/v1/datasets/load", json={"scenario": "A", "reading_mode": "corrected"}).json()["dataset_id"]
    inc_a = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_a, "service_id": "payments-api"}).json()["incident"]["id"]
    plan_a = client.post(f"/api/v1/incidents/{inc_a}/plans", headers=sre_hdr, json={"execution_mode": "simulated"}).json()["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_a}/approvals", headers=sre_hdr, json={"plan_id": plan_a, "decision": "approve", "rationale": "Override"})
    ks_block = client.post(
        f"/api/v1/incidents/{inc_a}/actions",
        headers=sre_hdr,
        json={"plan_id": plan_a, "action_id": "ACT-KS", "action": "roll_back", "target": "DestinationRule/ledger-service", "idempotency_key": "idem-ks-1", "dry_run": False},
    )
    assert ks_block.status_code == 409
    assert ks_block.json()["error"] == "KILL_SWITCH_ACTIVE"


def test_scenario_g_contention_p_abstention_h_escalation_and_git_pr_adapter(tmp_path: Path) -> None:
    client = _client(tmp_path)
    sre_hdr = _token(client, "sre-oncall")
    plat_hdr = _token(client, "platform-mesh")

    # Scenario P (blind spot): evaluate enters NEEDS_REVIEW + UNATTRIBUTED
    ds_p = client.post("/api/v1/datasets/load", json={"scenario": "P"}).json()["dataset_id"]
    ev_p = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_p, "service_id": "payments-api"}).json()
    assert ev_p["incident"]["status"] == "NEEDS_REVIEW"
    assert ev_p["incident"]["severity"] == "UNATTRIBUTED"
    assert ev_p["incident"]["attributed_cause"] is None
    assert (
        ev_p["incident"]["root_cause_ml_advisory"]["status"]
        == "no_evidence_backed_candidates"
    )

    # Scenario G (two controllers fight): out-of-band execution refused with 409 CONTROLLER_CONTENTION
    ds_g = client.post("/api/v1/datasets/load", json={"scenario": "G", "reading_mode": "corrected"}).json()["dataset_id"]
    ev_g = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_g, "service_id": "payments-api"}).json()
    inc_g = ev_g["incident"]["id"]
    plan_g = client.post(f"/api/v1/incidents/{inc_g}/plans", headers=sre_hdr, json={"execution_mode": "out_of_band"}).json()
    pid_g = plan_g["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_g}/approvals", headers=sre_hdr, json={"plan_id": pid_g, "decision": "approve", "rationale": "Test contention"})
    act_g = client.post(
        f"/api/v1/incidents/{inc_g}/actions",
        headers=sre_hdr,
        json={"plan_id": pid_g, "action_id": "ACT-G", "action": "roll_back", "target": "DestinationRule/ledger-service", "idempotency_key": "idem-g-1", "dry_run": False},
    )
    assert act_g.status_code == 409
    assert act_g.json()["error"] == "CONTROLLER_CONTENTION"

    # Switching to Git PR Saga adapter succeeds and opens real local Git PR commit
    assert client.patch("/api/v1/controls/adapters", headers=plat_hdr, json={"remediation": "git_pr"}).status_code == 200
    plan_pr = client.post(f"/api/v1/incidents/{inc_g}/plans", headers=sre_hdr, json={"execution_mode": "git_pr"}).json()
    pid_pr = plan_pr["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_g}/approvals", headers=plat_hdr, json={"plan_id": pid_pr, "decision": "approve", "rationale": "Use GitOps PR Saga"})
    act_pr = client.post(
        f"/api/v1/incidents/{inc_g}/actions",
        headers=plat_hdr,
        json={"plan_id": pid_pr, "action_id": "ACT-PR", "action": "open_revert_pr", "target": "DestinationRule/ledger-service", "idempotency_key": "idem-g-pr-1", "dry_run": False},
    )
    assert act_pr.status_code == 200
    assert act_pr.json()["saga"]["succeeded"] is True

    # Scenario H (remediation fails because prior revision maxConnections=0 is broken) -> ESCALATED, no loop
    client.patch("/api/v1/controls/adapters", headers=plat_hdr, json={"remediation": "simulated"})
    ds_h = client.post("/api/v1/datasets/load", json={"scenario": "H", "reading_mode": "corrected"}).json()["dataset_id"]
    ev_h = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_h, "service_id": "payments-api"}).json()
    inc_h = ev_h["incident"]["id"]
    plan_h = client.post(f"/api/v1/incidents/{inc_h}/plans", headers=sre_hdr, json={"execution_mode": "simulated"}).json()
    pid_h = plan_h["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_h}/approvals", headers=sre_hdr, json={"plan_id": pid_h, "decision": "approve", "rationale": "Attempt prior revision"})
    act_h = client.post(
        f"/api/v1/incidents/{inc_h}/actions",
        headers=sre_hdr,
        json={"plan_id": pid_h, "action_id": "ACT-H", "action": "roll_back", "target": "DestinationRule/ledger-service", "idempotency_key": "idem-h-1", "dry_run": False},
    )
    assert act_h.status_code == 200
    assert act_h.json()["incident"]["status"] == "ESCALATED"
    assert act_h.json()["saga"]["escalated"] is True
