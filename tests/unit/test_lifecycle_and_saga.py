"""TDD tests for Section 9 Lifecycle State Machine, Event Replay, GitOps Saga, and Impact Simulator."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from domain_core.errors import InvalidStateTransitionError, VerificationRequiredError
from domain_core.lifecycle import (
    assert_can_close,
    assert_valid_transition,
    replay_incident_events,
)
from domain_core.models import ChangeEvent, IncidentStatus, LadderLevel, TelemetryOrigin
from domain_core.saga import (
    build_field_level_patch_plan,
    execute_remediation_saga,
    simulate_remediation_impact,
    verify_recovery_split,
)


def test_lifecycle_transitions_closure_guard_and_event_replay() -> None:
    assert_valid_transition(IncidentStatus.DETECTED, IncidentStatus.ATTRIBUTING)
    assert_valid_transition(IncidentStatus.VERIFYING, IncidentStatus.RESOLVED)

    # Cannot jump directly from ATTRIBUTED -> RESOLVED
    with pytest.raises(InvalidStateTransitionError):
        assert_valid_transition(IncidentStatus.ATTRIBUTED, IncidentStatus.RESOLVED)

    # Cannot close in VERIFYING without recorded verification
    with pytest.raises(VerificationRequiredError):
        assert_can_close(IncidentStatus.VERIFYING, recovery_verified=False)

    # Event Sourcing replay reconstructs exact state & preserves history across reopen
    events = [
        {"event_type": "incident_detected", "actor": "observer", "timestamp": "2026-12-03T02:05:00+00:00", "payload": {"status": "DETECTED", "severity": "SEV-1"}},
        {"event_type": "cause_attributed", "actor": "nadia.islam", "timestamp": "2026-12-03T02:06:00+00:00", "payload": {"status": "ATTRIBUTED"}},
        {"event_type": "plan_proposed", "actor": "agent", "timestamp": "2026-12-03T02:06:30+00:00", "payload": {"status": "AWAITING_APPROVAL"}},
        {"event_type": "action_executed", "actor": "nadia.islam", "timestamp": "2026-12-03T02:07:00+00:00", "payload": {"status": "VERIFYING"}},
        {"event_type": "recovery_verified", "actor": "observer", "timestamp": "2026-12-03T02:09:00+00:00", "payload": {"cause_removed": True, "symptom_resolved": True}},
        {"event_type": "incident_resolved", "actor": "nadia.islam", "timestamp": "2026-12-03T02:10:00+00:00", "payload": {"status": "RESOLVED", "budget_consumed": 0.016}},
        {"event_type": "incident_reopened", "actor": "nadia.islam", "timestamp": "2026-12-03T02:20:00+00:00", "payload": {"status": "ATTRIBUTING", "reason": "recurrence"}},
    ]
    proj = replay_incident_events(events)
    assert proj["status"] == IncidentStatus.ATTRIBUTING.value
    assert proj["reopened_count"] == 1
    assert proj["prior_closures_preserved"] == 1


def test_gitops_revert_conflict_field_level_patch_saga_compensation_and_verify_split() -> None:
    now = datetime(2026, 12, 3, 2, 5, tzinfo=UTC)
    c_bad = ChangeEvent(
        id="CHG-001",
        source="git",
        occurred_at=now - timedelta(minutes=40),
        object_kind="DestinationRule",
        object_name="ledger-service",
        field_path="trafficPolicy.connectionPool.tcp.maxConnections",
        previous_value="200",
        current_value="20",
        commit_sha="a41f9c2",
        author="farhana.akter@kolapata.example",
        message="hotfix: cap ledger upstream connections",
    )
    c_emg = ChangeEvent(
        id="CHG-002",
        source="git",
        occurred_at=now - timedelta(minutes=32),
        object_kind="DestinationRule",
        object_name="ledger-service",
        field_path="trafficPolicy.connectionPool.http.http1MaxPendingRequests",
        previous_value="1024",
        current_value="10",
        commit_sha="f3e8d21",
        author="tanvir.ahmed@kolapata.example",
        message="EMERGENCY-1142: cap ledger queue",
        is_emergency=True,
        change_record_id="CHG-2207",
    )

    patch_plan = build_field_level_patch_plan(
        target_change=c_bad,
        all_changes_on_object=[c_bad, c_emg],
    )
    assert patch_plan["strategy"] == "field_level_patch"
    assert patch_plan["preserved_emergency_records"] == ["CHG-2207"]
    assert patch_plan["field"] == "trafficPolicy.connectionPool.tcp.maxConnections"
    assert patch_plan["to_value"] == "200"

    # Impact simulator strictly tags SIMULATED
    sim = simulate_remediation_impact(
        ladder_level=LadderLevel.ROLL_BACK,
        observed_error_rate=0.142,
        observed_rps=100.0,
        p99_latency_ms=380.0,
        affected_services=("payments-api", "ledger-service"),
        risks=("May interact with CHG-2207 if plain revert used",),
    )
    assert sim.origin == TelemetryOrigin.SIMULATED
    assert sim.origin.ui_badge == "SIMULATED"
    assert sim.estimated_recoverable_transactions > 0

    # Saga reverse compensations on failure (Scenario H)
    class FailingRemediationAdapter:
        def __init__(self) -> None:
            self.log: list[str] = []

        def dry_run(self, action: str, target: str, params: dict[str, Any]) -> dict[str, Any]:
            self.log.append(f"dry_run:{action}")
            return {"ok": True}

        def execute(self, action: str, target: str, params: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
            self.log.append(f"execute:{action}")
            if action == "controller_sync":
                raise RuntimeError("prior revision maxConnections=0 caused crash")
            return {"applied": True, "step": action}

        def compensate(self, step_record: dict[str, Any]) -> dict[str, Any]:
            self.log.append(f"compensate:{step_record['step']}")
            return {"compensated": True}

    adapter = FailingRemediationAdapter()
    saga_res = execute_remediation_saga(
        steps=[("open_revert_pr", {"field": "maxConnections"}), ("controller_sync", {"app": "infra-mesh"})],
        target="DestinationRule/ledger-service",
        remediation_port=adapter,
        idempotency_key="idem-h-001",
    )
    assert saga_res["succeeded"] is False
    assert saga_res["escalated"] is True
    assert "compensate:open_revert_pr" in adapter.log

    # Scenario M verification split: cause removed, symptom persists -> load shedding held, not RESOLVED
    v_m = verify_recovery_split(cause_removed=True, symptom_resolved=False, retry_amp=1.08)
    assert v_m["verified"] is False
    assert v_m["next_status"] == IncidentStatus.PLANNING.value
    assert "Cause removed, symptom persists" in v_m["note"]
    assert v_m["recommended_followup"] == "held_load_shedding_step"
