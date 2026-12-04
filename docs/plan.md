# CHA-BAGAN OPS AI — Comprehensive Engineering Plan (`plan.md`)

> **Planning Gate Document** (per `agent.md` Section 3, tailored to `problem.md` and `pset_final`).  
> **Scope:** Complete **Part I + Part II** build (**R1–R17**, Scenarios **A–R**, and **10 Part II variants**).  
> **LLM Stack:** Local **Ollama (`llama3.2:3b`)** → **OpenRouter** fallback → **Grok (xAI)** fallback → **Deterministic Rules** fallback (plus **`fault`** adapter for Scenario R).  
> **Voice Scope:** Excluded (`no voice` — 100% effort focused on core reliability, AI guardrails, HA/OTel engineering, and UI/UX craft).  
> **Status:** Spec suite authored for review — **no application code written yet.**

---

## 0. Companion Specification Suite

| Document | Purpose |
|---|---|
| [`CONTEXT.md`](CONTEXT.md) | Canonical domain glossary (`_Avoid_` aliases, zero implementation leaks) |
| [`prd.md`](prd.md) | Product Requirements Document: personas, RBAC, R1–R17 specs, UI states, acceptance criteria |
| [`architecture.md`](architecture.md) | C4 Context & Container diagrams, Hexagonal seams, 10 design patterns, R17 HA & LLM cascade topology |
| [`db.md`](db.md) | PostgreSQL DDL (+ SQLite unit parity), Event Sourcing + CQRS projections, Transactional Outbox, Idempotency |
| [`api-contract.md`](api-contract.md) | REST endpoints, §12 5-step validation order, exact `409` taxonomy, JSON payloads, SSE/polling |
| [`agent-guardrails-spec.md`](agent-guardrails-spec.md) | Bounded agent loop, `Ollama -> OpenRouter -> Grok -> Rules` cascade, typed tools, 5 code guardrails, R14 calibration |
| [`test-matrix.md`](test-matrix.md) | Verification matrix: AST boundary test, port contracts, A–R + 10 variants, chaos tests, multi-seed checks |
| [`docs/adr/`](docs/adr/) | 5 Architectural Decision Records (`0001`–`0005`) per `problem.md` §19 |

---

## 1. Critical Architectural Decisions Resolved Up Front

