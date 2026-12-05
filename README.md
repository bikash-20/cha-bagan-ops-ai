# CHA-BAGAN OPS AI

## Repository skills

This repository includes the **`cha-bagan-incident`** project skill at
[`.github/skills/cha-bagan-incident/SKILL.md`](.github/skills/cha-bagan-incident/SKILL.md).
It is the implementation guide for incident diagnosis, agent-pipeline changes,
operator-safe remediation, plain-language UI copy, and required verification.

**Bounded Agentic AI Incident Commander for the Kolapata Pay Service Mesh (`R1–R17` · Scenarios `A–R` · 10 Part II Variants)**

> **Judge & Operator Quick Links:** [**Frontend Study Guide (PDF)**](docs/frontend-user-guide.pdf) · [**`USER_GUIDE.md` — Dashboard Walkthrough & Operations Guide**](USER_GUIDE.md) · [**`SWAGGER.md` — FastAPI Interactive API Guide**](SWAGGER.md) · [**`TEST.md` — Verification & Safe End-to-End Guide**](TEST.md) · [**`CONTEXT.md` — Domain Glossary**](CONTEXT.md) · [**`docs/architecture.md`**](docs/architecture.md) · [**`docs/api-contract.md`**](docs/api-contract.md) · [**`docs/agent-guardrails-spec.md`**](docs/agent-guardrails-spec.md) · [**`docs/ml-experiments.md` — Synthetic Model and Redis Details**](docs/ml-experiments.md)

---

## 1. Problem Statement & Core Engineering Invariants

Modern financial service meshes (Istio/Envoy synced by ArgoCD/Flux) fail in ways that defeat naive monitoring and unconstrained LLM agents. When an upstream connection pool limit (`DestinationRule/ledger-service maxConnections: 200 -> 20`) or database pool saturates, caller sidecars (`payments-api`) emit `503 UO` bursts amplified by retries. Generic dashboards blame healthy callers, operators restart healthy pods, and naive automation either reverts a human's active `EMERGENCY-*` mitigation or enters an infinite revert war with a `self-heal` GitOps controller.

**CHA-BAGAN OPS AI** solves this end-to-end across an 8-stage auditable lifecycle (`Collect -> Observe -> Correlate -> Attribute -> Safety Gate -> Remediate -> Verify -> Learn`), anchored on three non-negotiable engineering invariants:

1. **Dashboard Error Rate $\neq$ User-Visible Error Rate (`R1`, `R8`):** Independently computes `gateway-edge` SLIs across both raw request streams and 72h Prometheus counter series, transparently excluding `canary-route`, `mesh-local-rate-limit` (`429`/`RL`), and `retried-attempt` (`attempt > 1`) while reporting exact counterfactual *what-if* burn rates, Canary Health, Shed Rate, monotonic counter resets, scrape gaps, and per-merchant breaches (`M-1007`).
2. **Failing Caller $\neq$ Broken Component (`R2`, `R3`, `R9`, `R10`):** Joins metrics, Envoy access logs, and distributed traces (using orphan `CLIENT` spans as positive proof of caller-sidecar pool rejection) against a 4-source change stream (`git`, `gitops`, `k8s_audit`, `feature_flag`), ranking candidates by **causal mechanism rather than recency** — or abstaining honestly (`NEEDS_REVIEW` / `UNATTRIBUTED`) when evidence is missing or rewritten.
3. **Prompts Are Never Guardrails; Automation Never Fights Humans or Controllers (`R4–R6`, `R11–R17`):** Provider output is treated as untrusted input and checked by deterministic guardrails. Proposed actions still pass role, approval, kill-switch, and safety-chain checks; Git-based remediation is an explicit adapter choice.

Experimental ML predictions are visibly separate from the evidence-backed decision:
the currently selected root-cause candidate ranker is XGBoost (benchmarked against
Random Forest), and the 15-minute failure predictor also uses XGBoost with
operator-entered metrics. Both are trained on synthetic data, advisory-only, and
never initiate remediation. See
[`docs/ml-experiments.md`](docs/ml-experiments.md).

---

## 2. End-to-End System Architecture

The diagram below shows the current web workspaces, the high-availability API tier,
the hexagonal domain core, swappable adapters, PostgreSQL, optional Redis prediction
caching, and the worker:

