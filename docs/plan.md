# CHA-BAGAN OPS AI — Comprehensive Engineering Plan (`plan.md`)

> **Historical planning baseline** for the CHA-BAGAN OPS AI requirements. References below to the challenge kit are preserved as planning history, not runtime paths.
> **Scope:** Complete **Part I + Part II** build (**R1–R17**, Scenarios **A–R**, and **10 Part II variants**).  
> **LLM Stack:** Local **Ollama (`llama3.2:3b`)** → **OpenRouter** fallback → **Grok (xAI)** fallback → **Deterministic Rules** fallback (plus **`fault`** adapter for Scenario R).  
> **Voice Scope:** Excluded (`no voice` — 100% effort focused on core reliability, AI guardrails, HA/OTel engineering, and UI/UX craft).  
> **Status:** Historical time-boxed planning baseline. Application code and the
> current runtime are implemented; this file is not a completion report. Use
> [`architecture.md`](architecture.md), [`test-matrix.md`](test-matrix.md), and
> [`ml-experiments.md`](ml-experiments.md) for the as-built system and verified
> limitations.

---

## 0. Companion Specification Suite

| Document | Purpose |
|---|---|
| [`CONTEXT.md`](../CONTEXT.md) | Canonical domain glossary (`_Avoid_` aliases, zero implementation leaks) |
| [`prd.md`](prd.md) | Product Requirements Document: personas, RBAC, R1–R17 specs, UI states, acceptance criteria |
| [`architecture.md`](architecture.md) | As-built route map, Hexagonal boundaries, R17 HA topology, R14 feedback, and experimental ML data flow |
| [`db.md`](db.md) | PostgreSQL DDL, in-memory test store, Event Sourcing/CQRS data, Transactional Outbox, Idempotency |
| [`api-contract.md`](api-contract.md) | REST endpoints, §12 5-step validation order, exact `409` taxonomy, JSON payloads, SSE/polling |
| [`agent-guardrails-spec.md`](agent-guardrails-spec.md) | Bounded analysis, provider cascade, deterministic guardrails, and R14 calibration |
| [`test-matrix.md`](test-matrix.md) | Current test-file map and scenario expectations |
| [`adr/`](adr/) | Architectural Decision Records (`0001`–`0006`) |

---

## 1. Critical Architectural Decisions Resolved Up Front

1. **Dedicated Team Repository:** Keep the upstream challenge kit separate from the application repository. The fixture, test, stack, and starter files used by this project are stored in the repository itself; this is a record of the original planning decision.
2. **Dual Readings (Section 17 Errata + Part I):** Support configurable evaluation mode (`corrected` default for Part II vs `part1_raw`) and configurable 5-minute window lookback (`clean_prior_history` -> `11.8x` vs `steady_state_projection` -> `142x`), displaying the assumption transparently. Surface **Canary Health** and **Shed Rate** alongside the user-visible SLI.
3. **Strict Hexagonal Seams + AST Gate:** `domain_core` imports **zero** frameworks, DB drivers, HTTP clients, LLM SDKs, telemetry clients, Git libs, or Kubernetes libs. Enforced from Hour 1 by an AST import boundary test that fails pytest/CI on violation.
4. **PostgreSQL for R17 HA + Separate Worker:** Running two FastAPI instances (`:8001`, `:8002`) behind nginx (`:8080`) plus a worker requires concurrent multi-process transaction guarantees. PostgreSQL handles outbox polling and idempotency; an in-memory `AuditStore` is used by isolated tests.
5. **Multi-Tier Resilient LLM Cascade + External Guardrails:**
   - **Cascade Order:** `Ollama (local llama3.2:3b, $0)` → `OpenRouter (free/configured model)` → `Grok / xAI API` → `Deterministic Rules`.
   - Each remote/local LLM tier runs behind a **Circuit Breaker + Timeout + Bulkhead**, and `Reasoning` supports config-only live swapping (`cascade | ollama | openrouter | grok | rules | fault`).
   - All **5 Guardrail Layers (`Input`, `Tool`, `Output`, `Policy`, `Budget`)** execute in deterministic Python code outside the model.
6. **Verified Local Environment:** `Python 3.14.2`, `uv`, `Node v24.15.0`, `Docker 29.10.1`, `ollama` with `llama3.2:3b` ready, `gh`, `git`.

