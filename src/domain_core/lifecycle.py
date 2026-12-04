"""Section 9 Incident Lifecycle State Machine and Event-Sourcing Projector."""

from __future__ import annotations

from typing import Any

from domain_core.errors import InvalidStateTransitionError, VerificationRequiredError
from domain_core.models import IncidentStatus

ALLOWED_TRANSITIONS: dict[IncidentStatus, set[IncidentStatus]] = {
    IncidentStatus.DETECTED: {
        IncidentStatus.ATTRIBUTING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.ATTRIBUTING: {
        IncidentStatus.ATTRIBUTED,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.NEEDS_REVIEW: {
        IncidentStatus.ATTRIBUTING,
        IncidentStatus.PLANNING,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.ATTRIBUTED: {
        IncidentStatus.PLANNING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.PLANNING: {
        IncidentStatus.AWAITING_APPROVAL,
        IncidentStatus.EXECUTING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.AWAITING_APPROVAL: {
        IncidentStatus.EXECUTING,
        IncidentStatus.PLANNING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.EXECUTING: {
        IncidentStatus.VERIFYING,
        IncidentStatus.PLANNING,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.VERIFYING: {
        IncidentStatus.RESOLVED,
        IncidentStatus.PLANNING,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.ESCALATED: {
        IncidentStatus.PLANNING,
        IncidentStatus.NEEDS_REVIEW,
    },
    IncidentStatus.RESOLVED: {
        IncidentStatus.ATTRIBUTING,  # explicit reopen only; preserves closure history
    },
}


def assert_valid_transition(current: IncidentStatus, target: IncidentStatus) -> None:
    if target not in ALLOWED_TRANSITIONS.get(current, set()):
        raise InvalidStateTransitionError(current.value, target.value)


def assert_can_close(current: IncidentStatus, recovery_verified: bool, incident_id: str = "INC") -> None:
    if not recovery_verified:
        raise VerificationRequiredError(incident_id, current.value)
    if current != IncidentStatus.VERIFYING:
        raise InvalidStateTransitionError(current.value, IncidentStatus.RESOLVED.value)


def replay_incident_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministically reconstruct CQRS incident projection from immutable event history."""
    state: dict[str, Any] = {
        "status": IncidentStatus.DETECTED.value,
        "processing_state": "INITIALIZED",
        "decision_state": "PENDING_HUMAN",
        "severity": "UNATTRIBUTED",
        "cause_removed": False,
        "symptom_resolved": False,
        "recovery_verified": False,
        "reopened_count": 0,
        "prior_closures_preserved": 0,
        "closures": [],
        "budget_consumed": 0.0,
        "history_count": 0,
    }
    for ev in events:
        etype = ev["event_type"]
        payload = ev.get("payload", {})
        state["history_count"] += 1

        if etype == "incident_detected":
            state["status"] = payload.get("status", IncidentStatus.DETECTED.value)
            state["severity"] = payload.get("severity", state["severity"])
            state["processing_state"] = "DETECTED"
        elif etype == "cause_attributed":
            state["status"] = payload.get("status", IncidentStatus.ATTRIBUTED.value)
            state["processing_state"] = "ATTRIBUTED"
        elif etype == "cause_declined":
            state["status"] = IncidentStatus.NEEDS_REVIEW.value
            state["processing_state"] = "NEEDS_REVIEW"
        elif etype == "severity_changed":
            state["severity"] = payload.get("severity", state["severity"])
        elif etype == "plan_proposed":
            state["status"] = payload.get("status", IncidentStatus.PLANNING.value)
            state["processing_state"] = "PLAN_PROPOSED"
        elif etype == "approval_requested":
            state["status"] = IncidentStatus.AWAITING_APPROVAL.value
            state["decision_state"] = "AWAITING_APPROVAL"
        elif etype == "action_executed":
            state["status"] = payload.get("status", IncidentStatus.VERIFYING.value)
            state["processing_state"] = "EXECUTED"
        elif etype == "recovery_verified":
            state["cause_removed"] = bool(payload.get("cause_removed", True))
            state["symptom_resolved"] = bool(payload.get("symptom_resolved", True))
            state["recovery_verified"] = state["cause_removed"] and state["symptom_resolved"]
            state["processing_state"] = "VERIFIED" if state["recovery_verified"] else "PARTIAL_RECOVERY"
        elif etype == "incident_resolved":
            state["status"] = IncidentStatus.RESOLVED.value
            state["decision_state"] = "CLOSED"
            consumed = float(payload.get("budget_consumed", 0.0))
            state["budget_consumed"] = consumed
            state["prior_closures_preserved"] += 1
            state["closures"].append({"actor": ev.get("actor"), "timestamp": ev.get("timestamp"), "budget_consumed": consumed})
        elif etype == "incident_escalated":
            state["status"] = IncidentStatus.ESCALATED.value
            state["decision_state"] = "ESCALATED"
        elif etype == "incident_reopened":
            state["status"] = IncidentStatus.ATTRIBUTING.value
            state["decision_state"] = "REOPENED"
            state["reopened_count"] += 1
            state["recovery_verified"] = False
            state["cause_removed"] = False
            state["symptom_resolved"] = False

    return state
