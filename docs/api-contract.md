# API Contract Specification (`api-contract.md`)

**Base URL (via R17 Load Balancer):** `http://localhost:8080/api/v1` (also proxied through Vite dev server `/api`)  
**Instances:** `api-1` (`:8001`) & `api-2` (`:8002`) behind `stack/lb/nginx.conf` (`:8080`)  
**Timestamps:** Canonical UTC ISO-8601 on the wire (`Z` / `+00:00`); client UI formats to `UTC+6` (`Asia/Dhaka`).  
**Auth:** Bearer HS256 JWT obtained from `/auth/login` or `/auth/demo-switch`.

---

## 1. Mandatory 5-Step Validation Order (`problem.md` §12)

Every mutating endpoint executes validation in this **strict sequence** (no exceptions):

1. **Field Presence & Type (`400` / `422`):** Validate JSON syntax, required fields, types, and non-empty strings.
2. **Identifier Resolution (`404`):** Resolve `incident_id`, `service_id`, `plan_id`, `action_id`, `revision_id`, or `entity_id` against the store. **Never coerce or substitute** an unknown identifier into a valid one.
3. **Idempotency Check (`200 OK`):** On action execution (`POST /incidents/{id}/actions`), look up `idempotency_key` *before* checking state preconditions. If already executed, increment `replay_count`, write `action_replayed` to `incident_events`, and return the original `200` response body without re-applying side effects (even if the incident has moved to `VERIFYING` or `RESOLVED`).
4. **Authorisation & Approval (`403` / `409`):** Verify JWT role permissions (`403` naming required permission and holder role) and approval status (`409 MISSING_APPROVAL` naming the required approver role).
5. **State Preconditions & Safety Guards (`409`):** Enforce Section 9 State Machine transitions and Chain-of-Responsibility safety guards (`RECENT_HUMAN_CHANGE`, `EMERGENCY_CHANGE_PROTECTED`, `CONTROLLER_CONTENTION`, `INVALID_STATE_TRANSITION`, `VERIFICATION_REQUIRED`).

---

## 2. Standard Error Body & Distinguishable `409` Taxonomy

Every non-2xx response returns the exact Section 12 envelope:

```json
{
  "error": "<CODE>",
  "message": "<human readable summary>",
  "detail": "<exact facts and next step the caller can act on>"
}
```

### Required Error Status & Code Mapping

| Status | `error` Code | Trigger Condition | Required `detail` Contents |
|---|---|---|---|
| `400` / `422` | `INVALID_INPUT` | Missing/invalid request field | Exact field path and constraint violated |
| `401` | `SESSION_EXPIRED` | Missing, invalid, or expired JWT | Prompt to re-authenticate; frontend preserves unsaved form context |
| `403` | `FORBIDDEN_ROLE` | Principal's role lacks permission or team ownership | Permission required + which role/team holds it |
| `404` | `RECORD_NOT_FOUND` | Unknown service, mesh object, revision, plan, or incident | Exact missing ID and record type |
| `409` | `MISSING_APPROVAL` | Action requires human approval not yet granted | Missing approval ID, required approver role (`SRE_ONCALL`/`PLATFORM_ENGINEER`), current state retained |
| `409` | `INVALID_STATE_TRANSITION` | Requested transition invalid from incident's current status | Conflicting transition, current status (e.g., `DETECTED`), prior state retained |
| `409` | `RECENT_HUMAN_CHANGE` | Target changed by identified human principal `< 30m` ago (or `EMERGENCY-`) | Human email/principal, commit SHA, timestamp & age in minutes (`22m`), current state, offer manual review |
| `409` | `CONTROLLER_CONTENTION` | Self-healing controller (`argocd`/`flux`) owns object with no active deny window | Controller name, app/path, sync policy/interval, state left in |
| `409` | `VERIFICATION_REQUIRED` | `POST /closure` attempted without recorded `recovery_verified` | Explain verification must be recorded in `VERIFYING` first |
| `409` | `KILL_SWITCH_ACTIVE` | Automated action attempted while `kill_switch=true` (`L0`) | State all incidents are pinned to `L0 Observe` until Kill Switch is cleared |
| `503` | `DEPENDENCY_UNAVAILABLE` | Telemetry backend, AuditStore, or all LLM providers unavailable | Preserve input payload, state degraded mode & manual review route |

---

## 3. Core Endpoints (`problem.md` §11 + Operational Controls)