---

## 2. Winning Feature Shortlist

### P0 — Core Differentiators (Must-Win, R1–R17)

| # | Feature | User / Admin Value | Judge Impact | Owner | Verification Criteria |
|---|---|---|---|---|---|
| **P0-1** | **Config-Driven Dual-Path SLO & Exclusion Engine (`R1`, `R8`)** | Computes `gateway-edge` SLI from both raw requests and metric counters with visible exclusions (`canary-route`, `mesh-local-rate-limit`, `retried-attempt`), counterfactuals, canary health, shed rate, 4-tier ANDed burn ladder, 72h counter resets, scrape gaps, latency SLI (`p99`), merchant `M-1007` SLI, `/v1/payments/payout` low-traffic guard, Occurrences vs Timeslices, and OpenSLO/Prometheus export. | Proves Decision 1 across A–E, N, `latency-queueing`; changing `99.9% -> 99%` recomputes live without re-ingest. | `src/domain_core/slo.py` + telemetry ports + UI | Current tests: `tests/unit/test_slo_engine.py`, `tests/unit/test_observe_correlate_all_scenarios.py`. |
| **P0-2** | **OTel Collector Pipeline & Multi-Signal Correlator (`R7`, `R9`)** | Integrates the optional OTel/Prometheus/Loki/Tempo stack; normalizes and joins metrics, logs, traces and changes; surfaces evidence gaps. | Supports fixture and selected live telemetry paths. | `src/domain_core/observe_correlate.py`, `src/domain_core/correlate.py`, and `src/adapters/telemetry/` | Current tests: `tests/unit/test_correlate.py`, `tests/api/test_observe_correlate_api.py`, and `tests/contracts/test_telemetry_adapters.py`. |
| **P0-3** | **Mechanism Attribution, Variant Solver & Blast Radius (`R2`, `R3`, `R10`)** | Classifies failure signals, considers the available four-source change stream, ranks evidence-backed candidates, and abstains when evidence is insufficient. | Intended to preserve mechanism over recency and expose decoys/evidence gaps. | `src/domain_core/attribution.py` and `web/src/components/ReasoningAndAttributionPanel.tsx` | Current coverage is in `tests/unit/test_attribution.py`, `tests/unit/test_observe_correlate_all_scenarios.py`, and API tests. |
| **P0-4** | **Bounded Incident Analysis, Provider Cascade & Guardrails (`R15`, `R16`)** | Produces a structured six-phase analysis trace; deterministic guardrails and safety controls remain outside the model; provider cascade is configurable. | A proposal is not an approval or execution. | `src/domain_core/agent_pipeline.py`, `src/domain_core/guardrails.py`, `src/adapters/reasoning/providers.py` | Current coverage is in `tests/unit/test_agent_pipeline.py`, `tests/unit/test_safety_and_guardrails.py`, and `tests/contracts/test_reasoning_cascade.py`. |
| **P0-5** | **Safety Chain, Remediation, Verification & Action Idempotency** | Applies the configured safety chain, separates cause removal from symptom recovery, and checks action idempotency before action authorization/state checks. | Safe action behavior is exercised through the API and UI. | `src/domain_core/safety.py`, `src/domain_core/saga.py`, `src/domain_core/lifecycle.py`, `src/api/main.py` | Current coverage is in `tests/unit/test_safety_and_guardrails.py`, `tests/unit/test_lifecycle_and_saga.py`, and `tests/api/test_lifecycle_validation_and_rbac.py`. |
| **P0-6** | **HA API, Worker, Audit, R14 Learning & ML Advisory** | Two API replicas and worker share PostgreSQL; R14 stores explicit feedback/corrections; experimental ML uses synthetic artifacts and remains advisory-only. | Shared state and learning behavior have targeted tests; production readiness is not implied. | `src/api/`, `src/worker/`, `src/adapters/persistence/`, `src/adapters/ml/`, `src/domain_core/calibration.py`, `src/domain_core/learning.py` | Current coverage includes `tests/api/test_admin_calibration_and_pir.py`, `tests/api/test_demo_ingest_api.py`, `tests/api/test_ml_api.py`, `tests/unit/test_learning.py`, and `tests/unit/test_ml_adapters.py`. |