```mermaid
flowchart TB
    subgraph UX["Next.js 16 + React 19 Operator Console (:3000)"]
        OpsUI["Operations Workbench (/ops)<br/>Guided Next-Step Bar · 8-Stage Stepper<br/>Mesh Topology SVG · Evidence Explorer"]
        SimUI["Chaos & Fault Lab (/simulate)<br/>Isolated [SIMULATED] Injector<br/>Live Pending / Stuck / Failed Tx"]
        DemoUI["Operator / Observer Demo (/demo)<br/>Submit Telemetry → Backend Analysis<br/>Read-Only Judge History"]
        AdminUI["Platform Admin & §14B (/admin)<br/>Alerts · R14 Feedback · ML Advisories<br/>Redis Cache Status · Security Feed"]
        CmdK["Global Controls (TopNav + Cmd+K)<br/>2-Role Quick Toggle · 6 RBAC Personas<br/>L0 Kill Switch · Slow/Offline/401/403 UX"]
    end

    subgraph HA["R17 High-Availability Driving Tier"]
        LB["nginx 1.27 Load Balancer (:8080)<br/>least_conn · keepalive 64 · passive failover"]
        API1["FastAPI Node #1 (:8001)<br/>§12 5-Step Validation Order<br/>HS256 JWT RBAC + Meta-OTel"]
        API2["FastAPI Node #2 (:8002)<br/>§12 5-Step Validation Order<br/>HS256 JWT RBAC + Meta-OTel"]
        Container["PlatformContainer (Composition Root)<br/>Runtime Adapter Selection"]
    end

    subgraph Core["Hexagonal Domain Core (src/domain_core/ & src/ports/ — Zero Infra SDK Imports, AST-Enforced)"]
        SLO["Dual-Path SLI & 72h Engine (slo.py)<br/>Exclusions · 4-Tier Dual-Window Burn<br/>Counterfactuals · OpenSLO/Prom Export"]
        Corr["Multi-Signal Correlator (correlate.py)<br/>Trace/Log/Metric Join · Orphan Spans<br/>R7 Pipeline Fault Detection"]
        Attr["Mechanism Attribution (attribution.py)<br/>4-Source Scoring · Decoy Rejection<br/>Blast Radius · Honest Abstention"]
        Guard5["5 External Code Guardrails (guardrails.py)<br/>L1 Input · L2 Tool · L3 Output<br/>L4 Policy · L5 Loop/Token Budget"]
        Safety8["8-Guard Safety Chain (safety.py)<br/>Human <30m · EMERGENCY · Self-Heal<br/>Sync Window · Idempotency · L0-L3 · Approval"]
        Saga["Recovery Ladder & Saga (saga.py)<br/>Field-Level YAML Patch · Dry-Run<br/>Reverse Compensation · Split Verify"]
        Calib["R14 Learning & §14B Alerts (calibration.py)<br/>Precision/Abstention · Operator Corrections<br/>Post-Incident Review (PIR) Generator"]
        AgentTrace["Structured Agent Trace (agent_pipeline.py)<br/>Collect · Observe · Correlate<br/>Reason · Validate · Decide"]
    end

    subgraph Driven["Swappable Driven Adapters (src/adapters/)"]
        ACL["Telemetry ACL & obs_key Deduplicator<br/>Fixture Repo (A-R + 10 Variants + Sim)<br/>Live Prometheus · Loki · Tempo"]
        Cascade["Bounded Reasoning Cascade<br/>1. Ollama (llama3.2:3b) -> 2. OpenRouter<br/>-> 3. xAI Grok -> 4. Deterministic Rules<br/>+ Scenario R Fault Replay Harness"]
        RemPort["Remediation Adapters<br/>GitPullRequestAdapter (Local Git Branch/Diff)<br/>SimulatedClusterAdapter"]
        Store["Audit & State Store<br/>PostgresAuditStore (Pooled) / InMemoryStore"]
        ML["MLModelService<br/>Root-Cause Candidate Ranking · XGBoost (selected)<br/>15m Failure Prediction · XGBoost"]
    end

    subgraph Infra["Stateful Backing Services & Async Worker"]
        PG[("PostgreSQL 16 (:5432)<br/>incidents · incident_events · remediation_plans<br/>idempotency_records · outbox_messages<br/>runtime_controls · operator_corrections")]
        Redis[("Redis 7 (optional internal cache)<br/>Expiring ML predictions only")]
        Worker["Standalone Outbox Worker (src/worker/)"]
        OTel["Optional Live OTel Stack (stack/)<br/>OTel Collector (:4318) · Prometheus (:9090)<br/>Loki (:3100) · Tempo (:3200) · Grafana"]
    end

    OpsUI & SimUI & DemoUI & AdminUI & CmdK -->|"REST JSON + Rewrites"| LB
    LB --> API1 & API2
    API1 & API2 --> Container
    Container --> SLO & Corr & Attr & Guard5 & Safety8 & Saga & Calib & AgentTrace
    SLO & Corr --> ACL
    Attr --> Calib
    Container --> Cascade
    Cascade -->|"Untrusted LLM Output"| Guard5
    Container --> ML
    Saga --> RemPort
    Container --> Store
    Store <-->|"Durable incident and audit state"| PG
    Worker <-->|"Outbox work and heartbeat"| PG
    ML -. "optional shared cache" .-> Redis
    ACL <-->|"PromQL / LogQL / TraceQL"| OTel
    API1 & API2 -.->|"/metrics + OTLP"| OTel
```

