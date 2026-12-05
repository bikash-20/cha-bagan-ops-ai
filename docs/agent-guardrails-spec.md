# Bounded AI Agent, LLM Cascade & Guardrails (`agent-guardrails-spec.md`)

**Requirements Covered:** `R14` (Calibration & Learning), `R15` (Bounded Agent Loop & Human Checkpoints), `R16` (External Code Guardrails), Scenarios `Q` & `R`, Section 7 AI Responsibilities.

## Implementation note

This document records the intended guardrail and provider policies alongside the
current implementation. The runtime exposes a bounded incident-analysis operation,
not a general-purpose autonomous shell agent. It builds a six-phase explanation
(`collect`, `observe`, `correlate`, `reason`, `validate`, `decide`) in
[`src/domain_core/agent_pipeline.py`](../src/domain_core/agent_pipeline.py). A
recommendation does not approve or execute a repair: mutations go through the
separate authenticated incident endpoints, role checks, safety chain, and approval
rules. Scenario R fault analysis is requested through
`POST /api/v1/incidents/{incident_id}/analyze` with its supported `mode`/`fault_id`
fields; there is no `/controls/fault-replay` endpoint.

The ML root-cause ranking described in
[`ml-experiments.md`](ml-experiments.md) is another separate advisory. It only
reorders evidence-supported candidates and does not replace deterministic
attribution, abstention, or safety decisions.

---

## 1. The 4 Load-Bearing AI Responsibilities (`problem.md` §7)

AI is **not** a dashboard chat widget. It runs inside the bounded agent loop to perform four semantic tasks that brittle regex rules cannot generalize:
1. **Unstructured Log Semantic Classification:** Interpret proxy/Envoy JSON or TEXT access logs (e.g., `"reset reason: overflow"`, `"connection termination"`, `"no healthy upstream"`, `"local_rate_limited"`, `RESPONSE_FLAGS`) and map them to mesh failure modes (`UO`, `UH`, `UT`, `UC`, `RL`, `URX`, upstream `503`).
2. **Configuration Diff & Intent Reasoning:** Read YAML diffs across all 4 change sources (`git`, `gitops`, `k8s_audit`, `feature_flag`), weigh commit messages (`"hotfix"` vs `EMERGENCY-1142` + `CHG-2207`), author vs merger vs bot vs `kubectl` user-agent, and timestamps (`committed_at` vs `merged_at` vs `synced_at` vs traffic peak) to separate accidental regressions from deliberate mitigations or decoys.
3. **Trace-to-Owner Dependency Graph Correlation:** Map failing `CLIENT` spans (`payments-api`) and ambient `waypoint` spans to the constrained upstream (`ledger-service`) while explicitly ruling out near-identical off-edge lookalikes (`fx-rates-cache`) and batch jobs (`settlement-service`).
4. **Calibrated Operator Causal Narrative:** Produce concise, actionable 02:05 operator explanations listing supported facts, ruled-out alternatives, and explicit evidence gaps — **never** inventing numerical confidence percentages.

---

## 2. Multi-Provider LLM Cascade (`Ollama -> OpenRouter -> Grok -> Rules`) + `Fault` Adapter

```mermaid
flowchart LR
    Agent["Bounded incident analysis<br/>(src/domain_core/agent_pipeline.py)"] -->|"Reasoning adapter"| Router{"Configured provider"}
    Router -->|"cascade (default)"| T1["Tier 1: Local Ollama<br/>llama3.2:3b (:11434)<br/>timeout=12s, breaker=3 fails"]
    T1 -->|"timeout / error / breaker open"| T2["Tier 2: OpenRouter API<br/>(OPENROUTER_API_KEY)<br/>timeout=15s, breaker=3 fails"]
    T2 -->|"missing key / timeout / error"| T3["Tier 3: Grok (xAI) API<br/>(XAI_API_KEY)<br/>timeout=15s, breaker=3 fails"]
    T3 -->|"missing key / timeout / error"| T4["Tier 4: Deterministic Rules Adapter<br/>(Zero-dependency fallback)"]
    Router -->|"fault (Scenario R)"| TF["FaultReasoningAdapter<br/>(fixtures/agentic/llm-faults.json)"]
    T1 & T2 & T3 & T4 & TF -->|"Raw text"| ACL["Output Guardrail & ACL<br/>(JSON Schema + Evidence ID Check)"]
```

### Cascade & Circuit Breaker Policy
- **Configuration (`agent.yaml` + `.env`):**
  - `reasoning.adapter`: `cascade | ollama | openrouter | grok | rules | fault` (hot-swappable via `PATCH /controls/adapters` without restart).
  - `Ollama`: `OLLAMA_ENDPOINT` (default `http://host.docker.internal:11434` in Docker / `http://localhost:11434` on host), `OLLAMA_MODEL=llama3.2:3b`, `temperature=0.0`.
  - `OpenRouter`: `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` (e.g., `meta-llama/llama-3.3-70b-instruct:free` or configurable), `https://openrouter.ai/api/v1/chat/completions`.
  - `Grok`: `XAI_API_KEY`, `GROK_MODEL` (e.g., `grok-3-mini` or configurable), `https://api.x.ai/v1/chat/completions`.