### P1 — High-ROI Polish (If Time Permits After P0 Passes All Tests)

| # | Feature | Value & Judge Impact | Verification |
|---|---|---|---|
| **P1-1** | **14C Dual-Path Failover & Bounded Polling Meter** | Auto-failover from live Prometheus/Loki/Tempo to cached fixture/snapshot backup path + read-only fail-closed lock if `AuditStore` drops. | Integration test stops Prometheus mid-run & verifies failover banner + read-only safety lock. |
| **P1-2** | **Bangla / English Narrative Toggle & Downloadable PIR Bundle** | Optional Bangla operator summary/PIR export (per §1) + 1-click Markdown Post-Incident Review download. | Toggle switches UI/PIR copy cleanly without mutating canonical UTC records. |

### Explicitly Cut / Out-of-Scope
- Voice STT/TTS (`faster-whisper` / `Kokoro-82M`) — dropped per user instruction.
- Real Kubernetes/Istio/Argo CD cluster installation — simulated cluster + local Git repo PR + `stack/` meets all requirements (§3, §14).
- Production mTLS/PKI, multi-region deployment, production-validated ML, or freeform chat assistant over DB. Synthetic-trained experimental models were added separately; see [`ml-experiments.md`](ml-experiments.md).

---

## 3. System Architecture & Stack Selection

- **Backend & Core (as built):** Python `>=3.12,<3.15` (`uv`), **FastAPI** API replicas on `:8001`/`:8002`, nginx on `:8080`, and a separate worker. Pydantic is used at the API boundary; `src/domain_core/` and `src/ports/` are checked by the architecture test.
- **Database:** **PostgreSQL 16** (Docker) via `psycopg` in `src/adapters/persistence`; isolated tests use the in-memory `AuditStore` adapter (not SQLite or SQLAlchemy).
- **Observability Stack (`stack/`):** `otel/opentelemetry-collector-contrib:0.111.0`, `prom/prometheus:v2.54.1`, `grafana/loki:3.2.0`, `grafana/tempo:2.6.0`, `grafana/grafana:11.2.2`, `nginx:1.27.2-alpine`.
- **AI / Reasoning Adapters:**
  1. `OllamaAdapter` (`http://host.docker.internal:11434/api/chat`, `llama3.2:3b`, `temperature=0.0`, 12s timeout)
  2. `OpenRouterAdapter` (`https://openrouter.ai/api/v1/chat/completions`, configurable free/fast model via `OPENROUTER_API_KEY`, 15s timeout)
  3. `GrokAdapter` (`https://api.x.ai/v1/chat/completions`, configurable model via `XAI_API_KEY`, 15s timeout)
  4. `CascadeReasoningAdapter` (Circuit-breaker chain: `Ollama -> OpenRouter -> Grok -> DeterministicRulesAdapter`)
  5. `DeterministicRulesAdapter` (zero-dependency mechanism engine)
  6. `FaultReasoningAdapter` (replays `fixtures/agentic/llm-faults.json` for Scenario R)
- **Frontend (as built):** **Next.js 16 App Router + React 19 + TypeScript + Tailwind CSS**, with the application pages under `web/src/app/`. Docker Compose publishes the web app on `:3000` by default; the Next.js server rewrites API calls to nginx (`:8080`) in the container deployment.

---

## 4. Database Schema & Role-Scoped Data Flow (Summary — Full DDL in [`db.md`](db.md))

- **Append-Only Event Sourcing (`incident_events`) + Transactional Outbox (`outbox_messages`) + Idempotency (`idempotency_records`)** inside single ACID transactions.
- **CQRS Read Projections:** `incidents`, `remediation_plans`, `agent_trajectories`, `slo_snapshots`, `operator_corrections`, `platform_alerts`.
- **Immutable Deduplicated Telemetry:** `raw_requests`, `raw_metrics`, `raw_logs`, `raw_traces`, `change_events` keyed by unique deterministic `obs_key` to prevent duplicate ingestion on Collector outage recovery.
- **UTC Storage / BST Display:** All DB timestamps `TIMESTAMPTZ` in UTC; UI renders `UTC+6` (`Asia/Dhaka`).