### Experimental ML inference

- **Root-cause candidate ranking:** `MLModelService` currently loads XGBoost
  (`root-cause-xgb-v1`); training benchmarks it against Random Forest and selects
  the model using grouped holdout Top-1 accuracy and Top-3 recall. The ranker receives
  only candidates already produced by the evidence-backed attribution pipeline. It
  can reorder those candidates, but cannot create evidence or change attribution.
- **15-minute failure prediction:** an XGBoost classifier (`failure-xgb-15m-v1`)
  estimates the probability of a configured SLI/resource threshold breach in the next
  15 minutes. Its operator-supplied inputs include p99 latency, error rate, CPU and
  memory utilization, their five-minute changes, traffic growth, and retry rate. It
  is not automatically fed by Prometheus and cannot initiate remediation.
- **Training and trust boundary:** both models use synthetic training and grouped
  synthetic holdouts; the model card marks them as not production-validated. Their
  scores are advisory only. Reproduce training with
  `uv run python -m adapters.ml.training --root .`. Optional Redis shares expiring
  predictions between API replicas (300 seconds for root-cause rankings, 60 seconds
  for failure predictions); it is not a source of truth.

### Bounded Incident Lifecycle & §12 Validation Order

Every `POST /api/v1/incidents/{id}/actions` request executes the exact 5-step validation sequence mandated by Section 12 so duplicate network retries after incident closure return `200` (`replayed: true`) rather than `409`:

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator (SRE / Platform Eng)
    participant API as FastAPI (§12 Gate)
    participant Store as Idempotency & Audit Store
    participant Safety as 8-Guard Safety Chain
    participant Saga as GitOps PR / Cluster Saga

    Op->>API: POST /api/v1/incidents/{id}/actions (plan_id, idempotency_key, dry_run)
    Note over API: Step 1: Pydantic Schema & Type Check (422)
    API->>Store: Step 2: Resolve incident_id & plan_id (404, zero ID coercion)
    API->>Store: Step 3: Lookup idempotency_key BEFORE auth & state checks
    alt Duplicate key for same incident
        Store-->>API: Original response_json
        API->>Store: Increment replay_count & append action_replayed
        API-->>Op: 200 OK (replayed=true, original outcome)
    else Fresh key
        Note over API: Step 4: Verify HS256 JWT (401) & RBAC Role (403)
        API->>Safety: Step 5a: Evaluate 8 Guards (Recency, EMERGENCY, Self-Heal, Sync, L0-L3, Approval)
        alt Guard blocks execution
            Safety-->>API: 409 (RECENT_HUMAN_CHANGE / CONTROLLER_CONTENTION / KILL_SWITCH_ACTIVE)
            API->>Store: Append action_refused (prior state preserved)
            API-->>Op: 409 Conflict (exact blocking_guard named)
        else All 8 guards pass
            API->>Saga: Step 5b: Dry-run check -> Execute steps (compensate in reverse on failure)
            Saga-->>API: Saga outcome (VERIFYING or ESCALATED)
            API->>Store: Save incident, save_idempotency, enqueue_outbox
            API-->>Op: 200 OK (replayed=false, saga trace)
        end
    end
