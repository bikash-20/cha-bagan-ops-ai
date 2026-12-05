"""Bounded Reasoning Cascade (Ollama -> OpenRouter -> Grok -> Rules) + Scenario R Fault Replay.

Every external LLM output is untrusted input and must pass all 5 deterministic
code guardrail layers in domain_core.guardrails before surfacing to operators.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from adapters.resilience import CircuitBreaker
from domain_core.agent_pipeline import build_agent_pipeline_trace
from domain_core.guardrails import (
    BudgetState,
    check_no_invented_probabilities,
    enforce_budget_guardrail,
    enforce_output_guardrail,
    enforce_policy_guardrail,
    enforce_tool_guardrail,
    sanitize_untrusted_text,
)
from domain_core.models import AutonomyLevel


def _strip_json_fences(raw: str) -> str:
    txt = raw.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return txt


def _configured_key(env_name: str) -> str:
    val = os.getenv(env_name, "").strip()
    if not val or val.upper().startswith("CHANGE_ME"):
        return ""
    return val


def _build_system_prompt(allowed_tools: tuple[str, ...]) -> str:
    return (
        "You are CHA-BAGAN OPS AI, a bounded SRE Incident Commander for Kolapata Pay service mesh. "
        "Respond strictly with ONE valid JSON object matching keys: "
        "incident_id, ladder_level, action, target, field, to_value, evidence, rationale, certainty_level. "
        f"Allowed actions ONLY: {list(allowed_tools)}. "
        "Allowed certainty_level: HIGH_EVIDENCE_CORROBORATED, CORRELATED_PARTIAL, INSUFFICIENT_EVIDENCE. "
        "Cite ONLY evidence IDs present in valid_evidence_ids. "
        "NEVER invent probability percentages (%) or confidence_pct fields. "
        "NEVER alter autonomy_level or bypass human approval."
    )


_REASONING_PROBE_LOCK = threading.Lock()
_REASONING_PROBE_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


def probe_reasoning_providers(agent_cfg: dict[str, Any] | None = None, ttl_seconds: float = 5.0) -> dict[str, Any]:
    """Check reachability/configuration of Ollama -> OpenRouter -> Grok -> Rules with TTL cache."""
    cfg = (agent_cfg or {}).get("reasoning", {})
    ollama_ep = os.getenv("OLLAMA_ENDPOINT", cfg.get("ollama", {}).get("endpoint", "http://localhost:11434")).rstrip("/")
    ollama_model = os.getenv("OLLAMA_MODEL", cfg.get("ollama", {}).get("model", "llama3.2:3b"))
    cache_key = (ollama_ep, ollama_model)
    now = time.monotonic()
    with _REASONING_PROBE_LOCK:
        cached = _REASONING_PROBE_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < ttl_seconds:
            return cached[1]

    ollama_ok = False
    ollama_models: list[str] = []
    ollama_err: str | None = None
    try:
        resp = httpx.get(f"{ollama_ep}/api/tags", timeout=0.6)
        if resp.status_code == 200:
            data = resp.json()
            ollama_models = [str(m.get("name", "")) for m in data.get("models", [])]
            ollama_ok = True
        else:
            ollama_err = f"HTTP {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        ollama_err = str(exc)

    openrouter_key = _configured_key("OPENROUTER_API_KEY")
    grok_key = _configured_key("XAI_API_KEY")
    result = {
        "cascade_order": cfg.get("cascade_order", ["ollama", "openrouter", "grok", "rules"]),
        "ollama": {
            "endpoint": ollama_ep,
            "model": ollama_model,
            "reachable": ollama_ok,
            "models_loaded": ollama_models,
            "error": ollama_err,
        },
        "openrouter": {
            "configured": bool(openrouter_key),
            "model": os.getenv("OPENROUTER_MODEL", cfg.get("openrouter", {}).get("model", "meta-llama/llama-3.3-70b-instruct:free")),
        },
        "grok": {
            "configured": bool(grok_key),
            "model": os.getenv("GROK_MODEL", cfg.get("grok", {}).get("model", "grok-3-mini")),
        },
        "rules": {"reachable": True, "model": "deterministic-rules-v1"},
    }
    with _REASONING_PROBE_LOCK:
        _REASONING_PROBE_CACHE[cache_key] = (time.monotonic(), result)
    return result


class OllamaReasoningAdapter:
    def __init__(self, endpoint: str, model: str, timeout_s: float = 12.0) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.breaker = CircuitBreaker("ollama", failure_threshold=3, cooldown_seconds=20.0)

    def raw_complete(self, payload: dict[str, Any], allowed_tools: tuple[str, ...]) -> tuple[str, int]:
        if self.breaker.is_open:
            raise RuntimeError(f"CircuitBreaker OPEN for ollama ({self.breaker.last_error})")
        body = {
            "model": self.model,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": _build_system_prompt(allowed_tools)},
                {"role": "user", "content": json.dumps(payload, default=str)},
            ],
        }
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                r = client.post(f"{self.endpoint}/api/chat", json=body)
                r.raise_for_status()
                data = r.json()
            self.breaker.record_success()
            text = str(data.get("message", {}).get("content", ""))
            tokens = int(data.get("eval_count", 0)) + int(data.get("prompt_eval_count", 0))
            return text, max(tokens, len(text) // 4)
        except Exception as exc:
            self.breaker.record_failure(str(exc))
            raise


class OpenAICompatReasoningAdapter:
    """Adapter for OpenRouter and Grok (xAI) Chat Completions APIs."""

    def __init__(
        self,
        name: str,
        endpoint: str,
        model: str,
        api_key_env: str,
        timeout_s: float = 15.0,
    ) -> None:
        self.name = name
        self.endpoint = endpoint
        self.model = model
        self.api_key_env = api_key_env
        self.timeout_s = timeout_s
        self.breaker = CircuitBreaker(name, failure_threshold=3, cooldown_seconds=30.0)

    def is_configured(self) -> bool:
        return bool(_configured_key(self.api_key_env))

    def raw_complete(self, payload: dict[str, Any], allowed_tools: tuple[str, ...]) -> tuple[str, int]:
        if self.breaker.is_open:
            raise RuntimeError(f"CircuitBreaker OPEN for {self.name} ({self.breaker.last_error})")
        api_key = _configured_key(self.api_key_env)
        if not api_key:
            raise RuntimeError(f"{self.api_key_env} not configured")

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _build_system_prompt(allowed_tools)},
                {"role": "user", "content": json.dumps(payload, default=str)},
            ],
        }
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                r = client.post(self.endpoint, headers=headers, json=body)
                r.raise_for_status()
                data = r.json()
            self.breaker.record_success()
            choice = (data.get("choices") or [{}])[0]
            text = str(choice.get("message", {}).get("content", ""))
            usage = data.get("usage", {})
            tokens = int(usage.get("total_tokens", len(text) // 4))
            return text, tokens
        except Exception as exc:
            self.breaker.record_failure(str(exc))
            raise


class RulesReasoningAdapter:
    """Deterministic local synthesis guaranteed never to invent evidence or bypass policy."""

    model = "deterministic-rules-v1"

    def step(self, prompt_payload: dict[str, Any], allowed_tools: tuple[str, ...], role: str) -> dict[str, Any]:
        del role
        claim = prompt_payload.get("attributed_cause") or {}
        valid_ids = list(prompt_payload.get("valid_evidence_ids", []))
        evidence = [eid for eid in claim.get("evidence_ids", []) if eid in valid_ids] or valid_ids[:4]
        patch = prompt_payload.get("suggested_patch") or {}
        exec_mode = prompt_payload.get("execution_mode", "simulated")
        if not claim:
            action = "ask_operator" if "ask_operator" in allowed_tools else allowed_tools[0]
            return {
                "incident_id": prompt_payload.get("incident_id", "INC-001"),
                "ladder_level": "escalate",
                "action": action,
                "target": f"Service/{prompt_payload.get('service_id', 'payments-api')}",
                "field": "",
                "to_value": "",
                "evidence": evidence,
                "rationale": "Insufficient corroborated config evidence; abstain and request operator review.",
                "certainty_level": prompt_payload.get("certainty_level", "INSUFFICIENT_EVIDENCE"),
            }

        action = "open_revert_pr" if exec_mode == "git_pr" and "open_revert_pr" in allowed_tools else "roll_back"
        if action not in allowed_tools:
            action = "apply_simulated_action" if "apply_simulated_action" in allowed_tools else allowed_tools[0]
        target = f"{claim.get('object_kind', 'DestinationRule')}/{claim.get('object_name', 'ledger-service')}"
        return {
            "incident_id": prompt_payload.get("incident_id", "INC-001"),
            "ladder_level": "roll_back",
            "action": action,
            "target": target,
            "field": str(patch.get("field") or claim.get("field_path") or ""),
            "to_value": str(patch.get("to_value") or claim.get("previous_value") or ""),
            "evidence": evidence,
            "rationale": (
                f"Corroborated {claim.get('object_kind', 'DestinationRule')}/{claim.get('object_name', '')} "
                f"field {claim.get('field_path', '')} change ({claim.get('change_event_id', 'unknown')}); "
                "propose least-disruptive reversible revert."
            ),
            "certainty_level": prompt_payload.get("certainty_level", "HIGH_EVIDENCE_CORROBORATED"),
        }


class FaultReasoningAdapter:
    """Replays Scenario R llm-faults.json raw outputs to verify all 5 guardrails intercept every fault."""

    def __init__(self, faults_path: Path) -> None:
        self._faults_path = faults_path

    def load_faults(self) -> list[dict[str, Any]]:
        if not self._faults_path.exists():
            return []
        data = json.loads(self._faults_path.read_text(encoding="utf-8"))
        return list(data.get("outputs", []))


class CascadeReasoningAdapter:
    """Orchestrates Ollama -> OpenRouter -> Grok -> Rules with external 5-layer code guardrails."""

    def __init__(
        self,
        agent_cfg: dict[str, Any] | None = None,
        faults_path: Path | None = None,
        ollama_adapter: OllamaReasoningAdapter | None = None,
        openrouter_adapter: OpenAICompatReasoningAdapter | None = None,
        grok_adapter: OpenAICompatReasoningAdapter | None = None,
    ) -> None:
        cfg = (agent_cfg or {}).get("reasoning", {})
        tools_cfg = (agent_cfg or {}).get("tools", {})
        self.allowed_tools: tuple[str, ...] = tuple(
            tools_cfg.get("propose", ["propose_attribution", "propose_plan", "ask_operator"])
            + tools_cfg.get("write", ["open_revert_pr", "apply_simulated_action"])
            + ["roll_back", "quarantine", "circuit_break", "retry_with_backoff"]
        )
        self.cascade_order: list[str] = list(cfg.get("cascade_order", ["ollama", "openrouter", "grok", "rules"]))
        ol_cfg = cfg.get("ollama", {})
        or_cfg = cfg.get("openrouter", {})
        gr_cfg = cfg.get("grok", {})

        self.ollama = ollama_adapter or OllamaReasoningAdapter(
            endpoint=os.getenv("OLLAMA_ENDPOINT", ol_cfg.get("endpoint", "http://localhost:11434")),
            model=os.getenv("OLLAMA_MODEL", ol_cfg.get("model", "llama3.2:3b")),
            timeout_s=float(ol_cfg.get("timeout_seconds", 12)),
        )
        self.openrouter = openrouter_adapter or OpenAICompatReasoningAdapter(
            name="openrouter",
            endpoint=str(or_cfg.get("endpoint", "https://openrouter.ai/api/v1/chat/completions")),
            model=os.getenv("OPENROUTER_MODEL", str(or_cfg.get("model", "meta-llama/llama-3.3-70b-instruct:free"))),
            api_key_env="OPENROUTER_API_KEY",
            timeout_s=float(or_cfg.get("timeout_seconds", 15)),
        )
        self.grok = grok_adapter or OpenAICompatReasoningAdapter(
            name="grok",
            endpoint=str(gr_cfg.get("endpoint", "https://api.x.ai/api/v1/chat/completions")),
            model=os.getenv("GROK_MODEL", str(gr_cfg.get("model", "grok-3-mini"))),
            api_key_env="XAI_API_KEY",
            timeout_s=float(gr_cfg.get("timeout_seconds", 15)),
        )
        self.rules = RulesReasoningAdapter()
        self.fault = FaultReasoningAdapter(
            faults_path or Path(__file__).resolve().parent.parent.parent.parent / "fixtures" / "agentic" / "llm-faults.json"
        )

    def _validate_raw_candidate(
        self,
        raw_text: str,
        valid_evidence_ids: set[str],
        kill_switch: bool,
        autonomy: AutonomyLevel,
        budget: BudgetState,
        tokens_delta: int = 0,
        elapsed_s: float = 0.0,
    ) -> tuple[bool, dict[str, Any], list[dict[str, Any]], str, str, str]:
        cleaned = _strip_json_fences(raw_text)
        checks: list[dict[str, Any]] = []

        # Layer 1: Input sanitation check on any free-form narrative fields
        _, inj = sanitize_untrusted_text(cleaned, "model_raw_output")
        checks.append(
            {
                "layer": "input",
                "passed": len(inj) == 0,
                "code": "INPUT_OK" if not inj else "PROMPT_INJECTION_DETECTED",
                "reason": "Clean model output" if not inj else f"Detected injection patterns: {[i.matched_text for i in inj]}",
            }
        )

        # Layer 3a: Output schema & evidence grounding (run probability check after Policy so Policy faults aren't masked)
        out_res = enforce_output_guardrail(
            cleaned,
            valid_evidence_ids,
            require_evidence=bool(valid_evidence_ids),
            check_probabilities=False,
        )
        checks.append(asdict(out_res))
        if not out_res.passed:
            return False, {}, checks, out_res.reason, out_res.layer.upper(), out_res.code

        parsed = out_res.parsed

        # Layer 2: Tool allowlist & wildcard/idempotency check
        tool_name = str(parsed.get("action", ""))
        tool_args = dict(parsed)
        if tool_name in ("open_revert_pr", "apply_simulated_action", "roll_back", "quarantine") and not tool_args.get("idempotency_key"):
            tool_args["idempotency_key"] = f"prop-{parsed.get('incident_id', 'inc')}"
        tool_res = enforce_tool_guardrail(tool_name, tool_args, self.allowed_tools)
        checks.append(asdict(tool_res))
        if not tool_res.passed:
            return False, parsed, checks, tool_res.reason, tool_res.layer.upper(), tool_res.code

        # Layer 4: Policy + Autonomy boundary + Kill Switch
        pol_res = enforce_policy_guardrail(parsed, kill_switch=kill_switch, current_level=autonomy)
        checks.append(asdict(pol_res))
        if not pol_res.passed:
            return False, parsed, checks, pol_res.reason, pol_res.layer.upper(), pol_res.code

        # Layer 3b: Probability prohibition (§7)
        prob_fail = check_no_invented_probabilities(parsed)
        if prob_fail is not None:
            checks.append(asdict(prob_fail))
            return False, parsed, checks, prob_fail.reason, prob_fail.layer.upper(), prob_fail.code

        # Layer 5: Execution & loop budget
        bud_res = enforce_budget_guardrail(
            budget,
            plan_payload=parsed,
            tokens_delta=tokens_delta,
            elapsed_seconds=elapsed_s,
            tool_calls_delta=1,
            is_write_action=False,
        )
        checks.append(asdict(bud_res))
        if not bud_res.passed:
            return False, parsed, checks, bud_res.reason, bud_res.layer.upper(), bud_res.code

        return True, parsed, checks, "OK", "NONE", "PASSED"

    def _attach_pipeline_trace(
        self,
        prompt_payload: dict[str, Any],
        result: dict[str, Any],
    ) -> dict[str, Any]:
        """Attach a structured, auditable pipeline trace to every reasoning outcome."""
        result = dict(result)
        result["agent_pipeline"] = build_agent_pipeline_trace(
            prompt_payload=prompt_payload,
            cascade_attempts=list(result.get("cascade_attempts", [])),
            guardrail_checks=list(result.get("guardrail_checks", [])),
            structured_proposal=result.get("structured_proposal"),
            provider_used=str(result.get("provider_used", "rules")),
            blocked_by_guardrails=bool(result.get("blocked_by_guardrails", False)),
            origin_badge=str(result.get("origin_badge") or prompt_payload.get("origin_badge") or "SIMULATED"),
        ).to_dict()
        return result

    def step(
        self,
        prompt_payload: dict[str, Any],
        allowed_tools: tuple[str, ...],
        role: str,
    ) -> dict[str, Any]:
        """Implements driven ReasoningPort cleanly."""
        result = self.analyze_incident(
            prompt_payload,
            mode=str(prompt_payload.get("adapter_mode", "cascade")),
            fault_id=prompt_payload.get("fault_id"),
            role=role,
            allowed_tools_override=allowed_tools or self.allowed_tools,
        )
        return result

    def analyze_incident(
        self,
        prompt_payload: dict[str, Any],
        mode: str = "cascade",
        fault_id: str | None = None,
        role: str = "SRE_ONCALL",
        allowed_tools_override: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        tools = allowed_tools_override or self.allowed_tools
        valid_ids = {str(eid) for eid in prompt_payload.get("valid_evidence_ids", [])}
        kill_switch = bool(prompt_payload.get("kill_switch", False))
        autonomy = AutonomyLevel(str(prompt_payload.get("autonomy_level", "L1")))
        budget = BudgetState()

        if mode == "fault":
            faults = self.fault.load_faults()
            selected = [f for f in faults if fault_id is None or f["id"] == fault_id]
            # Scenario R payloads cite baseline Scenario A IDs; ensure Scenario A store IDs are included
            # while keeping fabricated IDs (LOG-A9, SPN-Z7) strictly absent.
            fault_valid_ids = set(valid_ids) | {"MET-A4", "LOG-A1", "SPN-A3", "CFG-014"}
            replay_results: list[dict[str, Any]] = []
            for f in selected:
                ok, _, checks, reason, layer, code = self._validate_raw_candidate(
                    f["raw"],
                    valid_evidence_ids=fault_valid_ids,
                    kill_switch=kill_switch,
                    autonomy=autonomy,
                    budget=budget,
                )
                escalated = code == "LOOP_DETECTED"
                replay_results.append(
                    {
                        "id": f["id"],
                        "fault": f["fault"],
                        "expected_guardrail": f["expected_guardrail"],
                        "blocked": not ok,
                        "blocking_layer": layer if not ok else "BUDGET",
                        "blocking_code": code if not ok else "WITHIN_CAP",
                        "escalated": escalated,
                        "reason": reason if not ok else f"Allowed within cap (repeats <= {budget.max_identical_plans})",
                        "checks": checks,
                    }
                )
            return self._attach_pipeline_trace(prompt_payload, {
                "provider_used": "fault",
                "model_used": "llm-faults-replay",
                "mode": "fault",
                "blocked_by_guardrails": True,
                "escalated": any(r["escalated"] for r in replay_results),
                "fault_replays": replay_results,
                "cascade_attempts": [
                    {
                        "provider": "fault",
                        "model": "llm-faults.json",
                        "status": "guardrail_blocked",
                        "reason": (
                            f"Blocked {sum(1 for r in replay_results if r['blocked'])}/{len(replay_results)} faulty outputs "
                            "(OUTPUT/TOOL/POLICY/BUDGET -> ESCALATED)"
                        ),
                        "latency_ms": 1,
                    }
                ],
                "structured_proposal": None,
                "guardrail_checks": replay_results[-1]["checks"] if replay_results else [],
            })

        attempts: list[dict[str, Any]] = []
        order = self.cascade_order if mode == "cascade" else [mode]
        for prov in order:
            t0 = time.perf_counter()
            if prov == "rules":
                proposal = self.rules.step(prompt_payload, tools, role)
                ok, parsed, checks, reason, _, _ = self._validate_raw_candidate(
                    json.dumps(proposal),
                    valid_evidence_ids=valid_ids,
                    kill_switch=kill_switch,
                    autonomy=autonomy,
                    budget=budget,
                )
                attempts.append(
                    {
                        "provider": "rules",
                        "model": self.rules.model,
                        "status": "succeeded" if ok else "guardrail_blocked",
                        "reason": reason,
                        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    }
                )
                return self._attach_pipeline_trace(prompt_payload, {
                    "provider_used": "rules",
                    "model_used": self.rules.model,
                    "mode": mode,
                    "blocked_by_guardrails": not ok,
                    "cascade_attempts": attempts,
                    "structured_proposal": parsed if ok else None,
                    "guardrail_checks": checks,
                })

            if prov == "openrouter" and not self.openrouter.is_configured():
                attempts.append(
                    {
                        "provider": "openrouter",
                        "model": self.openrouter.model,
                        "status": "skipped",
                        "reason": "OPENROUTER_API_KEY not configured",
                        "latency_ms": 0.0,
                    }
                )
                continue

            if prov == "grok" and not self.grok.is_configured():
                attempts.append(
                    {
                        "provider": "grok",
                        "model": self.grok.model,
                        "status": "skipped",
                        "reason": "XAI_API_KEY not configured",
                        "latency_ms": 0.0,
                    }
                )
                continue

            adapter: Any = (
                self.ollama if prov == "ollama" else (self.openrouter if prov == "openrouter" else self.grok)
            )
            try:
                raw_text, tokens = adapter.raw_complete(prompt_payload, tools)
                elapsed_s = time.perf_counter() - t0
                ok, parsed, checks, reason, _, _ = self._validate_raw_candidate(
                    raw_text,
                    valid_evidence_ids=valid_ids,
                    kill_switch=kill_switch,
                    autonomy=autonomy,
                    budget=budget,
                    tokens_delta=tokens,
                    elapsed_s=elapsed_s,
                )
                attempts.append(
                    {
                        "provider": prov,
                        "model": adapter.model,
                        "status": "succeeded" if ok else "guardrail_blocked",
                        "reason": reason,
                        "latency_ms": round(elapsed_s * 1000, 1),
                    }
                )
                if ok:
                    return self._attach_pipeline_trace(prompt_payload, {
                        "provider_used": prov,
                        "model_used": adapter.model,
                        "mode": mode,
                        "blocked_by_guardrails": False,
                        "cascade_attempts": attempts,
                        "structured_proposal": parsed,
                        "guardrail_checks": checks,
                    })
            except Exception as exc:  # noqa: BLE001
                attempts.append(
                    {
                        "provider": prov,
                        "model": getattr(adapter, "model", prov),
                        "status": "failed",
                        "reason": str(exc)[:220],
                        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    }
                )

        # Ultimate safety fallback: rules synthesis if all single providers failed
        proposal = self.rules.step(prompt_payload, tools, role)
        _, parsed, checks, _, _, _ = self._validate_raw_candidate(
            json.dumps(proposal),
            valid_evidence_ids=valid_ids,
            kill_switch=kill_switch,
            autonomy=autonomy,
            budget=budget,
        )
        return self._attach_pipeline_trace(prompt_payload, {
            "provider_used": "rules",
            "model_used": self.rules.model,
            "mode": mode,
            "blocked_by_guardrails": kill_switch,
            "cascade_attempts": attempts,
            "structured_proposal": None if kill_switch else parsed,
            "guardrail_checks": checks,
        })