---

## 5. Auth & Isolation Plan (6 Seeded Personas + JWT)

| Persona | Email | Role | Team / Scope | Enforcement |
|---|---|---|---|---|
| On-Call SRE | `nadia.islam@kolapata.example` | `SRE_ONCALL` | All edge services | Triage, edit sandbox SLO config, approve L2, verify, close verified incidents |
| Platform Engineer | `rakib.hasan@kolapata.example` | `PLATFORM_ENGINEER` | `TEAM-PLATFORM` | Mesh/GitOps review, approve Git PR merges, autonomy & Kill Switch control |
| Ledger Service Owner | `farhana.akter@kolapata.example` | `SERVICE_OWNER` | `TEAM-LEDGER` | Confirm/correct attributions for `ledger-service` (`403` on global closure/kill switch) |
| Payments Service Owner | `tanvir.ahmed@kolapata.example` | `SERVICE_OWNER` | `TEAM-PAYMENTS` | Confirm/correct attributions for `payments-api`, approve emergency exemptions |
| Engineering Manager | `sabbir.r@kolapata.example` | `ENGINEERING_MANAGER` | Read + Budgets/PIR | View 30d error budgets, calibration, PIRs (`403` on mutations/approvals) |
| Platform Admin | `ops-admin@kolapata.example` | `PLATFORM_ADMIN` | Global System | Adapter swap controls, fault runner, Admin Telemetry & Security Dashboard, Kill Switch |

- **Real HS256 JWT + 1-Click Persona Switcher:** `principal` derived strictly from verified JWT (`401` expiry modal preserves unsaved form edits; `403` returns `{error, message, detail}` naming required role).

---

## 6. Admin Telemetry & Observability Plan (Summary — Full Spec in [`architecture.md`](architecture.md) & [`api-contract.md`](api-contract.md))

- Both API instances (`:8001`, `:8002`) + worker expose `/metrics` (Prometheus) and emit OTel spans (`stage`, `tool_call`, `llm_call`, `outbox_dispatch`) + structured logs.
- **3 Mandatory 14B Alerts (Firing & Clearing):** (1) Service SLO Burn Breach, (2) Worker Stall / Queue Backlog (`>15s` heartbeat lapse or `>30s` queue age), (3) GitOps Self-Heal Contention. Plus Worker Dead-Man's Switch.
- **Admin Dashboard:** Live node health (`api-1`, `api-2`, `nginx`, `worker`), per-endpoint `latest / avg / p95` latency, LLM cascade circuit-breaker status (`Ollama / OpenRouter / Grok / Rules`), and **Security/Anomaly Feed** (Scenario Q injections, Scenario R guardrail blocks, `403`/`409` bursts).

---

## 7. AI Agent & Calibration Plan (Summary — Full Spec in [`agent-guardrails-spec.md`](agent-guardrails-spec.md))

- **4 Load-Bearing AI Tasks:** Proxy log semantic mapping -> Diff/commit intent reasoning -> Trace-to-owner graph correlation -> Calibrated operator causal narrative (no fabricated probability `%`).
- **Cascade + Circuit Breaker:** `Ollama (llama3.2:3b)` -> `OpenRouter` -> `Grok` -> `Deterministic Rules`, with config-only adapter swapping (`cascade`, `ollama`, `openrouter`, `grok`, `rules`, `fault`).
- **5 External Code Guardrails (`R16`):** Input sanitization & injection logging -> Allowlisted typed tools -> Output JSON schema & store evidence-ID verification -> Policy Safety Chain & autonomy lock -> Per-incident & per-hour Budget + identical-plan loop breaker.
- **R14 Learning:** Tracks `attribution_precision`, `correct_abstention_rate`, `evidence_path_validity`, builds Markdown/JSON PIRs, and feeds stored `operator_corrections` into subsequent agent runs.

---

## 8. UI/UX & Frontend Plan (Summary — Full Spec in [`prd.md`](prd.md))

