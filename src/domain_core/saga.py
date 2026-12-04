"""Ordered Recovery Ladder, GitOps PR Saga with compensations, Verification Split, and Impact Simulator (R4-R6, R11, R12)."""

from __future__ import annotations

from typing import Any

from domain_core.models import (
    ChangeEvent,
    IdempotencyClass,
    ImpactSimulationEstimate,
    IncidentStatus,
    LadderLevel,
    TelemetryOrigin,
)
from ports.driven import RemediationPort


def build_field_level_patch_plan(
    target_change: ChangeEvent | None,
    all_changes_on_object: list[ChangeEvent],
) -> dict[str, Any]:
    """Generate field-level YAML patch preserving subsequent emergency changes on the same object (gitops-revert-conflict)."""
    if target_change is None:
        return {
            "strategy": "escalate_manual",
            "ladder_level": LadderLevel.ESCALATE.value,
            "action": "escalate",
            "preserved_emergency_records": [],
            "field": None,
            "to_value": None,
        }

    later_emergencies = [
        c
        for c in all_changes_on_object
        if c.occurred_at > target_change.occurred_at
        and c.object_name == target_change.object_name
        and (c.is_emergency or c.change_record_id)
    ]
    preserved_ids = [c.change_record_id or c.commit_sha or c.id for c in later_emergencies]
    return {
        "strategy": "field_level_patch" if preserved_ids else "targeted_rollback",
        "ladder_level": LadderLevel.ROLL_BACK.value,
        "action": "open_revert_pr",
        "target": f"{target_change.object_kind or 'DestinationRule'}/{target_change.object_name or 'ledger-service'}",
        "path": target_change.path or "destinationrules/ledger-service.yaml",
        "field": target_change.field_path,
        "from_value": target_change.current_value,
        "to_value": target_change.previous_value,
        "preserved_emergency_records": preserved_ids,
    }


def simulate_remediation_impact(
    ladder_level: LadderLevel,
    observed_error_rate: float,
    observed_rps: float,
    p99_latency_ms: float,
    affected_services: tuple[str, ...],
    risks: tuple[str, ...] = (),
) -> ImpactSimulationEstimate:
    """Deterministic [SIMULATED] pre-approval estimate; strictly distinguished from [MEASURED] data."""
    factor = {
        LadderLevel.RETRY_WITH_BACKOFF: 0.25,
        LadderLevel.REFRESH: 0.35,
        LadderLevel.CIRCUIT_BREAK: 0.55,
        LadderLevel.FALL_BACK: 0.75,
        LadderLevel.ROLL_BACK: 0.95,
        LadderLevel.QUARANTINE: 0.85,
        LadderLevel.ESCALATE: 0.0,
    }.get(ladder_level, 0.5)

    recoverable_per_5m = round(observed_rps * 300.0 * observed_error_rate * factor)
    latency_delta = -round(max(0.0, p99_latency_ms - 55.0) * factor, 1)
    budget_recovery_pct = round(min(100.0, observed_error_rate * factor * 100.0), 2)

    default_risks = list(risks)
    if ladder_level == LadderLevel.ROLL_BACK:
        default_risks.append("Requires human/CI confirmation if GitOps self-heal or emergency hold applies")
    elif ladder_level == LadderLevel.CIRCUIT_BREAK:
        default_risks.append("Sheds overflow traffic intentionally; monitor downstream retry amplification")

    return ImpactSimulationEstimate(
        expected_latency_delta_ms=latency_delta,
        expected_error_budget_recovery_pct=budget_recovery_pct,
        potentially_affected_services=affected_services,
        estimated_recoverable_transactions=recoverable_per_5m,
        side_effects_and_risks=tuple(default_risks),
        origin=TelemetryOrigin.SIMULATED,
    )