### 3.1 Auth & Health (R17)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/auth/login` | Public | Email/password login -> `{access_token, token_type, expires_at_utc, user}` |
| `POST` | `/auth/demo-switch` | Public (demo env) | 1-click persona switch (`persona_id`) -> issues real signed HS256 JWT |
| `GET` | `/auth/me` | JWT | Current principal identity, role, team, allowed services |
| `GET` | `/health` | Public | Process liveness (`200 {status: "ok", instance_id}`) |
| `GET` | `/ready` | Public | Dependency-aware readiness (`PostgreSQL`, `Worker heartbeat`, `OTel Collector/Prometheus/Loki/Tempo`, `LLM cascade`). Returns `503` if PostgreSQL is down so nginx stops routing to broken instance (`R17`); returns `200` with `degraded: [...]` if auxiliary telemetry/LLM is offline (`R6`, `R13`). |
| `GET` | `/metrics` | Public | Prometheus exposition format for self-telemetry (`R13`) |

### 3.2 Domain Read & Configuration Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/services` | Returns all 8 challenge services, owning team, `edge_path` boolean, upstream dependency graph, and control-plane objects |
| `GET` | `/slo` | Returns externalized `slo_configs` + live computed SLI, canary health, shed rate, exclusions breakdown, counterfactuals, 4-tier dual-window burn rates, 30d error budget remaining, and latency SLI (`p99`) |
| `PATCH` | `/slo/{service_id}` | Updates `objective`, `window_days`, `budgeting_method` (`occurrences|timeslices`), `lookback_mode`, or `exclusions` (`SRE_ONCALL`, `PLATFORM_ADMIN`). Triggers **immediate live recompute** on stored data without re-ingest (`R1`). |
| `GET` | `/slo/{service_id}/export` | Exports OpenSLO YAML or Prometheus recording/alerting rule YAML (`R8`) |
| `GET` | `/observations` | Query params: `dataset_id`, `service`, `window_start`, `window_end`, `limit`, `offset`. Returns paginated requests, metric series, normalized logs, trace spans, and active PromQL/LogQL/TraceQL query strings (`R9`). |
| `GET` | `/revisions` | Query params: `dataset_id`, `path`, `source` (`git|gitops|k8s_audit|feature_flag`). Returns 4-source `change_events` with separate `committed_at`, `merged_at`, `synced_at`, author/merger/service-account fields. |
| `GET` | `/history/{entity_id}` | Returns immutable chronological `incident_events` for an incident, plan, or action (`UTC` + `UTC+6` helper). |

### 3.3 Scenario Ingestion & Live Evaluation Trigger

| Method | Path | Role | Purpose |
|---|---|---|---|
| `POST` | `/datasets/load` | `SRE_ONCALL`, `PLATFORM_ADMIN` | Loads a fixture (`scenario: A..Q`, `reading: part1|corrected`, `variant: ...`, optional `seed`) or runs against live `stack/` OTLP backends, deduplicating via `obs_key`. |
| `POST` | `/incidents/evaluate` | `SRE_ONCALL`, `PLATFORM_ADMIN` | Runs Stage 1–4 (`Observe -> Correlate -> Attribute -> Plan`) for a dataset & service via the active `Reasoning` adapter, persisting `Incident`, `Plan`, `AgentTrajectory`, and `Outbox`. |

### 3.4 Incident Lifecycle Endpoints (Exact §11 Paths + §12 Contracts)

#### `GET /incidents`
- Filters: `status`, `severity`, `service_id`, `dataset_id`, `limit` (default `50`), `offset`.
- Returns paginated list with `processing_state`, `decision_state`, `sli_value`, `burn_rate`, `severity`, `created_at`.

#### `GET /incidents/{id}`
- Returns full aggregate projection: indicator + counterfactual exclusions, attribution + ruled-out alternatives, clickable PromQL/LogQL/TraceQL evidence links + explicit evidence gaps, blast radius + retry amplification, proposed ladder plan + Safety Chain results, `cause_removed` vs `symptom_resolved`, step-by-step `agent_trajectories`, `operator_corrections`, and `history`.

#### `POST /incidents/{id}/attribution`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER`, or `SERVICE_OWNER` (scoped to owning team!).
- **Request Body:**
  ```json
  {
    "decision": "confirm",
    "object_kind": "DestinationRule",
    "object_name": "ledger-service",
    "field": "trafficPolicy.connectionPool.tcp.maxConnections",
    "previous_value": "200",
    "current_value": "20",
    "change_event": "a41f9c2",
    "ruled_out": [
      "ledger-service pod failure: all 8 replicas Ready, no restarts in window",
      "client-side timeout: p99 latency 380ms, no deadline breach in traces"
    ],
    "rationale": "Verified UO pending overflow and commit diff"
  }
  ```
  *(Supports `"decision": "decline"` -> moves to `NEEDS_REVIEW` + writes `cause_declined`; or modified fields -> records `OperatorCorrection` for R14 reuse!)*