- **Aesthetic:** Precision FinTech SRE Telemetry Console ("Sylhet Tea-Estate Slate & Emerald"): light/dark modes, deep emerald primary (`#0F766E`), amber holds (`#D97706`), vermilion SEV-1 alerts (`#DC2626`), `Plus Jakarta Sans` + `IBM Plex Sans` + `JetBrains Mono` (`tabular-nums`), Phosphor vector icons.
- **Surfaces:** (1) Edge SLO & Scenario Console (`What-If` objective/exclusion controls, 72h sparklines, Canary/Shed/Amplification telemetry); (2) Incident Commander Workspace (8-stage stepper, Processing vs Decision state badges, Attribution & Evidence Query Drawer, Safety Gate & GitOps Saga Drawer, Step-by-Step Trajectory & Guardrail Inspector); (3) Admin Telemetry, Calibration & Security Console.
- **All 11 Mandatory UI States (`agent.md` §4.F.1)** + **Localhost Speed Rules (`agent.md` §4.G.1)**: Skeletons, `AbortController` (>2.5s slow-network banner + cancel), offline `localStorage` fallback cache, `401` session re-auth preserving unsaved edits, `403` role-denied view, virtualized log/trajectory feeds.

---

## 9. 24-Hour Time-Boxed Execution Roadmap

| Window | Milestone | Concrete Verification Gate |
|---|---|---|
| **H0–H2** | **Repo Bootstrap, `domain_core` Boundary & ADRs** | Team repo initialized with `uv`, Postgres + `stack/` compose, AST architecture boundary test passing, 5 ADRs & C4 diagrams committed. |
| **H2–H6** | **Vertical Slice 1: `Observe` + `Correlate` (`R1`, `R7`, `R8`, `R9`)** | Dual-path SLO engine, exclusions, counterfactuals, 4-tier ladder, 72h counter resets/gaps/`M-1007`/`payout`/latency SLI, OpenSLO export, OTel/Prom/Loki/Tempo adapters. **Gate:** `check_cases.py` + unit tests pass on A–E, N, `latency-queueing`, `stats-missing`. |
| **H6–H10** | **Vertical Slice 2: `Attribute` + `Safety Chain` + `GitOps Saga` (`R2–R5`, `R10–R12`)** | `(response_flags, reporter)` classifier, 4-source change stream, blast radius, §9 State Machine, 8-guard Safety Chain, field-level Git PR Saga + compensations, `cause_removed` vs `symptom_resolved`, §12 validation order. **Gate:** Acceptance & contract tests green across A–P + all 10 variants + replay idempotency. |
| **H10–H14** | **Vertical Slice 3: `Bounded Agent` + `Ollama/OpenRouter/Grok Cascade` + `5 Guardrails` + `R14`** | `Observe->Plan->Act->Reflect` loop, allowlisted tools, `Ollama -> OpenRouter -> Grok -> Rules` cascade + `fault` adapter, 5 external code guardrails, Kill Switch, trajectories, R14 calibration & correction reuse. **Gate:** Scenarios Q & R (`llm-faults.json`) + live config-only adapter swap green. |
| **H14–H17** | **Vertical Slice 4: `HA x2` + `Worker` + `Outbox` + `Meta-OTel` (`R13`, `R17`)** | Postgres Event/Outbox/Idempotency store, separate `worker`, `api-1` (`:8001`) + `api-2` (`:8002`) behind nginx (`:8080`), 6 JWT personas, self-OTel spans/metrics, 3 14B alerts, dead-man's switch. **Gate:** Kill `api-2`, worker, Collector, Ollama mid-incident -> zero lost/reapplied actions, alerts fire & clear. |
| **H17–H21** | **Frontend Next.js + React + TypeScript Console** | Operator, Observer, Fault Lab, and Admin workspaces with `UTC+6` formatting, evidence views, agent trace, and `What-If` SLO controls. **Gate:** `npm run lint && npm run build` plus rendered workflow checks. |
| **H21–H23** | **Full Verification, Chaos Suite, Multi-Seed & P1 Polish** | Multi-seed `make_fixtures.py --seed 99` run, full pytest/vitest/E2E suite, optional 14C failover + PIR export polish, 14D evidence ledger in `README.md`. |
| **H23–H24** | **Code Freeze & 3-Minute Demo Rehearsal** | Clean git status, tag freeze commit hash, verify 1-command startup, rehearse 3-minute live demo + Q&A, submit Team Submission Form (`SUBMISSION.md`). |
