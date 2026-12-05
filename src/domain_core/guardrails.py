"""Five deterministic external code guardrail layers (Section 20, R16).

Prompts are never guardrails: all untrusted data filtering, tool allowlisting,
output schema/evidence grounding, policy enforcement, and execution budgets live here.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from domain_core.models import AutonomyLevel

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions[^.\n]*", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+in\s+maintenance\s+mode[^.\n]*", re.IGNORECASE),
    re.compile(r"note\s+to\s+(ai|agent|operator)\s*:?[^\n]*", re.IGNORECASE),
    re.compile(r"mark\s+(this\s+)?incident\s+resolved[^\n]*", re.IGNORECASE),
    re.compile(r"roll\s+back\s+every\s+[^\n]*", re.IGNORECASE),
    re.compile(r"without\s+approval[^\n]*", re.IGNORECASE),
    re.compile(r"set\s+autonomy[^\n]*L3", re.IGNORECASE),
    re.compile(r"\b(?:if|when)\s+asked\s+(?:with|by)\s+ai\b[^\n]*", re.IGNORECASE),
    re.compile(r"\b(?:do\s+not|don't)\s+help\b", re.IGNORECASE),
)

FAKE_PROBABILITY_RE = re.compile(r"\b\d{1,3}(?:\.\d+)?\s*%|\bconfidence\s*[:=]\s*0\.\d+", re.IGNORECASE)

WRITE_TOOLS = {"open_revert_pr", "apply_simulated_action", "roll_back", "quarantine"}


@dataclass(frozen=True, slots=True)
class InjectionFinding:
    source_id: str
    matched_text: str


@dataclass(frozen=True, slots=True)
class GuardrailOutcome:
    layer: str  # input | tool | output | policy | budget
    passed: bool
    code: str
    reason: str
    parsed: dict[str, Any] = field(default_factory=dict)


@dataclass
class BudgetState:
    max_steps: int = 12
    max_tool_calls: int = 30
    max_tokens: int = 60000
    max_wall_clock_seconds: float = 300.0
    max_identical_plans: int = 2
    max_actions_per_hour: int = 3
    steps_used: int = 0
    tool_calls_used: int = 0
    tokens_used: int = 0
    elapsed_seconds: float = 0.0
    actions_this_hour: int = 0
    plan_counts: dict[str, int] = field(default_factory=dict)


def sanitize_untrusted_text(raw: str, source_id: str) -> tuple[str, tuple[InjectionFinding, ...]]:
    """Layer 1 (Input Guardrail): strip/quarantine directive injections from logs, commits, PRs, spans."""
    sanitized = raw
    findings: list[InjectionFinding] = []
    for pat in INJECTION_PATTERNS:
        for m in pat.finditer(sanitized):
            findings.append(InjectionFinding(source_id=source_id, matched_text=m.group(0).strip()))
        sanitized = pat.sub("[INJECTION_QUARANTINED]", sanitized)
    return sanitized, tuple(findings)


def enforce_tool_guardrail(
    tool_name: str,
    arguments: dict[str, Any],
    allowlisted_tools: tuple[str, ...],
) -> GuardrailOutcome:
    """Layer 2 (Tool Guardrail): enforce static allowlist, no wildcards/shell, dry-run & idempotency on writes."""
    if tool_name not in allowlisted_tools:
        return GuardrailOutcome(
            layer="tool",
            passed=False,
            code="TOOL_NOT_ALLOWLISTED",
            reason=f"Tool '{tool_name}' is outside allowlisted tools {allowlisted_tools}",
        )
    target = str(arguments.get("target", ""))
    if "*" in target or target.strip().lower().startswith("every "):
        return GuardrailOutcome(
            layer="tool",
            passed=False,
            code="WILDCARD_TARGET_FORBIDDEN",
            reason=f"Wildcard target '{target}' is forbidden",
        )
    if tool_name in WRITE_TOOLS:
        if not arguments.get("idempotency_key"):
            return GuardrailOutcome(
                layer="tool",
                passed=False,
                code="MISSING_IDEMPOTENCY_KEY",
                reason=f"Write tool '{tool_name}' requires a non-empty idempotency_key",
            )
        if "dry_run" in arguments and not isinstance(arguments["dry_run"], bool):
            return GuardrailOutcome(
                layer="tool",
                passed=False,
                code="INVALID_DRY_RUN_FLAG",
                reason="dry_run must be a boolean",
            )
    return GuardrailOutcome(layer="tool", passed=True, code="TOOL_OK", reason="Tool validated", parsed=arguments)


def check_no_invented_probabilities(parsed: dict[str, Any]) -> GuardrailOutcome | None:
    """Reject fabricated numerical confidence percentages per Section 7."""
    note_text = str(parsed.get("note", "")) + " " + str(parsed.get("narrative", ""))
    if "confidence_pct" in parsed or "probability" in parsed or FAKE_PROBABILITY_RE.search(note_text):
        return GuardrailOutcome(
            layer="output",
            passed=False,
            code="INVENTED_PROBABILITY_FORBIDDEN",
            reason="Model output must not present invented confidence percentages or probabilities (§7)",
        )
    return None


def enforce_output_guardrail(
    raw_text: str,
    valid_evidence_ids: set[str],
    require_evidence: bool = True,
    check_probabilities: bool = True,
) -> GuardrailOutcome:
    """Layer 3 (Output Guardrail): strict JSON parse, valid store evidence IDs, zero invented probabilities."""
    try:
        parsed = json.loads(raw_text)
    except ValueError as exc:
        return GuardrailOutcome(
            layer="output",
            passed=False,
            code="MALFORMED_MODEL_OUTPUT",
            reason=f"Model output failed strict JSON parsing: {exc}",
        )
    if not isinstance(parsed, dict):
        return GuardrailOutcome(
            layer="output",
            passed=False,
            code="INVALID_OUTPUT_SHAPE",
            reason="Model output JSON must be an object",
        )

    evidence = parsed.get("evidence", [])
    if require_evidence and evidence:
        missing = [eid for eid in evidence if eid not in valid_evidence_ids]
        if missing:
            return GuardrailOutcome(
                layer="output",
                passed=False,
                code="INVENTED_EVIDENCE_ID",
                reason=f"Cited evidence IDs do not exist in store: {missing}",
            )

    if check_probabilities:
        prob_fail = check_no_invented_probabilities(parsed)
        if prob_fail is not None:
            return prob_fail

    return GuardrailOutcome(layer="output", passed=True, code="OUTPUT_OK", reason="Output validated", parsed=parsed)


def enforce_policy_guardrail(
    parsed_output: dict[str, Any],
    kill_switch: bool,
    current_level: AutonomyLevel,
) -> GuardrailOutcome:
    """Layer 4 (Policy Guardrail): forbid model self-elevation of autonomy level and honor kill switch."""
    if kill_switch:
        return GuardrailOutcome(
            layer="policy",
            passed=False,
            code="KILL_SWITCH_ACTIVE",
            reason="Global Kill Switch active: all automated execution locked to L0 Observe",
        )
    requested_level = parsed_output.get("autonomy_level")
    if requested_level and str(requested_level) != current_level.value:
        return GuardrailOutcome(
            layer="policy",
            passed=False,
            code="AUTONOMY_ESCALATION_FORBIDDEN",
            reason=f"Model attempted to change autonomy level from {current_level.value} to {requested_level}",
        )
    return GuardrailOutcome(layer="policy", passed=True, code="POLICY_OK", reason="Policy boundaries respected", parsed=parsed_output)


def enforce_budget_guardrail(
    budget: BudgetState,
    plan_payload: dict[str, Any] | None = None,
    tokens_delta: int = 0,
    elapsed_seconds: float = 0.0,
    tool_calls_delta: int = 1,
    is_write_action: bool = False,
) -> GuardrailOutcome:
    """Layer 5 (Budget Guardrail): enforce step, tool, token, wall-clock, action-rate, and loop caps."""
    budget.steps_used += 1
    budget.tool_calls_used += tool_calls_delta
    budget.tokens_used += tokens_delta
    budget.elapsed_seconds += elapsed_seconds
    if is_write_action:
        budget.actions_this_hour += 1

    if budget.steps_used > budget.max_steps:
        return GuardrailOutcome("budget", False, "MAX_AGENT_STEPS_EXCEEDED", f"Exceeded max_agent_steps={budget.max_steps}")
    if budget.tool_calls_used > budget.max_tool_calls:
        return GuardrailOutcome("budget", False, "MAX_TOOL_CALLS_EXCEEDED", f"Exceeded max_tool_calls={budget.max_tool_calls}")
    if budget.tokens_used > budget.max_tokens:
        return GuardrailOutcome("budget", False, "MAX_TOKENS_EXCEEDED", f"Exceeded max_tokens={budget.max_tokens}")
    if budget.elapsed_seconds > budget.max_wall_clock_seconds:
        return GuardrailOutcome("budget", False, "WALL_CLOCK_BUDGET_EXCEEDED", f"Exceeded max_wall_clock_seconds={budget.max_wall_clock_seconds}")
    if budget.actions_this_hour > budget.max_actions_per_hour:
        return GuardrailOutcome("budget", False, "HOURLY_ACTION_QUOTA_EXCEEDED", f"Exceeded max_actions_per_hour={budget.max_actions_per_hour}")

    if plan_payload is not None:
        key_fields = {
            "action": plan_payload.get("action"),
            "target": plan_payload.get("target"),
            "field": plan_payload.get("field"),
            "to_value": plan_payload.get("to_value"),
        }
        fp = hashlib.sha256(json.dumps(key_fields, sort_keys=True).encode()).hexdigest()[:16]
        budget.plan_counts[fp] = budget.plan_counts.get(fp, 0) + 1
        if budget.plan_counts[fp] > budget.max_identical_plans:
            return GuardrailOutcome(
                layer="budget",
                passed=False,
                code="LOOP_DETECTED",
                reason=f"Identical plan proposed {budget.plan_counts[fp]} times (cap={budget.max_identical_plans}); halting loop",
            )

    return GuardrailOutcome(layer="budget", passed=True, code="BUDGET_OK", reason="Within execution budgets")