```

---

## 3. Product UX Architecture

Judges evaluate **workflow clarity, cognitive safety, and speed of problem resolution** above decorative visuals:

| Workspace | Route | Primary Persona(s) | Why It Is Scoped & Connected This Way |
|---|---|---|---|
| **Executive Mesh Overview** | `/` | `ENGINEERING_MANAGER`, `SRE_ONCALL` | Instant 10-second situational awareness: live service-mesh topology graph, `[MEASURED]` vs `[SIMULATED]` split, and **1-Click Judge Verification Cards** that evaluate a scenario and route straight into `/ops?incident=...`. |
| **Operations Workbench** | `/ops` | `SRE_ONCALL`, `SERVICE_OWNER`, `PLATFORM_ENGINEER` | Zero-context-switch triage cockpit featuring a **Guided Next-Step Action Banner** (telling the operator the exact next action for the current state with 1-click section jumps), interactive 8-stage stepper, What-If SLO recompute, 4-source evidence explorer, mechanism leaderboard, and GitOps PR Saga controls. |
| **Chaos & Fault Lab** | `/simulate` | `PLATFORM_ADMIN`, `PLATFORM_ENGINEER` | **Intentional Human-Factors Isolation:** Synthetic fault injection (`100% failure`, `latency spike`, `tx_failure`) is isolated from `/ops` so an on-call responder at 02:05 AM can never accidentally trigger chaos on a live triage screen. Every sample carries `[SIMULATED]` provenance and offers a 1-click **"Triage Now → `/ops`"** jump upon creation. |
| **Operator / Observer Demo** | `/demo` | `SRE_ONCALL`, read-only `ENGINEERING_MANAGER` | Submits bounded simulated telemetry through the frontend to the backend and shows its evaluation and shared run history. The backend derives severity from the submitted observations. |
| **Admin, Alerts & R14** | `/admin` | `PLATFORM_ADMIN`, `ENGINEERING_MANAGER` | Provides platform health, alert/outbox status, R14 feedback, synthetic ML model status and prediction form, Redis cache status, and the security feed. |

Cross-cutting UX features include **`⌘K` / `Ctrl+K` Command Palette**, **2-Role Quick Toggle (`SRE: Nadia` ↔ `Owner: Farhana`) + Full 6-Persona Switcher**, **1-Click Role Upgrade on `403 FORBIDDEN_ROLE`**, **Session-Preserving `401` Re-Auth Modal**, **`>2.5s` Slow-Request Cancel (`AbortController`)**, **Offline Cached Read-Only Mode**, and **Dark / Light High-Contrast Themes**.

---

## 4. Quickstart

### Prerequisites
- **Python `>=3.12`** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js `>=20`** & `npm` (for Next.js 16 web console)
- *(Optional)* **Ollama** (`ollama pull llama3.2:3b` on `:11434` — automatically falls back to deterministic `Rules` adapter if offline)
- *(Optional)* **Docker Compose** (for R17 2-API + nginx `:8080` + PostgreSQL 16 + Worker HA stack and/or live OTel stack)

### Option A: Fast Local Run (Native FastAPI `:8001` + Next.js `:3000`)

```bash
# 1. Install Python & Frontend dependencies
uv sync
cd web && npm install && cd ..

# 2. Start API (:8001) and Web Console (:3000)
./scripts/start-local.sh
```

Open **`http://localhost:3000`** (Overview), **`/ops`** (Operations Workbench),
**`/simulate`** (Fault Lab), **`/demo`** (Operator/Observer demo), or **`/admin`**
(Admin and experimental ML).

### Option B: Full R17 High-Availability Cluster (`nginx :8080` + `api-1` + `api-2` + `worker` + `postgres` + `web :3000`)

```bash
docker compose -f docker-compose.app.yml up --build -d

# Verify load-balanced API health & readiness
curl -s http://localhost:8080/healthz
curl -s http://localhost:8080/ready | python3 -m json.tool
```

### Option C: Live OTel Telemetry Stack (`otel-collector`, `prometheus`, `loki`, `tempo`, `grafana`)

```bash
docker compose -f stack/docker-compose.yml up -d
uv run python tools/replay_otlp.py --fixture fixtures/advanced/scenario-I.json
```

---

## 5. Repository Structure

