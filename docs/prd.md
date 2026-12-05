# Product Requirements Document (`prd.md`) — CHA-BAGAN OPS AI

**Product:** Agentic AI Incident Commander for Kolapata Pay Service Mesh  
**Track:** Agentic AI & Autonomous Systems (FinTech) · AI Builders Hackathon 2026 Grand Finale  
**Reference Sources:** Challenge statement (Sections 1–21, Appendices A–D; not included in this repository) & [`CONTEXT.md`](../CONTEXT.md)
**Timezone Standard:** Store canonical `UTC`; display all timestamps in Bangladesh Standard Time (`UTC+6`).

> **Implementation status:** This document captures product requirements, not a
> claim that every target capability is production-ready. The current implemented
> routes, runtime topology, model limitations, and verification suites are
> summarized in [`architecture.md`](architecture.md),
> [`ml-experiments.md`](ml-experiments.md), and [`test-matrix.md`](test-matrix.md).
> In particular, synthetic-trained ML is advisory-only; its scores are not measured
> production accuracy.

---

## 1. Product Vision & Core Distinctions

Kolapata Pay operates 22 microservices (8 challenge services in scope, 14 background) behind an Istio/Envoy service mesh synced by GitOps (`infra/mesh`, `infra/services`). When a mesh configuration mutation breaks calls between services, generic dashboards blame healthy callers (`payments-api` returning `503`), engineers restart healthy pods, and automated scripts risk reverting emergency mitigations or fighting a `self-heal` GitOps controller.

**CHA-BAGAN OPS AI** turns raw telemetry and four-source change streams into a **bounded, auditable incident lifecycle** (`Collect -> Observe -> Correlate -> Attribute -> Decide -> Remediate -> Verify -> Learn`) under explicit human control, anchored on three non-negotiable distinctions:
1. **Dashboard error rate $\neq$ user-visible error rate** (`canary`, `mesh local rate-limiter`, and `retries` must be transparently excluded and counted).
2. **Failing service $\neq$ broken component** (attribution must identify the exact `ControlPlaneObject`, `field`, `previous_value -> current_value`, `ChangeEvent`, or external dependency/replica — or honestly abstain).
3. **Automation that overrides humans or fights another controller is worse than no automation** (`human-recency < 30m`, `EMERGENCY-`, `self-heal` ownership, `sync-window`, `Flux` interval drift).

---

## 2. Primary Personas & RBAC Matrix

| Persona | Seeded Account | Role Token | Core Job-to-Be-Done | Allowed Mutations |
|---|---|---|---|---|
| **On-Call SRE** | `nadia.islam@kolapata.example` | `SRE_ONCALL` | Single-pane view of burning vs noisy SLOs, root attribution, safe ladder actions, and recovery verification at 02:05. | Trigger scenario/live evaluation, adjust sandbox SLO config (`What-If`), confirm/edit attributions, approve/execute L2 plans, resume `ESCALATED`, verify & **close** verified incidents. |
| **Platform Engineer** | `rakib.hasan@kolapata.example` | `PLATFORM_ENGINEER` | Exact mesh object/field diff + proof no GitOps controller contention exists. | Full mesh/GitOps Saga approvals (`open_revert_pr`, sync verification), edit autonomy levels (`L0–L3`), toggle **Kill Switch** (`-> L0`). |
| **Ledger Owner** | `farhana.akter@kolapata.example` | `SERVICE_OWNER` (`TEAM-LEDGER`) | Inspect linked metric/log/trace proof before accepting blame on `ledger-service`. | Confirm, reject, or correct attributions targeting `TEAM-LEDGER` services; blocked (`403`) from global incident closure or Kill Switch. |
| **Payments Owner** | `tanvir.ahmed@kolapata.example` | `SERVICE_OWNER` (`TEAM-PAYMENTS`) | Confirm caller vs upstream split; manage emergency exemptions for `payments-api`. | Confirm/correct attributions targeting `TEAM-PAYMENTS`; blocked (`403`) from closing non-owned services or platform admin actions. |
| **Engineering Manager** | `sabbir.r@kolapata.example` | `ENGINEERING_MANAGER` | Track 30-day error budget consumption, burn drivers, R14 calibration metrics, and Post-Incident Reviews. | Strictly **read-only** across incidents/actions/config (`403` on state changes/approvals). |
| **Platform Admin** | `ops-admin@kolapata.example` | `PLATFORM_ADMIN` | Operate the HA platform, monitor 14B alerts, swap adapters, inspect Q/R security guardrails. | Global access including Admin Telemetry Dashboard, config-only adapter swapping, fault injection runner, Kill Switch. |

