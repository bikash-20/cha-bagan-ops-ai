from __future__ import annotations

from domain_core.agent_pipeline import build_agent_pipeline_trace


def test_agent_pipeline_returns_all_phases_and_never_invents_a_cause() -> None:
    trace = build_agent_pipeline_trace(
        prompt_payload={
            "valid_evidence_ids": ["MET-A4", "LOG-A1"],
            "detected_failure_modes": ["client_pool_exhaustion"],
            "origin_badge": "SIMULATED",
            "attributed_cause": None,
            "certainty_level": "INSUFFICIENT_EVIDENCE",
            "kill_switch": False,
        },
        cascade_attempts=[{"provider": "rules", "status": "succeeded"}],
        guardrail_checks=[{"passed": True}, {"passed": True}],
        structured_proposal=None,
        provider_used="rules",
        blocked_by_guardrails=False,
        origin_badge="SIMULATED",
    )

    result = trace.to_dict()
    assert result["run_status"] == "needs_review"
    assert result["confidence"] == "INSUFFICIENT_EVIDENCE"
    assert [phase["key"] for phase in result["phases"]] == [
        "collect",
        "observe",
        "correlate",
        "reason",
        "validate",
        "decide",
    ]
    assert "No corroborated cause was found" in result["phases"][2]["summary"]
    assert result["notes"]


def test_agent_pipeline_marks_guardrail_blocks_before_decision() -> None:
    trace = build_agent_pipeline_trace(
        prompt_payload={
            "valid_evidence_ids": ["CFG-014"],
            "detected_failure_modes": [],
            "attributed_cause": {
                "object_kind": "DestinationRule",
                "object_name": "ledger-service",
                "evidence_ids": ["CFG-014"],
            },
            "kill_switch": True,
        },
        cascade_attempts=[],
        guardrail_checks=[{"passed": False, "code": "KILL_SWITCH_ACTIVE"}],
        structured_proposal=None,
        provider_used="rules",
        blocked_by_guardrails=True,
        origin_badge="FIXTURE",
    )

    result = trace.to_dict()
    assert result["run_status"] == "blocked"
    assert result["phases"][4]["status"] == "blocked"
    assert "Do not execute" in result["recommendation"]
