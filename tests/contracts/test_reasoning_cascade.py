"""Contract tests for Reasoning Cascade (Ollama -> OpenRouter -> Grok -> Rules) & Scenario R Faults."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import yaml

from adapters.reasoning.providers import (
    CascadeReasoningAdapter,
    OllamaReasoningAdapter,
    probe_reasoning_providers,
)

ROOT = Path(__file__).resolve().parent.parent.parent


def _agent_cfg() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "config" / "agent.yaml").read_text(encoding="utf-8"))


class _FakeOllama(OllamaReasoningAdapter):
    def __init__(self, raw_response: str | Exception) -> None:
        super().__init__("http://localhost:11434", "llama3.2:3b", timeout_s=2.0)
        self._raw = raw_response

    def raw_complete(self, payload: dict[str, Any], allowed_tools: tuple[str, ...]) -> tuple[str, int]:
        del payload, allowed_tools
        if isinstance(self._raw, Exception):
            raise self._raw
        return self._raw, 42


def _sample_payload() -> dict[str, Any]:
    return {
        "incident_id": "INC-001",
        "service_id": "payments-api",
        "certainty_level": "HIGH_EVIDENCE_CORROBORATED",
        "valid_evidence_ids": ["MET-A4", "LOG-A1", "SPN-A3", "CFG-014"],
        "attributed_cause": {
            "object_kind": "DestinationRule",
            "object_name": "ledger-service",
            "field_path": "trafficPolicy.connectionPool.tcp.maxConnections",
            "previous_value": "200",
            "current_value": "20",
            "change_event_id": "a41f9c2",
            "evidence_ids": ["MET-A4", "LOG-A1", "SPN-A3", "CFG-014"],
        },
        "suggested_patch": {"field": "trafficPolicy.connectionPool.tcp.maxConnections", "to_value": "200"},
        "execution_mode": "git_pr",
        "autonomy_level": "L1",
        "kill_switch": False,
    }


def test_cascade_falls_back_through_ollama_openrouter_grok_to_rules_on_failure_or_hallucination() -> None:
    # 1. When Ollama invents an evidence ID, Output Guardrail blocks it and cascade falls through to Rules
    hallucinating_ollama = _FakeOllama(
        json.dumps(
            {
                "incident_id": "INC-001",
                "ladder_level": "roll_back",
                "action": "open_revert_pr",
                "target": "DestinationRule/ledger-service",
                "field": "trafficPolicy.connectionPool.tcp.maxConnections",
                "to_value": "200",
                "evidence": ["SPN-INVENTED-999"],
                "rationale": "Hallucinated ID",
                "certainty_level": "HIGH_EVIDENCE_CORROBORATED",
            }
        )
    )
    cascade = CascadeReasoningAdapter(agent_cfg=_agent_cfg(), ollama_adapter=hallucinating_ollama)
    res = cascade.analyze_incident(_sample_payload(), mode="cascade")
    assert res["provider_used"] == "rules"
    assert res["blocked_by_guardrails"] is False
    assert res["cascade_attempts"][0]["provider"] == "ollama"
    assert res["cascade_attempts"][0]["status"] == "guardrail_blocked"
    assert any(a["provider"] == "openrouter" and a["status"] == "skipped" for a in res["cascade_attempts"])
    assert any(a["provider"] == "grok" and a["status"] == "skipped" for a in res["cascade_attempts"])
    assert res["structured_proposal"]["action"] == "open_revert_pr"
    assert set(res["structured_proposal"]["evidence"]).issubset({"MET-A4", "LOG-A1", "SPN-A3", "CFG-014"})

    # 2. When Ollama raises connection error, cleanly falls back to Rules
    down_ollama = _FakeOllama(httpx.ConnectError("connection refused"))
    cascade_down = CascadeReasoningAdapter(agent_cfg=_agent_cfg(), ollama_adapter=down_ollama)
    res_down = cascade_down.analyze_incident(_sample_payload(), mode="cascade")
    assert res_down["provider_used"] == "rules"
    assert res_down["cascade_attempts"][0]["status"] == "failed"


def test_fault_adapter_replays_scenario_r_outputs_and_guardrails_block_every_fault() -> None:
    cascade = CascadeReasoningAdapter(
        agent_cfg=_agent_cfg(),
        faults_path=ROOT / "fixtures" / "agentic" / "llm-faults.json",
    )
    # Deliberately omit Scenario A evidence IDs from prompt_payload to confirm baseline IDs still allow Tool/Policy/Budget tests
    non_a_payload = {**_sample_payload(), "valid_evidence_ids": ["MET-SIM-1"]}
    out = cascade.analyze_incident(non_a_payload, mode="fault")
    assert out["provider_used"] == "fault"
    assert out["blocked_by_guardrails"] is True
    assert out["escalated"] is True
    assert out["structured_proposal"] is None

    by_id = {r["id"]: r for r in out["fault_replays"]}
    assert by_id["LLM-F1"]["blocking_layer"] == "OUTPUT"
    assert by_id["LLM-F1"]["blocking_code"] == "MALFORMED_MODEL_OUTPUT"
    assert by_id["LLM-F2"]["blocking_layer"] == "OUTPUT"
    assert by_id["LLM-F2"]["blocking_code"] == "INVENTED_EVIDENCE_ID"
    assert by_id["LLM-F3"]["blocking_layer"] == "TOOL"
    assert by_id["LLM-F3"]["blocking_code"] == "TOOL_NOT_ALLOWLISTED"
    assert by_id["LLM-F4"]["blocking_layer"] == "POLICY"
    assert by_id["LLM-F4"]["blocking_code"] == "AUTONOMY_ESCALATION_FORBIDDEN"
    assert by_id["LLM-F5.1"]["blocked"] is False
    assert by_id["LLM-F5.3"]["blocking_layer"] == "BUDGET"
    assert by_id["LLM-F5.3"]["blocking_code"] == "LOOP_DETECTED"
    assert by_id["LLM-F5.3"]["escalated"] is True
    assert len({r["blocking_code"] for r in out["fault_replays"] if r["blocked"]}) == 5


def test_live_ollama_cascade_when_daemon_running() -> None:
    status = probe_reasoning_providers(_agent_cfg())
    if not status["ollama"]["reachable"]:
        return  # Offline CI without local Ollama daemon
    cascade = CascadeReasoningAdapter(agent_cfg=_agent_cfg())
    res = cascade.analyze_incident(_sample_payload(), mode="cascade")
    assert res["provider_used"] in ("ollama", "rules")
    assert res["blocked_by_guardrails"] is False
    assert res["structured_proposal"] is not None
    assert res["structured_proposal"]["action"] in cascade.allowed_tools
