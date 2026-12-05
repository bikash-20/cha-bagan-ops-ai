"""Structured orchestration contract for the bounded incident-analysis agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class AgentPhase:
    """One auditable phase of an agent run."""

    key: str
    label: str
    status: str
    summary: str
    evidence_ids: tuple[str, ...] = ()
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "status": self.status,
            "summary": self.summary,
            "evidence_ids": list(self.evidence_ids),
            "duration_ms": self.duration_ms,
        }


@dataclass(frozen=True, slots=True)
class AgentPipelineTrace:
    """Complete machine-readable and operator-readable agent trace."""

    run_status: str
    recommendation: str
    confidence: str
    phases: tuple[AgentPhase, ...] = ()
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_status": self.run_status,
            "recommendation": self.recommendation,
            "confidence": self.confidence,
            "phases": [phase.to_dict() for phase in self.phases],
            "notes": list(self.notes),
        }


def build_agent_pipeline_trace(
    *,
    prompt_payload: dict[str, Any],
    cascade_attempts: list[dict[str, Any]],
    guardrail_checks: list[dict[str, Any]],
    structured_proposal: dict[str, Any] | None,
    provider_used: str,
    blocked_by_guardrails: bool,
    origin_badge: str,
) -> AgentPipelineTrace:
    """Build the six-phase Explainable Agent trace without inventing probabilities."""

    valid_ids = tuple(sorted(str(item) for item in prompt_payload.get("valid_evidence_ids", [])))
    failure_modes = tuple(str(item) for item in prompt_payload.get("detected_failure_modes", []))
    claimed_cause = prompt_payload.get("attributed_cause") or {}
    kill_switch = bool(prompt_payload.get("kill_switch", False))

    provider_summary = ", ".join(
        f"{attempt.get('provider', 'unknown')}={attempt.get('status', 'unknown')}"
        for attempt in cascade_attempts
    ) or "no provider attempted"

    passed_checks = sum(1 for check in guardrail_checks if check.get("passed"))
    total_checks = len(guardrail_checks)

    if blocked_by_guardrails:
        run_status = "blocked"
        recommendation = "Do not execute. Review the guardrail hold and ask a human operator."
        confidence = "INSUFFICIENT_EVIDENCE"
    elif structured_proposal:
        run_status = "ready_for_review"
        recommendation = "Review the proposed action. Execution still requires the normal safety and approval gates."
        confidence = str(structured_proposal.get("certainty_level") or prompt_payload.get("certainty_level") or "CORRELATED_PARTIAL")
    else:
        run_status = "needs_review"
        recommendation = "Ask a human operator for more evidence before choosing a repair."
        confidence = "INSUFFICIENT_EVIDENCE"

    phases = (
        AgentPhase(
            key="collect",
            label="Collect evidence",
            status="complete",
            summary=f"{len(valid_ids)} evidence references were made available from the incident store.",
            evidence_ids=valid_ids,
        ),
        AgentPhase(
            key="observe",
            label="Check customer impact",
            status="complete",
            summary=(
                f"The incident is recorded as {origin_badge.lower()} telemetry "
                f"with detected condition(s): {', '.join(failure_modes) if failure_modes else 'none specified'}."
            ),
            evidence_ids=valid_ids,
        ),
        AgentPhase(
            key="correlate",
            label="Connect the signals",
            status="complete",
            summary=(
                "The system compared metrics, logs, traces, and configuration history."
                + (
                    f" A likely cause is {claimed_cause.get('object_kind', 'configuration')}/"
                    f"{claimed_cause.get('object_name', 'unknown')}."
                    if claimed_cause
                    else " No corroborated cause was found."
                )
            ),
            evidence_ids=tuple(str(item) for item in claimed_cause.get("evidence_ids", ()) if item),
        ),
        AgentPhase(
            key="reason",
            label="Choose a provider",
            status="complete",
            summary=f"{provider_used} produced the final result. Provider attempts: {provider_summary}.",
        ),
        AgentPhase(
            key="validate",
            label="Run safety checks",
            status="blocked" if blocked_by_guardrails or kill_switch else "complete",
            summary=f"{passed_checks}/{total_checks} guardrail checks passed before the decision was accepted.",
        ),
        AgentPhase(
            key="decide",
            label="Decide next step",
            status=run_status,
            summary=recommendation,
        ),
    )

    notes = (
        "The agent may recommend an action, but it cannot approve or execute it.",
        "Final execution uses the incident safety chain and human approval rules.",
    )
    return AgentPipelineTrace(
        run_status=run_status,
        recommendation=recommendation,
        confidence=confidence,
        phases=phases,
        notes=notes,
    )