1. **Dedicated Team Repository:** Keep `/Users/bikashtalukder/pset_final` untouched as the upstream challenge kit. Initialize our clean team repo (e.g., `/Users/bikashtalukder/Downloads/cha-bagan-ops-ai`), copy `fixtures/`, `tools/`, `tests/`, `stack/`, `examples/`, and `starter/config/`, and build with meaningful incremental commits.
2. **Dual Readings (Section 17 Errata + Part I):** Support configurable evaluation mode (`corrected` default for Part II vs `part1_raw`) and configurable 5-minute window lookback (`clean_prior_history` -> `11.8x` vs `steady_state_projection` -> `142x`), displaying the assumption transparently. Surface **Canary Health** and **Shed Rate** alongside the user-visible SLI.
3. **Strict Hexagonal Seams + AST Gate:** `domain_core` imports **zero** frameworks, DB drivers, HTTP clients, LLM SDKs, telemetry clients, Git libs, or Kubernetes libs. Enforced from Hour 1 by an AST import boundary test that fails pytest/CI on violation.
4. **PostgreSQL for R17 HA + Separate Worker:** Running 2 FastAPI instances (`:8001`, `:8002`) behind `stack/lb/nginx.conf` (`:8080`) plus 1 independent worker requires concurrent multi-process transaction guarantees. PostgreSQL handles `SELECT ... FOR UPDATE SKIP LOCKED` outbox polling and atomic idempotency cleanly; an in-memory/SQLite `AuditStore` adapter runs fast unit/contract tests.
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
| **P0-1** | **Config-Driven Dual-Path SLO & Exclusion Engine (`R1`, `R8`)** | Computes `gateway-edge` SLI from both raw requests and metric counters with visible exclusions (`canary-route`, `mesh-local-rate-limit`, `retried-attempt`), counterfactuals, canary health, shed rate, 4-tier ANDed burn ladder, 72h counter resets, scrape gaps, latency SLI (`p99`), merchant `M-1007` SLI, `/v1/payments/payout` low-traffic guard, Occurrences vs Timeslices, and OpenSLO/Prometheus export. | Proves Decision 1 across A–E, N, `latency-queueing`; changing `99.9% -> 99%` recomputes live without re-ingest. | `domain_core/slo` + `MetricsQuery` + UI `SLOMonitor` | `tests/check_cases.py` exact parity + unit tests for 72h resets, gap alert, `M-1007`, payout guard, latency-before-503, live recompute. |
| **P0-2** | **OTel Collector Pipeline & Multi-Signal Correlator (`R7`, `R9`)** | Integrates `stack/` (OTel Collector, Prometheus, Loki, Tempo, Grafana); normalizes `http.status_code -> http.response.status_code` at ACL; joins via `trace_id`/`x-request-id`/exemplars/labels; handles orphan `CLIENT` spans; detects broken `traceparent`, split tail sampler, dropped exemplars, and 90s Collector outage in labelled degraded mode without double-counting. | Proves real observability plumbing with clickable PromQL/LogQL/TraceQL queries and explicit evidence-gap reporting. | `domain_core/correlate` + Live OTel Adapters + UI `EvidenceDrawer` | `replay_otlp.py --split` and `collector_outage.sh 90` exercises show degraded mode, zero duplicate counts, and working deep queries. |
| **P0-3** | **Mechanism Attribution, Variant Solver & Blast Radius (`R2`, `R3`, `R10`)** | Classifies `5xx`/`429` by `(response_flags, reporter)` across sidecar & waypoint; ingests 4 change sources (`git`, `gitops`, `k8s_audit`, `feature_flag`); ranks candidates by mechanism (not recency); disambiguates `fx-rates-service` vs `fx-rates-cache`; separates retry amplification (`3x`/`1.08x`); dedupes alert storms (`O`); abstains honestly (`P`, `stats-missing`). | Proves Decision 2 across A–E, I–P, and all 10 variants for any `--seed` without hardcoded IDs. | `domain_core/attribution` + `ChangeEvent` + UI `IncidentDetail` | Contract & acceptance tests pass on Scenarios A–Q + 10 variants with randomized `--seed` regeneration. |
| **P0-4** | **Bounded Agent Loop (`Ollama -> OpenRouter -> Grok -> Rules`) & 5 Code Guardrails (`R15`, `R16`)** | Explicit `Observe -> Plan -> Act -> Reflect` loop over typed allowlisted tools; step-by-step persisted trajectory; `L0–L3` autonomy controls; instant `L0` Kill Switch; 5 deterministic external guardrails blocking Scenario Q prompt injections & Scenario R `llm-faults.json` failures + loop budgets. | Demonstrates substantive non-chatbot AI with graceful multi-provider cascade, live config-only swap, and provable safety boundaries. | `domain_core/agent`, `guardrails` + `adapters/reasoning` + UI `TrajectoryPanel` | Tests replay `scenario-Q.json` and `llm-faults.json`, verify circuit-breaker cascade fallback (`Ollama -> OpenRouter -> Grok -> Rules`), and pass live swap test. |
| **P0-5** | **Safety Chain, GitOps PR Saga, Verification Split & Strict §12 API (`R4`, `R5`, `R6`, `R11`, `R12`)** | 8-guard Chain of Responsibility; compensable Git PR Saga (field-level YAML patch preserving `CHG-2207` on `gitops-revert-conflict`, recognizing `gitops-sync-window` deny window & `gitops-flux-slow` 10m drift); §9 State Machine separating `cause_removed` vs `symptom_resolved` (`M`); §12 validation order returning 4 distinct `409` codes and `200 action_replayed`. | Proves Decision 3 ("refuses when human or controller owns outcome"), safe idempotency, zero infinite loops (`H`, `M`), and human-only verified closure. | `domain_core/safety`, `lifecycle`, `saga` + `Remediation` + UI `SafetyDrawer` | Guard unit tests + Saga compensation test + API validation order tests (`400/422 -> 404 -> 200 replay -> 403/409`) + F/G/H/M + 3 GitOps variants. |
| **P0-6** | **HA API x2 + Worker + Outbox + Meta-OTel + R14 Calibration (`R13`, `R14`, `R17`)** | 2 FastAPI instances (`:8001`, `:8002`) behind nginx (`:8080`) with dependency-aware `/health` & `/ready`; separate worker polling PostgreSQL outbox; platform emits its own OTel telemetry + dead-man's switch + 3 14B alerts; Admin Telemetry & Security Feed; R14 calibration metrics, PIR export, and operator correction reuse. | Live chaos wow: kill `api-2` / worker / Collector / LLM mid-incident with zero lost/reapplied actions; prior human edit measurably alters future decision. | `api/`, `worker/`, `persistence`, `calibration` + UI `AdminConsole` | Chaos test suite + 3 14B alert firing/clearing checks + R14 correction-reuse test. |