*Note:* All 6 personas are seeded in DB/JWT. The UI exposes a **primary 2-role quick toggle** between **`SRE_ONCALL`** (`nadia.islam@kolapata.example` — full incident triage, L2 approval, verification & closure) and **`SERVICE_OWNER`** (`farhana.akter@kolapata.example`, `TEAM-LEDGER` — attribution review/correction only, visibly blocked with `403` on global closure or Kill Switch), plus a secondary full-persona switcher including `PLATFORM_ADMIN`, `PLATFORM_ENGINEER`, `TEAM-PAYMENTS`, and `ENGINEERING_MANAGER`.

### Proposed Extensions Integrated Cleanly (Shared Backend/DB, Zero Architecture Churn)
- **Operator / Observer Demo (`/demo`):** `SRE_ONCALL` submits bounded synthetic telemetry to the backend; the existing read-only `ENGINEERING_MANAGER` persona inspects the resulting incident and run history. The backend derives severity from observations; the form does not accept a user-selected severity.
- **Fault Injection / Simulation Interface (`/simulate`):** Controlled fault injector targeting any service or merchant (`100%` error rate, increased latency, service outage, transaction processing failures) with live `pending / stuck / failed` transaction counters. Every injected dataset/sample is strictly stamped **`[SIMULATED]`** (`telemetry_origin = "simulated"`) and isolated from live **`[MEASURED]`** (`telemetry_origin = "measured"`) production streams.
- **Operations Dashboard (`/ops`):** Real-time incident lifecycle, affected services & merchants, live `pending / stuck / failed / recovered` transaction trackers, latency/error/error-budget charts, attribution evidence, and agent decisions.
- **Remediation Impact Simulator (P1 Stretch):** Lightweight deterministic pre-approval estimator inside `domain_core/saga/` predicting latency delta, error budget recovery, affected services, recoverable transaction count, and controller/side-effect risks — strictly labelled **`[SIMULATED ESTIMATE]`** vs **`[MEASURED]`**.

---

## 3. Functional Requirements (`R1–R17`)

### Stage 1: Collect (`R7`)
- **FR-R7.1:** Ingest OTLP traces, OTLP logs, and Prometheus metrics via [`stack/docker-compose.yml`](../stack/docker-compose.yml) (`otel-collector`, `prometheus`, `loki`, `tempo`).
- **FR-R7.2:** Normalize legacy Envoy span attribute `http.status_code` into `http.response.status_code` via Anti-Corruption Layer (`otel-collector` `transform` processor + adapter boundary).
- **FR-R7.3:** Detect and surface injected pipeline faults:
  - Broken `traceparent` / missing `parentSpanId` (Scenario `I`)
  - Split tail sampler across collector replicas (`--split` producing partial traces)
  - Dropped exemplars (Prometheus without exemplar storage)
  - `90s` Collector outage (`collector_outage.sh 90`): stay online in labelled degraded mode, catch up on recovery with **zero double-counting** via immutable deterministic `obs_key` deduplication.