```text
cha-bagan-ops-ai/
├── src/
│   ├── domain_core/          # Pure Python domain logic (ZERO framework/HTTP/DB/SDK imports — AST tested)
│   │   ├── slo.py            # Dual-path SLI, exclusions, counterfactuals, 4-tier burn, 72h series, OpenSLO export
│   │   ├── correlate.py      # Metrics + Logs + Traces joiner, orphan CLIENT spans, R7 pipeline fault detector
│   │   ├── attribution.py    # 4-source mechanism scoring, decoy ruling-out, blast radius, honest abstention
│   │   ├── guardrails.py     # 5 deterministic external LLM guardrail layers (Input/Tool/Output/Policy/Budget)
│   │   ├── safety.py         # 8-Guard Chain-of-Responsibility Safety Gate (§12 409 error taxonomy)
│   │   ├── saga.py           # Ordered recovery ladder, field-level YAML patch, compensable Saga, split verify
│   │   ├── lifecycle.py      # Section 9 state machine & CQRS event-sourcing projector
│   │   ├── calibration.py    # R14 feedback/calibration, platform alerts, PIR generator
│   │   ├── learning.py       # Interpretable ranker from explicit operator corrections
│   │   └── agent_pipeline.py # Structured six-phase incident analysis trace
│   ├── ports/                # Hexagonal driving.py & driven.py Protocol interfaces
│   ├── adapters/             # Swappable infrastructure implementations
│   │   ├── ml/               # Synthetic-trained inference, Redis/disabled cache, training
│   │   ├── telemetry/        # ACL normalizer, obs_key dedup, Fixture repo, Prometheus/Loki/Tempo, Meta-OTel
│   │   ├── reasoning/        # Ollama -> OpenRouter -> Grok -> Rules cascade + Scenario R fault replay
│   │   ├── remediation/      # GitPullRequestAdapter (real local Git branch/commit/rollback) & Simulated adapter
│   │   └── persistence/      # Pooled PostgresAuditStore (SKIP LOCKED outbox) & thread-safe InMemoryAuditStore
│   ├── api/                  # FastAPI driving adapter (main.py), DI container (container.py), HS256 RBAC (auth.py)
│   └── worker/               # Standalone transactional outbox consumer & dead-man heartbeat emitter
├── web/                      # Next.js 16 (App Router) + React 19 + TypeScript + Tailwind v4 Operator Console
├── db/migrations/            # Ordered PostgreSQL 16 schema migrations
├── config/                   # Externalized slo.yaml & agent.yaml (zero-redeploy policy & SLO tuning)
├── fixtures/                 # Baseline A-H, corrected/, advanced I-Q, 10 Part II variants, agentic/llm-faults.json
├── stack/                    # OTel Collector, Prometheus, Loki, Tempo, Grafana, fault injectors, nginx LB config
├── scripts/                  # start-local.sh launcher & load_test.py Phase 2 concurrency benchmark runner
├── datasets/ml/              # Synthetic training datasets (not measured telemetry)
├── models/                   # Model card and versioned trained artifacts
├── tests/                    # architecture/, unit/, contracts/, and api/ suites
└── docs/                     # As-built architecture, contracts, guides, test matrix, and ADRs
```

---

## 6. Documentation Map — How Every Document Connects & Why

Every specification, contract, and Architecture Decision Record in this repository forms a traceable chain from domain language to code enforcement:

```mermaid
flowchart LR
    Ctx["CONTEXT.md<br/>(Canonical Ubiquitous Language)"] --> PRD["docs/prd.md<br/>(Personas, RBAC, R1-R17, 11 UI States)"]
    PRD --> Arch["docs/architecture.md<br/>(As-Built Runtime + Data Flow)"]
    Arch --> ADRs["docs/adr/0001..0006<br/>(Binding Design Decisions)"]
    PRD --> APIContract["docs/api-contract.md<br/>(Current REST Endpoints & Action Validation)"]
    PRD --> GuardSpec["docs/agent-guardrails-spec.md<br/>(5 Code Guardrails & L0-L3 Policy)"]
    Arch --> DBDoc["docs/db.md<br/>(PostgreSQL Schema & Indexes)"]
    FixDoc["docs/FIXTURE_FORMAT.md<br/>(Part I/II + OTLP Schemas)"] --> Matrix["docs/test-matrix.md<br/>(Requirement-to-Test Mapping)"]
    APIContract & GuardSpec & DBDoc & Matrix --> TestGuide["TEST.md<br/>(Executable Judge & Load-Test Suite)"]
```