- **Response (`200`):** Updated incident projection + `cause_attributed` / `cause_declined` event ID.

#### `PATCH /incidents/{id}`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN`.
- Change `severity` with required `severity_reason` (`severity_changed`), request `NEEDS_REVIEW`, resume `ESCALATED -> PLANNING`, or reopen `RESOLVED -> ATTRIBUTING` (preserving original closure entry, `§8`/`§9`).

#### `POST /incidents/{id}/plans`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN`.
- Assembles or edits a remediation plan on the ordered recovery ladder, runs all 8 Safety Chain guards, records `plan_proposed` (and `OperatorCorrection` if human-edited), and transitions `ATTRIBUTED -> PLANNING -> AWAITING_APPROVAL | EXECUTING | ESCALATED`.

#### `POST /incidents/{id}/approvals`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER` (or `TEAM-PAYMENTS` owner for emergency exemption).
- **Body:** `{"plan_id": "...", "decision": "approve | edit_and_approve | reject | escalate", "edited_actions": [...], "rationale": "..."}`.
- Rejecting moves `AWAITING_APPROVAL -> NEEDS_REVIEW`; approving unlocks `EXECUTING`; editing records `OperatorCorrection` with `rationale`.

#### `POST /incidents/{id}/actions`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` (or system worker acting at `L3` within guardrails).
- **Body (`examples/api/action-refused.json`):**
  ```json
  {
    "plan_id": "PLAN-009",
    "action_id": "ACT-003",
    "action": "roll_back",
    "target": "DestinationRule/ledger-service",
    "idempotency_key": "revert-ledger-maxconn",
    "dry_run": false
  }
  ```
- **Behaviour:** Executes 5-step §12 validation order.
  - On first valid execution: writes `outbox_messages` (`execute_action` / `open_revert_pr`) + `idempotency_records` + `incident_events` (`action_executed`) in one ACID transaction; transitions `EXECUTING -> VERIFYING`.
  - On duplicate `idempotency_key`: returns `200` with original response + `"replayed": true`, writes `action_replayed`.
  - On blocked safety guard (e.g., `human-recency < 30m` or `MISSING_APPROVAL` or `CONTROLLER_CONTENTION`): returns `409` with exact `error` code, preserves incident state, and writes `action_refused` to `incident_events`.

#### `POST /incidents/{id}/verification`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` (or worker hold-period check).
- Evaluates R8 SLI recovery over the hold window and records **`cause_removed`** and **`symptom_resolved`** independently (`R12`).
- If `cause_removed=True` and `symptom_resolved=False` (Scenario `M`): records event, keeps incident open/returns to `PLANNING` with held `load_shedding` suggestion (never marks resolved).
- If both `true`: records `recovery_verified` and enables human closure.

#### `POST /incidents/{id}/closure`
- **Roles:** `SRE_ONCALL`, `PLATFORM_ENGINEER` (`SERVICE_OWNER` & `ENGINEERING_MANAGER` get `403`).
- Validates `status == VERIFYING` AND `recovery_verified` exists (`409 VERIFICATION_REQUIRED` otherwise).
- Records `incident_resolved`, persists exact `error_budget_consumed`, decrements `error_budgets`, and returns `200` with generated Post-Incident Review (`R14`).

### 3.5 Agent Controls, Guardrails, Admin Telemetry & Calibration

| Method | Path | Role | Purpose |
|---|---|---|---|
| `POST` | `/controls/kill-switch` | `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Toggles global `kill_switch` (`true` immediately drops all active incidents to `L0 Observe`). |
| `PATCH` | `/controls/adapters` | `PLATFORM_ADMIN` | Config-only live adapter swap (`metrics`, `reasoning: cascade|ollama|openrouter|grok|rules|fault`, `remediation: simulated|git_pr`) (`§19`). |
| `POST` | `/controls/fault-replay` | `PLATFORM_ADMIN` | Runs Scenario `R` (`fixtures/agentic/llm-faults.json`) against the bounded agent + guardrails and returns step-by-step rejections & trajectory. |
| `GET` | `/admin/telemetry` | `PLATFORM_ADMIN`, `ENGINEERING_MANAGER`, `SRE_ONCALL` | Returns live node health (`api-1`, `api-2`, `nginx`), endpoint latency percentiles (`latest/avg/p95`), worker queue depth & age, dead-man's switch status, LLM cascade circuit-breaker states (`Ollama / OpenRouter / Grok / Rules`), 3 14B alert states, and security/prompt-injection feed. |
| `GET` | `/calibration` | All Authenticated | Returns R14 `attribution_precision`, `correct_abstention_rate`, `evidence_path_validity`, stored `operator_corrections`, and generated PIR list (`GET /incidents/{id}/pir`). |
