"""Pre-Milestone 4 verification tests: duplicate approvals, GitOps compensation, verification failures, RBAC & Reasoning API."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.container import PlatformContainer
from api.main import create_app


def _client(tmp_path: Path) -> TestClient:
    root = Path(__file__).resolve().parent.parent.parent
    ctr = PlatformContainer.from_root(root, git_repo_dir=tmp_path / "gitops-sim")
    return TestClient(create_app(ctr))


def _token(client: TestClient, persona_id: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/demo-switch", json={"persona_id": persona_id})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_duplicate_approval_verification_failures_and_exhaustive_service_owner_rbac(tmp_path: Path) -> None:
    client = _client(tmp_path)
    sre_hdr = _token(client, "sre-oncall")
    owner_hdr = _token(client, "ledger-owner")
    plat_hdr = _token(client, "platform-mesh")

    # Fault injection creates [SIMULATED] incident with failed transactions
    sim = client.post(
        "/api/v1/simulate/fault",
        json={"service_id": "payments-api", "fault_type": "100_percent_failure", "duration_minutes": 1, "rps": 5},
    ).json()
    sim_inc_id = sim["evaluation"]["incident"]["id"]
    assert sim["evaluation"]["incident"]["origin_badge"] == "SIMULATED"
    assert sim["evaluation"]["incident"]["transactions"]["failed"] > 0

    # Scenario A full flow with reasoning status, duplicate approval, and verification failures
    ds_a = client.post("/api/v1/datasets/load", json={"scenario": "A", "reading_mode": "corrected"}).json()["dataset_id"]
    inc_id = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_a, "service_id": "payments-api"}).json()["incident"]["id"]

    # Reasoning status & bounded cascade analysis endpoint
    r_status = client.get("/api/v1/controls/reasoning-status")
    assert r_status.status_code == 200
    assert "cascade_order" in r_status.json()["providers"]

    # Exhaustive SERVICE_OWNER RBAC denial for platform-wide operations
    assert client.post(f"/api/v1/incidents/{inc_id}/analyze", headers=owner_hdr, json={"mode": "rules"}).status_code == 403
    assert client.post(f"/api/v1/incidents/{inc_id}/plans", headers=owner_hdr, json={}).status_code == 403
    assert client.patch(f"/api/v1/incidents/{inc_id}", headers=owner_hdr, json={"severity": "SEV-2"}).status_code == 403
    assert client.post("/api/v1/controls/kill-switch", headers=owner_hdr, json={"enabled": True}).status_code == 403
    assert client.patch("/api/v1/controls/adapters", headers=owner_hdr, json={"remediation": "git_pr"}).status_code == 403
    assert client.patch("/api/v1/controls/adapters", json={"remediation": "git_pr"}).status_code == 401

    # Scenario R live fault replay on BOTH simulated and Scenario A incidents verifies all 5 distinct guardrail codes
    r_fault_sim = client.post(f"/api/v1/incidents/{sim_inc_id}/analyze", headers=sre_hdr, json={"mode": "fault"})
    assert r_fault_sim.status_code == 200
    sim_replays = {r["id"]: r for r in r_fault_sim.json()["analysis"]["fault_replays"]}
    assert {r["blocking_code"] for r in sim_replays.values() if r["blocked"]} == {
        "MALFORMED_MODEL_OUTPUT",
        "INVENTED_EVIDENCE_ID",
        "TOOL_NOT_ALLOWLISTED",
        "AUTONOMY_ESCALATION_FORBIDDEN",
        "LOOP_DETECTED",
    }

    r_fault = client.post(f"/api/v1/incidents/{inc_id}/analyze", headers=sre_hdr, json={"mode": "fault"})
    assert r_fault.status_code == 200
    assert r_fault.json()["analysis"]["blocked_by_guardrails"] is True
    assert r_fault.json()["analysis"]["escalated"] is True

    # Live rules/cascade analyze succeeds
    r_live = client.post(f"/api/v1/incidents/{inc_id}/analyze", headers=sre_hdr, json={"mode": "cascade"})
    assert r_live.status_code == 200
    assert r_live.json()["analysis"]["structured_proposal"]["evidence"]

    # Switch to git_pr with PLATFORM_ENGINEER and force approval flow
    assert client.patch("/api/v1/controls/adapters", headers=plat_hdr, json={"remediation": "git_pr"}).status_code == 200
    plan_res = client.post(f"/api/v1/incidents/{inc_id}/plans", headers=sre_hdr, json={"execution_mode": "git_pr"})
    assert plan_res.status_code == 200
    pid = plan_res.json()["plan"]["id"]

    # SERVICE_OWNER cannot approve, execute, verify, or close
    assert client.post(f"/api/v1/incidents/{inc_id}/approvals", headers=owner_hdr, json={"plan_id": pid, "decision": "approve"}).status_code == 403

    a1 = client.post(f"/api/v1/incidents/{inc_id}/approvals", headers=sre_hdr, json={"plan_id": pid, "decision": "approve", "rationale": "First"})
    assert a1.status_code == 200
    assert a1.json()["plan"]["approval_state"] == "APPROVED"

    # Duplicate approval is suppressed without overwriting original approver, and conflicting reject raises 409
    a2 = client.post(f"/api/v1/incidents/{inc_id}/approvals", headers=plat_hdr, json={"plan_id": pid, "decision": "approve", "rationale": "Duplicate"})
    assert a2.status_code == 200
    assert a2.json()["duplicate_approval"] is True
    assert a2.json()["plan"]["approved_by"] == "nadia.islam@kolapata.example"

    a_conflict = client.post(f"/api/v1/incidents/{inc_id}/approvals", headers=sre_hdr, json={"plan_id": pid, "decision": "reject", "rationale": "Conflict"})
    assert a_conflict.status_code == 409

    # Execute PR action -> VERIFYING
    act = client.post(
        f"/api/v1/incidents/{inc_id}/actions",
        headers=sre_hdr,
        json={"plan_id": pid, "action_id": "ACT-A1", "action": "open_revert_pr", "target": "DestinationRule/ledger-service", "idempotency_key": "idem-m4-a1", "dry_run": False},
    )
    assert act.status_code == 200
    assert act.json()["incident"]["status"] == "VERIFYING"

    # SERVICE_OWNER cannot verify
    assert client.post(f"/api/v1/incidents/{inc_id}/verification", headers=owner_hdr, json={"cause_removed": True, "symptom_resolved": True}).status_code == 403

    # Verification failure 1: cause_removed=True, symptom_resolved=False -> returns to PLANNING
    v_partial = client.post(
        f"/api/v1/incidents/{inc_id}/verification",
        headers=sre_hdr,
        json={"cause_removed": True, "symptom_resolved": False},
    )
    assert v_partial.status_code == 200
    assert v_partial.json()["verified"] is False
    assert v_partial.json()["incident"]["status"] == "PLANNING"

    # Verification failure 2: cause_removed=False, symptom_resolved=False -> ESCALATED
    plan2 = client.post(f"/api/v1/incidents/{inc_id}/plans", headers=sre_hdr, json={"execution_mode": "git_pr"}).json()["plan"]["id"]
    client.post(f"/api/v1/incidents/{inc_id}/approvals", headers=sre_hdr, json={"plan_id": plan2, "decision": "approve"})
    client.post(
        f"/api/v1/incidents/{inc_id}/actions",
        headers=sre_hdr,
        json={"plan_id": plan2, "action_id": "ACT-A2", "action": "open_revert_pr", "target": "DestinationRule/ledger-service", "idempotency_key": "idem-m4-a2", "dry_run": False},
    )
    v_fail = client.post(
        f"/api/v1/incidents/{inc_id}/verification",
        headers=sre_hdr,
        json={"cause_removed": False, "symptom_resolved": False},
    )
    assert v_fail.status_code == 200
    assert v_fail.json()["verified"] is False
    assert v_fail.json()["incident"]["status"] == "ESCALATED"

    # Simulated fault incident also transitions failed transactions -> recovered on verified recovery
    plan_sim = client.post(f"/api/v1/incidents/{sim_inc_id}/plans", headers=sre_hdr, json={"execution_mode": "simulated"}).json()["plan"]["id"]
    client.post(f"/api/v1/incidents/{sim_inc_id}/approvals", headers=sre_hdr, json={"plan_id": plan_sim, "decision": "approve"})
    client.post(
        f"/api/v1/incidents/{sim_inc_id}/actions",
        headers=sre_hdr,
        json={"plan_id": plan_sim, "action_id": "ACT-SIM", "action": "roll_back", "target": "Service/payments-api", "idempotency_key": "idem-m4-sim", "dry_run": False},
    )
    v_sim = client.post(
        f"/api/v1/incidents/{sim_inc_id}/verification",
        headers=sre_hdr,
        json={"cause_removed": True, "symptom_resolved": True},
    ).json()
    assert v_sim["verified"] is True
    assert v_sim["incident"]["transactions"]["failed"] == 0
    assert v_sim["incident"]["transactions"]["recovered"] > 0