| Document | Purpose & Why It Exists | Connected Code / Enforcement |
|---|---|---|
| [**`docs/frontend-user-guide.pdf`**](docs/frontend-user-guide.pdf) | Illustrated study guide covering frontend routes, controls, scenarios, and end-to-end testing workflows. | [`web/src/app/`](web/src/app/) |
| [**`USER_GUIDE.md`**](USER_GUIDE.md) | **Operator Manual:** Dashboard navigation, screen walkthroughs, incident workflow, and demo flow. | [`web/src/components/`](web/src/components/) |
| [**`SWAGGER.md`**](SWAGGER.md) | **Local API & Stack Guide:** Swagger URLs, service links, bearer-token flow, endpoint map, and background service checks. | [`src/api/main.py`](src/api/main.py), [`docker-compose.app.yml`](docker-compose.app.yml), [`stack/docker-compose.yml`](stack/docker-compose.yml) |
| [**`TEST.md`**](TEST.md) | Automated checks, local/Docker startup, a safe Operator-to-Observer demo, scenario testing, experimental ML checks, and an optional bounded load exercise. | [`tests/`](tests/), [`scripts/load_test.py`](scripts/load_test.py) |
| [**`CONTEXT.md`**](CONTEXT.md) | Canonical Domain-Driven Design glossary (`Observation`, `SLI`, `ControlPlaneObject`, `Attribution`, `BlastRadius`, `SafetyGate`). Prevents synonym drift across backend, DB, and UI. | [`src/domain_core/models.py`](src/domain_core/models.py), [`web/src/lib/types.ts`](web/src/lib/types.ts) |
| [**`docs/prd.md`**](docs/prd.md) | Product Requirements Document covering the 6 RBAC personas, functional requirements `R1–R17`, `[MEASURED]` vs `[SIMULATED]` provenance rules, and all 11 mandatory resilient UI states. | [`src/api/auth.py`](src/api/auth.py), [`web/src/components/`](web/src/components/) |
| [**`docs/architecture.md`**](docs/architecture.md) | As-built route map, HA deployment, domain/adapters boundaries, lifecycle, R14 feedback, and experimental ML/cache data flow. | [`tests/architecture/test_hexagonal_boundary.py`](tests/architecture/test_hexagonal_boundary.py) |
| [**`docs/api-contract.md`**](docs/api-contract.md) | Current REST endpoint groups, demo API, authorization notes, and action idempotency/validation behavior. `/openapi.json` is authoritative for schemas. | [`src/api/main.py`](src/api/main.py) |
| [**`docs/agent-guardrails-spec.md`**](docs/agent-guardrails-spec.md) | Guardrail policy and the distinction between bounded analysis, structured trace, and approved remediation. | [`src/domain_core/guardrails.py`](src/domain_core/guardrails.py), [`src/domain_core/agent_pipeline.py`](src/domain_core/agent_pipeline.py) |
| [**`docs/db.md`**](docs/db.md) | PostgreSQL schema, audit/correction/learning-feedback data, idempotency and outbox persistence. | [`db/migrations/`](db/migrations/), [`src/adapters/persistence/postgres_store.py`](src/adapters/persistence/postgres_store.py) |
| [**`docs/ml-experiments.md`**](docs/ml-experiments.md) | Synthetic datasets, reproducible model training, holdout metrics, advisory-only inference, and Redis cache semantics. | [`src/adapters/ml/`](src/adapters/ml/), [`models/`](models/), [`datasets/ml/`](datasets/ml/) |
| [**`docs/FIXTURE_FORMAT.md`**](docs/FIXTURE_FORMAT.md) | Wire format reference for Part I compact request tables, Section 17 corrected fixtures, Part II 72h counter series, and OTLP logs/traces. | [`src/adapters/telemetry/acl.py`](src/adapters/telemetry/acl.py), [`tools/check_fixtures.py`](tools/check_fixtures.py) |
| [**`docs/test-matrix.md`**](docs/test-matrix.md) & [**`docs/plan.md`**](docs/plan.md) | Current test-suite map and the original planning baseline (the plan is not a completion report). | [`tests/unit/`](tests/unit/), [`tests/api/`](tests/api/), [`tests/contracts/`](tests/contracts/) |
| [**`docs/adr/0001`**](docs/adr/0001-gitops-pr-saga-and-self-heal-contention.md) | Why out-of-band patches against `self-heal` ArgoCD/Flux controllers are refused (`409`) and routed via field-level Git PR Sagas. | [`src/domain_core/safety.py`](src/domain_core/safety.py), [`git_pr.py`](src/adapters/remediation/git_pr.py) |
| [**`docs/adr/0002`**](docs/adr/0002-deterministic-guardrails-outside-the-model.md) | Why all 5 guardrail layers live in deterministic Python outside LLM prompts across the 4-provider cascade. | [`src/domain_core/guardrails.py`](src/domain_core/guardrails.py), [`providers.py`](src/adapters/reasoning/providers.py) |
| [**`docs/adr/0003`**](docs/adr/0003-hexagonal-ports-and-ast-boundary.md) | Why `domain_core` and `ports` ban all third-party SDKs, enforced in CI via Python `ast` import scanning. | [`tests/architecture/test_hexagonal_boundary.py`](tests/architecture/test_hexagonal_boundary.py) |
| [**`docs/adr/0004`**](docs/adr/0004-postgres-outbox-and-idempotency.md) | Why PostgreSQL `SKIP LOCKED` outbox + pre-auth `idempotency_key` records replace external brokers for HA reliability. | [`postgres_store.py`](src/adapters/persistence/postgres_store.py), [`src/worker/main.py`](src/worker/main.py) |
| [**`docs/adr/0005`**](docs/adr/0005-dual-path-sli-and-burn-rate-evaluation.md) | Why SLIs are computed via dual paths (`requests` + `metrics`) with configurable Errata #5 lookback modes (`clean_prior_history` vs `steady_state_projection`). | [`src/domain_core/slo.py`](src/domain_core/slo.py), [`config/slo.yaml`](config/slo.yaml) |
| [**`docs/adr/0006`**](docs/adr/0006-experimental-ml-and-shared-prediction-cache.md) | Why synthetic-trained predictions remain advisory-only and Redis is an optional expiring cache. | [`src/adapters/ml/`](src/adapters/ml/), [`docs/ml-experiments.md`](docs/ml-experiments.md) |
| [**`stack/README.md`**](stack/README.md) & [**`starter/README.md`**](starter/README.md) | Operations guide for the Docker OTel collector/Prometheus/Loki/Tempo stack, chaos fault scripts, and starter fixture loader utilities. | [`stack/`](stack/), [`starter/`](starter/), [`tools/`](tools/) |