### Stage 2: Observe (`R1`, `R8`)
- **FR-R1.1 (Dual-Path SLI):** Compute `gateway-edge` SLI independently from both `request_observations` and `metric_series` / Prometheus counters.
- **FR-R1.2 (Configurable Exclusions + Counterfactuals):** Apply externalized config rules (`slo.yaml`) for `canary-route`, `mesh-local-rate-limit` (`429`/`RL`), and `retried-attempt` (`attempt_number > 1`). Show exact removed counts per rule AND what-if error rate/burn rate if each rule were disabled. Report **Canary Health** and **Shed Rate** separately (Errata #9).
- **FR-R1.3 (4-Tier Dual-Window Burn Ladder):** Evaluate `AND`-paired long and short windows (`14.4x @ 1h+5m`, `6x @ 6h+30m`, `3x @ 1d+2h`, `1x @ 3d+6h`). Support explicit lookback assumption config on 5m fixtures (`clean_prior_history` -> `11.8x` vs `steady_state_projection` -> `142x`, Errata #5). Show single-window rate beside dual-window decision.
- **FR-R1.4 (Live Recompute):** Changing `objective` (e.g., `0.999 -> 0.99`), `window_days`, `budgeting_method`, or exclusion toggles recomputes SLI, remaining 30d error budget, burn rate, and tier decisions from persisted data **without code edits or re-ingestion**.
- **FR-R8.1 (72h Time-Series Edge Cases):**
  - Handle cumulative counter resets (`resets(...)` / monotonic delta recovery at pod restart).
  - Detect the 2-minute scrape gap (`null` samples) and fire a **No-Data alert** without falsely burning budget.
  - Compute **p99 Latency SLI** (`istio_request_duration_milliseconds_bucket`) to catch gray failures (Scenario `N`) and early queueing before 503 onset (`latency-queueing`).
  - Compute **per-merchant SLI** catching merchant `M-1007` at `100%` error inside a healthy global aggregate.
  - Apply **low-traffic guard** on `/v1/payments/payout` (1 failure on minimal volume must not page `SEV-1`).
  - Support **Occurrences vs Timeslices** budgeting switch and **OpenSLO / Prometheus rule YAML export**.
- **FR-R1.5 (Off-Edge Isolation):** `settlement-service`, `notification-service`, and `fx-rates-cache` report internal metrics only and never charge the `gateway-edge` error budget.

### Stage 3: Correlate (`R9`)
- **FR-R9.1:** Retrieve evidence dynamically through `MetricsQuery`, `LogQuery`, and `TraceQuery` ports (`PromQL`, `LogQL`, `TraceQL` when live; fixture query engine when offline).
- **FR-R9.2:** Join signals across `trace_id`, `x-request-id`, exemplars, and normalized labels (`Service_Name` vs `service.name`, `http.status_code` vs `http.response.status_code`).
- **FR-R9.3:** Bound platform query fan-out (rate/concurrency budget per incident analysis).
- **FR-R9.4:** Use **orphan `CLIENT` spans** (missing upstream `SERVER` span) as positive proof of caller-side sidecar rejection (`UO`/`UH`); report failed joins or missing signals explicitly as **evidence gaps**, never as proof that nothing is wrong.

### Stage 4: Attribute (`R2`, `R3`, `R10`)
- **FR-R2.1 (Structured Attribution):** Output `object_kind`, `object_name`, `field`, `previous_value`, `current_value`, `ChangeEvent` (`commit_sha` / audit ID / flag event with separate `committed_at`, `merged_at`, `synced_at`), concrete links to `>=1` metric + `>=1` log + `>=1` trace (when available), and `>=1` ruled-out alternative.
- **FR-R10.1 (Failure Mode Taxonomy):** Classify every `5xx`/`429` by `(response_flags, reporter)`:
  - `UO` + `source`/`waypoint` -> `upstream_rq_pending_overflow` / `upstream_cx_overflow` / `upstream_rq_active_overflow` (HTTP/2)
  - `UH` + `source` -> `outlier_detection` host ejection (distinguish `outlier-partial` 3/8 latency vs `outlier-full` 8/8 `503 UH`)
  - `UT` -> `504` deadline exceeded
  - `UC` -> connection termination / crashed pod (`E`: 1 of 6 replicas)
  - `RL` (`429`) -> mesh local rate limit
  - `URX` -> retry exhaustion
  - `-` at **both** `source` and `destination` + `SERVER` span error -> genuine upstream/DB failure (`L`, `I`, `K`), exonerating mesh config.
- **FR-R10.2 (4-Source Change Correlation & Mechanism Ranking):** Ingest `git`, `gitops`, `k8s_audit`, and `feature_flag`; list every source searched; rank candidates **by mechanism, not recency** (`J`: 3h old limit vs 5m innocent commit; `I`: app deploy vs pool limit; `K`: flagd + ConfigMap patch outside Git; `authorship-ambiguity`: bot vs squash-merge vs unsigned vs `kubectl edit` audit event). Tie emergency status to valid `EMERGENCY-` prefix and/or `change_record` ID.
- **FR-R2.2 (Abstention):** If signals are absent/rewritten (`P` blind spot, `stats-missing` trimmed metrics) or ambiguous, decline automatic attribution (`NEEDS_REVIEW` / `UNATTRIBUTED`), explicitly list missing evidence, and request human review. Never coerce unknown IDs or guess `fx-rates-cache` for `fx-rates-service`.
- **FR-R3.1 (Blast Radius, Retry Split & Severity):** Measure affected services, routes, pods, and merchants; compute internal error rate vs user-visible error rate and retry amplification (`3x` Part I / `1.08x` Part II); assign `SEV-1` (page burn), `SEV-2` (subset: canary, 1 pod `E`, gray routes `N`, internal), `SEV-3` (config anomaly, zero user impact), or `UNATTRIBUTED`. Deduplicate alert storms (`O`: 15 services alerting -> 1 root incident).

### Stage 5 & 6: Decide, Safety Chain & Remediate (`R4`, `R5`, `R11`)
- **FR-R4.1 (Ordered Recovery Ladder):** Propose ordered actions from `[retry_with_backoff, refresh, circuit_break, fall_back, roll_back, quarantine, escalate]`, each carrying `idempotency_class`, `reversibility`, and `blast_radius`. Never propose "restart failing caller service" as first step.
- **FR-R4.2 (8-Guard Safety Chain):** Evaluate sequentially: `human_recency (<30m)` -> `emergency_record (^EMERGENCY- / CHG-*)` -> `self_heal_ownership` -> `sync_window` -> `idempotency` -> `blast_radius` -> `autonomy_level (L0-L3)` -> `approval`. Each refusal names the blocking guard and preserves prior state (`409`).
- **FR-R11.1 (GitOps Saga & Controller Nuances):**
  - Execute Git remediations via compensable Saga (`safety_gate -> open_revert_pr -> approval & CI -> sync_confirmed -> verify`).
  - Handle `gitops-revert-conflict`: emit a targeted **field-level YAML patch** (`maxConnections: 20 -> 200`) rather than a destructive `git revert` that would undo `EMERGENCY-1142` (`CHG-2207`).
  - Handle `gitops-sync-window`: recognize active `deny` sync windows so non-contending paths aren't falsely refused.
  - Handle `gitops-flux-slow`: recognize Flux `interval` (10m) and predict/guard against delayed silent reconciliation reversion.
- **FR-R5.1 (Idempotency & Audit):** Enforce `idempotency_key` before state transitions; duplicate submissions return `200` with original outcome and write `action_replayed`. Persist full §9 audit trail (`13` core + security/guardrail event types).

### Stage 7: Verify & Close (`R6`, `R12`)
- **FR-R12.1 (Split Verification):** Track `cause_removed` separately from `symptom_resolved` using the R8 evaluator over a configurable hold period. Detect Scenario `M` (`cause_removed=True, symptom_resolved=False` metastable retry storm) and propose a held load-shedding step rather than looping.
- **FR-R6.1 (No Infinite Loops & Self-Survival):** Failed remediations (`H`) escalate (`ESCALATED`) with full evidence bundle rather than looping. Platform API/UI/history remain readable even when monitored service is 100% down.
- **FR-R6.2 (Human-Only Closure):** `RESOLVED` reachable **only** from `VERIFYING` with a recorded `recovery_verified` event and closure record stating total `error_budget_consumed`.

### Stage 8 & Cross-Cutting: Agent Loop, Guardrails, HA & Learn (`R13–R17`)
- **FR-R15.1:** Bounded `Observe -> Plan -> Act -> Reflect` loop operating exclusively via allowlisted typed tools, recording complete `agent_trajectories`, supporting `L0–L3` levels, approval timeout -> `ESCALATED` (never auto-approve), and instant `L0` **Kill Switch**.
- **FR-R16.1:** Enforce all **5 Guardrail Layers (`Input`, `Tool`, `Output`, `Policy`, `Budget`)** in code outside the model across `Ollama -> OpenRouter -> Grok -> Rules` and `Fault` adapters (`Q` and `R`).
- **FR-R17.1:** Serve API via **2+ instances** behind nginx (`:8080`) with dependency-aware `/health` & `/ready`, separate `worker`, and shared PostgreSQL Outbox + Idempotency store.
- **FR-R13.1:** Emit platform self-OTel telemetry, run internal SLO + dead-man's switch, fire/clear the 3 14B alerts, and enter labelled degraded mode when Collector/Prometheus/Loki/Tempo/LLM fails.
- **FR-R14.1:** Record operator-reviewed attribution correctness, abstention correctness, and evidence-reference validity; report calibration rates only from explicit labels (show “Not reviewed” when no labels exist); generate a PIR; and apply a bounded, interpretable logistic ranker trained only from saved attribution corrections to later matching decisions. Synthetic fixtures are test data, never assumed ground truth.

---

## 4. Non-Functional Requirements & UI States

- **Strict Hexagonal Isolation:** Zero infra imports in `domain_core` (CI-enforced AST test).
- **Reproducibility & Speed:** Deterministic per `--seed`; zero N+1 SQL queries; paginated event/log feeds; `AbortController` + >2.5s slow-request indicator + cancel action; debounced (`300ms`) filters.
- **All 11 Mandatory UI States (`agent.md` §4.F.1):** Empty state, skeleton loading, retryable error banner, offline banner with cached read mode, slow-network (>2.5s) cancel, no-search-results reset, `403` role-denied view, `401` session-expired re-auth modal preserving edits, inline form validation, toast + inline success checkmarks, degraded dependency banner + 404 route.

---

## 5. Acceptance Matrix Summary

- **Baseline Scenarios:** `A` through `H` (both Part I raw and Section 17 `corrected/` readings).
- **Advanced Scenarios:** `I` through `Q` + Scenario `R` (`fixtures/agentic/llm-faults.json`).
- **Part II Variants (All 10):** `latency-queueing`, `stats-missing`, `http2`, `ambient-waypoint`, `outlier-partial`, `outlier-full`, `gitops-revert-conflict`, `gitops-sync-window`, `gitops-flux-slow`, `authorship-ambiguity`.
- **Architecture & Chaos Verification:** AST boundary gate, per-port contracts, live config-only adapter swap, `api-2` kill mid-incident, worker kill mid-outbox, 90s Collector outage, and LLM outage cascade failover (`Ollama -> OpenRouter -> Grok -> Rules`).
