# 0002 — Enforcing All Agent Guardrails Outside the Model in Deterministic Code

Status: accepted

System prompts cannot safely constrain an LLM against untrusted telemetry prompt injections (Scenario Q) or malformed, hallucinated, out-of-policy, and looping model outputs (Scenario R), especially across heterogeneous providers (`Ollama`, `OpenRouter`, `Grok`). We decided to isolate all reasoning adapters behind an Anti-Corruption Layer and enforce five deterministic guardrail layers (`Input`, `Tool`, `Output`, `Policy`, `Budget`) in pure Python inside [`src/domain_core/guardrails.py`](../../src/domain_core/guardrails.py), completely outside the model and prompt layer.

## Considered Options
- **Prompt-only guardrails / model self-scoring confidence:** Rejected because untrusted proxy logs and commit messages share the prompt context (`Scenario Q`) and model-stated probabilities (`"97%"`) violate Section 7's calibration rule.
- **Provider-specific safety plugins:** Rejected because swapping between `Ollama`, `OpenRouter`, `Grok`, `Rules`, and `Fault` adapters must preserve identical enforcement guarantees.

## Consequences
- Untrusted log lines, span attributes, and commit messages are sanitized and scanned for injection directives before entering any prompt, triggering `prompt_injection_detected` audit events while still attributing the real root cause.
- Write tools require static allowlist membership, strict schema validation, `dry_run` verification, and an `idempotency_key`; model outputs citing non-existent evidence IDs or attempting to raise `autonomy_level` are deterministically rejected before reaching the Section 9 state machine.
- Per-incident step/tool/token/wall-clock caps and an identical-plan loop detector (`max_identical_plans=2`) halt runaway agents cleanly into `ESCALATED` with the full `agent_trajectories` log preserved.