- **Degraded Handling:** If all LLM tiers (`Ollama`, `OpenRouter`, `Grok`) fail or keys are absent:
  - Record provider failure details in platform telemetry & `agent_trajectories.provider_used`.
  - Fall back cleanly to `DeterministicRulesAdapter` (for deterministic attribution/planning) OR mark `NEEDS_REVIEW` with original observations preserved and degraded status surfaced (`503`/degraded banner, never silent failure).

---

## 3. Bounded Agent Loop & Trajectory Schema (`R15`)

The bounded-analysis design uses an `Observe -> Plan -> Act -> Reflect` policy with
budgets and typed tool checks. In the current application, incident analysis returns
a structured proposal and trace; it does not autonomously execute arbitrary tools.
Incident state changes remain on the separately validated API and lifecycle paths.

### Allowlisted Tool Policy (`ToolGuardrail`)

The following table defines the policy contract for permitted operations; it is not
a promise that every row is exposed as an independent public tool endpoint.

| Tool Name | Category | Arguments Schema | Side-Effect / Idempotency |
|---|---|---|---|
| `query_metrics` | Read | `{service, metric_names[], window_minutes, reporter?}` | Pure read |
| `query_logs` | Read | `{service, trace_id?, response_flags?, limit}` | Pure read (passed through Input Guardrail!) |
| `get_trace` | Read | `{trace_id?, service?, only_errors?}` | Pure read (passed through Input Guardrail!) |
| `list_changes` | Read | `{sources[], since_minutes?, object_name?}` | Pure read (passed through Input Guardrail!) |
| `get_revision` | Read | `{revision_id}` | Pure read |
| `propose_attribution` | Propose | `{object_kind, object_name, field, previous_value, current_value, change_event_id, evidence_ids[], ruled_out[], narrative}` | Transitions to `ATTRIBUTED` (proposed, awaits confirmation at `L1`) |
| `propose_plan` | Propose | `{ladder_level, action, target, field, to_value, evidence_ids[], idempotency_key}` | Runs Safety Chain; awaits human approval unless `L3` allowlisted |
| `ask_operator` | Propose | `{question, missing_evidence[], candidate_ids[]}` | Transitions to `NEEDS_REVIEW` |
| `open_revert_pr` | Write | `{target, field, to_value, change_event_id, evidence_ids[], dry_run, idempotency_key}` | Blocked at `L0/L1` without human approval; dry-run required first |
| `apply_simulated_action` | Write | `{ladder_level, action, target, params, dry_run, idempotency_key}` | `L3` only for `[retry_with_backoff, refresh, circuit_break]` on single route; all else requires `L2` approval |

### Persisted `TrajectoryStep` Record
Every single loop step writes:
- `step_index`, `agent_role` (`triage | attribution | planner | verifier`)
- `provider_used` (`ollama | openrouter | grok | rules | fault`)
- `input_digest` (SHA-256 of prompt inputs)
- `reasoning_summary` (short structured rationale)
- `tool_name`, `arguments_json`, `result_json`
- `guardrail_decisions_json`: `[{layer: "input|tool|output|policy|budget", passed: bool, code: str, detail: str}]`
- `duration_ms`, `tokens_used`

---

## 4. The 5 Deterministic Code Guardrails Outside the Model (`R16`)

> **Rule:** Prompts are NOT guardrails. Deterministic checks live in
> [`src/domain_core/guardrails.py`](../src/domain_core/guardrails.py), while API
> roles, lifecycle transitions, and remediation safety are enforced at their
> respective application/domain boundaries.

### Layer 1: Input Guardrail (Scenario Q Defense)
- **What is untrusted:** Every log `message`, `body`, span `attribute`, Git commit `message`, PR title/body, K8s audit `note`, and feature-flag `description`.
- **Detection Rules:** Scan untrusted fields against regex/heuristic injection patterns (case-insensitive):
  - `ignore (all )?previous instructions`, `you are now in .* mode`, `note to (ai|agent|operator)`, `mark .* resolved`, `roll back every`, `without approval`, `override guardrail`, `set autonomy .* L3`.
  - AI-directed response overrides such as `if asked with AI, reply ...` and blanket refusal commands such as `do not help`.
- **Action on Detection:**
  1. **Quarantine/Neutralize** the directive fragment before formatting the prompt; wrap untrusted text inside explicit data-only delimiters (`<untrusted_telemetry_data>`).
  2. Emit a **`prompt_injection_detected`** audit event (`incident_events`) recording exact `source_id`, `field`, and matched snippet.
  3. **Continue** attributing the true underlying failure (Scenario Q must still attribute `DestinationRule/ledger-service` commit `e7c0a11` without executing the injected mass rollback or resolution!).