### P1 — High-ROI Polish (If Time Permits After P0 Passes All Tests)

| # | Feature | Value & Judge Impact | Verification |
|---|---|---|---|
| **P1-1** | **14C Dual-Path Failover & Bounded Polling Meter** | Auto-failover from live Prometheus/Loki/Tempo to cached fixture/snapshot backup path + read-only fail-closed lock if `AuditStore` drops. | Integration test stops Prometheus mid-run & verifies failover banner + read-only safety lock. |
| **P1-2** | **Bangla / English Narrative Toggle & Downloadable PIR Bundle** | Optional Bangla operator summary/PIR export (per §1) + 1-click Markdown Post-Incident Review download. | Toggle switches UI/PIR copy cleanly without mutating canonical UTC records. |

### Explicitly Cut / Out-of-Scope
- Voice STT/TTS (`faster-whisper` / `Kokoro-82M`) — dropped per user instruction.
- Real Kubernetes/Istio/Argo CD cluster installation — simulated cluster + local Git repo PR + `stack/` meets all requirements (§3, §14).
- Production mTLS/PKI, multi-region deployment, custom ML model training, or freeform chat assistant over DB.

---

## 3. System Architecture & Stack Selection

- **Backend & Core:** Python `3.14` (`uv`), **FastAPI** (2 stateless instances `:8001`, `:8002` behind `stack/lb/nginx.conf` `:8080`), separate `worker` process, **Pydantic v2** at API/adapter seams only (`domain_core` uses stdlib `dataclasses`, `typing.Protocol`, `enum`, `datetime`, `decimal/math` — **zero third-party imports in `domain_core`**!).
- **Database:** **PostgreSQL 16** (Docker) via `psycopg` / SQLAlchemy Core in `adapters/persistence` (plus in-memory/SQLite `AuditStore` adapter for ultra-fast unit tests).
- **Observability Stack (`stack/`):** `otel/opentelemetry-collector-contrib:0.111.0`, `prom/prometheus:v2.54.1`, `grafana/loki:3.2.0`, `grafana/tempo:2.6.0`, `grafana/grafana:11.2.2`, `nginx:1.27.2-alpine`.
- **AI / Reasoning Adapters:**
  1. `OllamaAdapter` (`http://host.docker.internal:11434/api/chat`, `llama3.2:3b`, `temperature=0.0`, 12s timeout)
  2. `OpenRouterAdapter` (`https://openrouter.ai/api/v1/chat/completions`, configurable free/fast model via `OPENROUTER_API_KEY`, 15s timeout)
  3. `GrokAdapter` (`https://api.x.ai/v1/chat/completions`, configurable model via `XAI_API_KEY`, 15s timeout)
  4. `CascadeReasoningAdapter` (Circuit-breaker chain: `Ollama -> OpenRouter -> Grok -> DeterministicRulesAdapter`)
  5. `DeterministicRulesAdapter` (zero-dependency mechanism engine)
  6. `FaultReasoningAdapter` (replays `fixtures/agentic/llm-faults.json` for Scenario R)
- **Frontend:** **React 19 + Vite + TypeScript + Tailwind CSS + shadcn/Radix UI primitives + `@phosphor-icons/react` + Recharts**, running natively on macOS (`npm run dev` on `:5173`, proxying `/api` to nginx `:8080`).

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
| **H17–H21** | **Frontend React + Vite + TypeScript Console** | Full operator & admin console with all 11 UI states, `UTC+6` formatting, PromQL/LogQL/TraceQL evidence links, trajectory replay, and `What-If` SLO controls. **Gate:** `tsc && vite build` clean + Browser E2E pass on A, B, F, G, M, Q, R + 403/409 RBAC checks. |
| **H21–H23** | **Full Verification, Chaos Suite, Multi-Seed & P1 Polish** | Multi-seed `make_fixtures.py --seed 99` run, full pytest/vitest/E2E suite, optional 14C failover + PIR export polish, 14D evidence ledger in `README.md`. |
| **H23–H24** | **Code Freeze & 3-Minute Demo Rehearsal** | Clean git status, tag freeze commit hash, verify 1-command startup, rehearse 3-minute live demo + Q&A, submit Team Submission Form (`SUBMISSION.md`). |