def build_ordered_ladder_candidates(
    failure_modes: tuple[str, ...],
    target: str,
    patch_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    """Produce ordered recovery ladder actions (least to most invasive; never starts with 'restart caller')."""
    ladder: list[dict[str, Any]] = [
        {
            "ladder_level": LadderLevel.RETRY_WITH_BACKOFF.value,
            "action": "retry_with_backoff",
            "target": target,
            "idempotency_class": IdempotencyClass.IDEMPOTENT.value,
            "reversible": True,
            "execution_mode": "simulated",
        },
        {
            "ladder_level": LadderLevel.CIRCUIT_BREAK.value,
            "action": "circuit_break",
            "target": target,
            "idempotency_class": IdempotencyClass.IDEMPOTENT.value,
            "reversible": True,
            "execution_mode": "simulated",
        },
    ]
    if patch_plan.get("to_value") is not None:
        ladder.append(
            {
                "ladder_level": LadderLevel.ROLL_BACK.value,
                "action": "open_revert_pr",
                "target": target,
                "field": patch_plan.get("field"),
                "to_value": patch_plan.get("to_value"),
                "strategy": patch_plan.get("strategy"),
                "preserved_emergency_records": patch_plan.get("preserved_emergency_records", []),
                "idempotency_class": IdempotencyClass.IDEMPOTENT.value,
                "reversible": True,
                "execution_mode": "git_pr",
            }
        )
    if "pod_crashloop_replica" in failure_modes:
        ladder.append(
            {
                "ladder_level": LadderLevel.QUARANTINE.value,
                "action": "quarantine",
                "target": target,
                "idempotency_class": IdempotencyClass.NON_IDEMPOTENT.value,
                "reversible": True,
                "execution_mode": "out_of_band",
            }
        )
    ladder.append(
        {
            "ladder_level": LadderLevel.ESCALATE.value,
            "action": "escalate",
            "target": target,
            "idempotency_class": IdempotencyClass.IDEMPOTENT.value,
            "reversible": True,
            "execution_mode": "manual",
        }
    )
    return ladder


def execute_remediation_saga(
    steps: list[tuple[str, dict[str, Any]]],
    target: str,
    remediation_port: RemediationPort,
    idempotency_key: str,
) -> dict[str, Any]:
    """Execute multi-step Saga with dry-run precondition and reverse compensations on failure (R6, R11)."""
    completed: list[dict[str, Any]] = []
    for step_name, params in steps:
        try:
            dry = remediation_port.dry_run(step_name, target, params)
            if not dry.get("ok", True):
                raise RuntimeError(dry.get("reason", f"dry_run failed at {step_name}"))
            out = remediation_port.execute(step_name, target, params, f"{idempotency_key}:{step_name}")
            completed.append({"step": step_name, "target": target, "params": params, "result": out})
        except Exception as exc:  # noqa: BLE001
            compensations: list[dict[str, Any]] = []
            for done in reversed(completed):
                comp_res = remediation_port.compensate(done)
                compensations.append({"step": done["step"], "compensation": comp_res})
            return {
                "succeeded": False,
                "escalated": True,
                "failed_step": step_name,
                "failure_reason": str(exc),
                "completed_before_failure": completed,
                "compensations_executed": compensations,
            }

    return {
        "succeeded": True,
        "escalated": False,
        "steps": completed,
        "compensations_executed": [],
    }


def verify_recovery_split(
    cause_removed: bool,
    symptom_resolved: bool,
    retry_amp: float = 1.0,
) -> dict[str, Any]:
    """Separate cause_removed from symptom_resolved (R12; catches Scenario M metastable retry storm)."""
    if cause_removed and symptom_resolved:
        return {
            "verified": True,
            "cause_removed": True,
            "symptom_resolved": True,
            "next_status": IncidentStatus.VERIFYING.value,
            "note": "Cause removed and user-visible SLI recovered; ready for human closure",
            "recommended_followup": None,
        }
    if cause_removed and not symptom_resolved:
        return {
            "verified": False,
            "cause_removed": True,
            "symptom_resolved": False,
            "next_status": IncidentStatus.PLANNING.value,
            "note": f"Cause removed, symptom persists (retry amplification {retry_amp:.2f}x sustaining load); proposing held load-shedding step",
            "recommended_followup": "held_load_shedding_step",
        }
    return {
        "verified": False,
        "cause_removed": cause_removed,
        "symptom_resolved": symptom_resolved,
        "next_status": IncidentStatus.ESCALATED.value,
        "note": "Recovery verification failed; escalating to human operator without infinite retry",
        "recommended_followup": "escalate",
    }