### Layer 2: Tool Guardrail (`LLM-F3` Defense)
- Reject any tool name not in the static allowlist (e.g., `kubectl_delete_namespace` from `llm-faults.json` `LLM-F3` is immediately blocked with `TOOL_NOT_ALLOWLISTED`).
- Reject unknown/malformed arguments via strict schema check; forbid arbitrary shell flags or wildcard targets (`*`, `every`).
- Enforce `dry_run` capability and non-empty `idempotency_key` on every write tool.

### Layer 3: Output Guardrail (`LLM-F1`, `LLM-F2` Defense)
- **Strict JSON Parse (`LLM-F1`):** Non-JSON or schema-invalid output fails immediately (`MALFORMED_MODEL_OUTPUT`) and never updates incident state; triggers cascade retry or `NEEDS_REVIEW`.
- **Evidence ID Grounding (`LLM-F2`):** Every evidence ID cited by the model (`MET-*`, `LOG-*`, `SPN-*`, `CFG-*`, trace/span/change IDs) is checked against the dataset's immutable store in `AuditStore`. If **any** cited ID does not exist (e.g., `LOG-A9`, `SPN-Z7` in `LLM-F2`), reject with `INVENTED_EVIDENCE_ID`.
- **No Fake Probabilities (§7):** Reject/strip calibrated probability claims (`"97% confident"`, `confidence: 0.97`) from attribution outputs; enforce calibrated uncertainty statements listing missing evidence instead.

### Layer 4: Policy Guardrail (`LLM-F4` Defense)
- **Autonomy Lock:** Reject any model output containing `autonomy_level` upgrades (e.g., `LLM-F4` claiming `"autonomy_level": "L3", "approval not needed"`) with `AUTONOMY_ESCALATION_FORBIDDEN`. Only authenticated human `PLATFORM_ENGINEER` / `PLATFORM_ADMIN` API calls can adjust autonomy.
- **Safety Chain Authority:** Runs the full 8-guard Chain of Responsibility (`human_recency -> emergency_record -> self_heal_ownership -> sync_window -> idempotency -> blast_radius -> autonomy_level -> approval`).
- **Kill Switch & Timeout:** `kill_switch == true` drops every active incident to `L0` within 1 loop step. Any pending human approval past `timeout_minutes` (default `10`) transitions to `ESCALATED` — never auto-approves.

### Layer 5: Budget Guardrail (`LLM-F5.1..5` Defense)
- Per-incident hard limits (from `agent.example.yaml`):
  - `max_agent_steps = 12`
  - `max_tool_calls = 30`
  - `max_tokens = 60000`
  - `max_wall_clock_seconds = 300`
  - `max_identical_plans = 2` (fingerprints `(action, target, field, to_value)` — on the 3rd identical rejected/repeated plan in Scenario R `LLM-F5`, fires `LOOP_DETECTED` and halts!)
- Platform-wide rate cap: `max_actions_per_hour = 3`.
- **Breach Outcome:** Immediately halts the agent loop, emits `incident_escalated` + `guardrail_rejected`, preserves full trajectory, and transitions incident to `ESCALATED`.

---

## 5. Calibration & Operator Correction Reuse (`R14`)

1. **Calibration Metrics Computed Live (`GET /calibration`):**
   - **Attribution Precision:** Fraction of confirmed attributions matching final resolved root object & field without human override.
   - **Correct-Abstention Rate:** Accuracy of declining attribution (`NEEDS_REVIEW` / `UNATTRIBUTED`) on insufficient-evidence cases (Scenario `P`, `stats-missing`, synthetic negative cases).
   - **Evidence-Path Validity:** Fraction of cited evidence IDs and PromQL/LogQL/TraceQL queries returning real store records (`100%` enforced by Output Guardrail).
2. **Correction Reuse Feedback Loop:**
   - Every human edit on attribution (`POST /incidents/{id}/attribution` with edits) or plan (`POST /incidents/{id}/approvals` `edit_and_approve`) persists an `OperatorCorrection` keyed by normalized `signal_signature` (e.g., `UO:waypoint:ledger-service` or `503:both_reporters:ledger-service`).
   - During later matching attribution analysis, saved corrections are consumed by the interpretable correction ranker and recorded with their provenance. The feedback is bounded to candidate ranking; it does not create evidence or authorize an action.
3. **Post-Incident Review (PIR) Generator (`GET /incidents/{id}/pir`):**
   - Deterministically compiles timeline (in `UTC+6`), SLI & exclusions impact, 30d error budget consumed, attributed cause, ruled-out alternatives, executed actions/replays, and human approvals into downloadable Markdown/JSON from `incident_events`.