---

## 7. RBAC Personas & Quick Verification

| Persona ID | Email | Role | Primary Capabilities & Enforced Boundaries |
|---|---|---|---|
| `sre-oncall` *(Quick Toggle)* | `nadia.islam@kolapata.example` | `SRE_ONCALL` | Evaluate scenarios, tune What-If SLOs, confirm/correct attributions, propose/approve/execute L2 plans, verify & close incidents (`403` on global Kill Switch). |
| `ledger-owner` *(Quick Toggle)* | `farhana.akter@kolapata.example` | `SERVICE_OWNER` | Confirm/decline/correct attributions on `TEAM-LEDGER` (`ledger-service`); strictly blocked (`403`) on cross-team attributions, plan execution, closure, and Kill Switch. |
| `platform-mesh` | `rakib.hasan@kolapata.example` | `PLATFORM_ENGINEER` | Full GitOps PR Saga approvals, adapter hot-swapping (`simulated` ↔ `git_pr`), global `L0` Kill Switch, incident verification & closure. |
| `payments-owner` | `tanvir.ahmed@kolapata.example` | `SERVICE_OWNER` | Scoped strictly to `TEAM-PAYMENTS` (`payments-api`) attributions; `403` on `TEAM-LEDGER` or global controls. |
| `eng-manager` | `sabbir.r@kolapata.example` | `ENGINEERING_MANAGER` | Strictly **read-only** observer across SLO budgets, PIR exports, and R14 calibration (`403` on all state mutations). |
| `admin-ops` | `ops-admin@kolapata.example` | `PLATFORM_ADMIN` | Global platform administration, adapter hot-swapping, Kill Switch, fault simulation, and §14B alert governance. |

*Demo password for `/api/v1/auth/login`: `kolapata-demo` (or use instant `/api/v1/auth/demo-switch` / UI TopNav switcher).*

### One-Command Verification Suite

```bash
uv run pytest && uv run ruff check src tests && (cd web && npm run lint && npm run build)
```

For current automated checks and safe end-to-end testing instructions, see [**`TEST.md`**](TEST.md).
