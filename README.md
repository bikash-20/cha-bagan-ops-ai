# CHA-BAGAN OPS AI

**Bounded Agentic AI Incident Commander for the Kolapata Pay Service Mesh (`R1–R17` · Scenarios `A–R` · 10 Part II Variants)**

> **Judge & Operator Quick Links:** [**`USER_GUIDE.md` — Dashboard Walkthrough & Operations Guide**](USER_GUIDE.md) · [**`SWAGGER.md` — FastAPI Interactive API Guide**](SWAGGER.md) · [**`TEST.md` — Verification & Phase 2 Load-Testing Guide**](TEST.md) · [**`CONTEXT.md` — Domain Glossary**](CONTEXT.md) · [**`docs/architecture.md`**](docs/architecture.md) · [**`docs/api-contract.md`**](docs/api-contract.md) · [**`docs/agent-guardrails-spec.md`**](docs/agent-guardrails-spec.md)

---

## 1. Problem Statement & Core Engineering Invariants

Modern financial service meshes (Istio/Envoy synced by ArgoCD/Flux) fail in ways that defeat naive monitoring and unconstrained LLM agents. When an upstream connection pool limit (`DestinationRule/ledger-service maxConnections: 200 -> 20`) or database pool saturates, caller sidecars (`payments-api`) emit `503 UO` bursts amplified `3x` by retries. Generic dashboards blame healthy callers, operators restart healthy pods, and naive automation either reverts a human's active `EMERGENCY-*` mitigation or enters an infinite revert war with a `self-heal` GitOps controller.

**CHA-BAGAN OPS AI** solves this end-to-end across an 8-stage auditable lifecycle (`Collect -> Observe -> Correlate -> Attribute -> Safety Gate -> Remediate -> Verify -> Learn`), anchored on three non-negotiable engineering invariants:

1. **Dashboard Error Rate $\neq$ User-Visible Error Rate (`R1`, `R8`):** Independently computes `gateway-edge` SLIs across both raw request streams and 72h Prometheus counter series, transparently excluding `canary-route`, `mesh-local-rate-limit` (`429`/`RL`), and `retried-attempt` (`attempt > 1`) while reporting exact counterfactual *what-if* burn rates, Canary Health, Shed Rate, monotonic counter resets, scrape gaps, and per-merchant breaches (`M-1007`).
2. **Failing Caller $\neq$ Broken Component (`R2`, `R3`, `R9`, `R10`):** Joins metrics, Envoy access logs, and distributed traces (using orphan `CLIENT` spans as positive proof of caller-sidecar pool rejection) against a 4-source change stream (`git`, `gitops`, `k8s_audit`, `feature_flag`), ranking candidates by **causal mechanism rather than recency** — or abstaining honestly (`NEEDS_REVIEW` / `UNATTRIBUTED`) when evidence is missing or rewritten.
3. **Prompts Are Never Guardrails; Automation Never Fights Humans or Controllers (`R4–R6`, `R11–R17`):** Every LLM output (`Ollama llama3.2:3b -> OpenRouter -> Grok -> Deterministic Rules`) is treated as untrusted input gated by **5 deterministic code guardrail layers** plus an **8-Guard Chain-of-Responsibility Safety Gate** and a compensable **GitOps Pull Request Saga** (generating field-level YAML patches that preserve concurrent `EMERGENCY-*` records).

---

## 2. End-to-End System Architecture

The diagram below illustrates how operator workspaces, the R17 High-Availability API tier, the zero-dependency Hexagonal Domain Core, the 5 external code guardrails, swappable telemetry/LLM/remediation adapters, and PostgreSQL transactional outbox persistence connect:

```mermaid
flowchart TB
    subgraph UX["Next.js 16 + React 19 Operator Console (:3000)"]
        OpsUI["Operations Workbench (/ops)<br/>Guided Next-Step Bar · 8-Stage Stepper<br/>Mesh Topology SVG · Evidence Explorer"]
        SimUI["Chaos & Fault Lab (/simulate)<br/>Isolated [SIMULATED] Injector<br/>Live Pending / Stuck / Failed Tx"]
        AdminUI["Platform Admin & §14B (/admin)<br/>Alerts · Outbox · Circuit Breakers<br/>R14 Calibration & Security Feed"]
        CmdK["Global Controls (TopNav + Cmd+K)<br/>2-Role Quick Toggle · 6 RBAC Personas<br/>L0 Kill Switch · Slow/Offline/401/403 UX"]
    end

    subgraph HA["R17 High-Availability Driving Tier"]
        LB["nginx 1.27 Load Balancer (:8080)<br/>least_conn · keepalive 64 · passive failover"]
        API1["FastAPI Node #1 (:8001)<br/>§12 5-Step Validation Order<br/>HS256 JWT RBAC + Meta-OTel"]
        API2["FastAPI Node #2 (:8002)<br/>§12 5-Step Validation Order<br/>HS256 JWT RBAC + Meta-OTel"]
        Container["PlatformContainer (Composition Root)<br/>Runtime Adapter Swap · TTL Health Probes"]
    end

    subgraph Core["Hexagonal Domain Core (src/domain_core/ & src/ports/ — Zero Infra SDK Imports, AST-Enforced)"]
        SLO["Dual-Path SLI & 72h Engine (slo.py)<br/>Exclusions · 4-Tier Dual-Window Burn<br/>Counterfactuals · OpenSLO/Prom Export"]
        Corr["Multi-Signal Correlator (correlate.py)<br/>Trace/Log/Metric Join · Orphan Spans<br/>R7 Pipeline Fault Detection"]
        Attr["Mechanism Attribution (attribution.py)<br/>4-Source Scoring · Decoy Rejection<br/>Blast Radius · Honest Abstention"]
        Guard5["5 External Code Guardrails (guardrails.py)<br/>L1 Input · L2 Tool · L3 Output<br/>L4 Policy · L5 Loop/Token Budget"]
        Safety8["8-Guard Safety Chain (safety.py)<br/>Human <30m · EMERGENCY · Self-Heal<br/>Sync Window · Idempotency · L0-L3 · Approval"]
        Saga["Recovery Ladder & Saga (saga.py)<br/>Field-Level YAML Patch · Dry-Run<br/>Reverse Compensation · Split Verify"]
        Calib["R14 Learning & §14B Alerts (calibration.py)<br/>Precision/Abstention · Operator Corrections<br/>Post-Incident Review (PIR) Generator"]
    end

    subgraph Driven["Swappable Driven Adapters (src/adapters/)"]
        ACL["Telemetry ACL & obs_key Deduplicator<br/>Fixture Repo (A-R + 10 Variants + Sim)<br/>Live Prometheus · Loki · Tempo"]
        Cascade["Bounded Reasoning Cascade<br/>1. Ollama (llama3.2:3b) -> 2. OpenRouter<br/>-> 3. xAI Grok -> 4. Deterministic Rules<br/>+ Scenario R Fault Replay Harness"]
        RemPort["Remediation Adapters<br/>GitPullRequestAdapter (Local Git Branch/Diff)<br/>SimulatedClusterAdapter"]
        Store["Audit & State Store<br/>PostgresAuditStore (Pooled) / InMemoryStore"]
    end

    subgraph Infra["Stateful Backing Services & Async Worker"]
        PG[("PostgreSQL 16 (:5432)<br/>incidents · incident_events · remediation_plans<br/>idempotency_records · outbox_messages<br/>runtime_controls · operator_corrections")]
        Worker["Standalone Outbox Worker (src/worker/)<br/>FOR UPDATE SKIP LOCKED Batch Drain<br/>15s Dead-Man Heartbeat"]
        OTel["Optional Live OTel Stack (stack/)<br/>OTel Collector (:4318) · Prometheus (:9090)<br/>Loki (:3100) · Tempo (:3200) · Grafana"]
    end

    OpsUI & SimUI & AdminUI & CmdK -->|"REST JSON + Rewrites"| LB
    LB --> API1 & API2
    API1 & API2 --> Container
    Container --> SLO & Corr & Attr & Guard5 & Safety8 & Saga & Calib
    SLO & Corr --> ACL
    Attr --> Calib
    Container --> Cascade
    Cascade -->|"Untrusted LLM Output"| Guard5
    Saga --> RemPort
    Container --> Store
    Store <-->|"20-Conn LIFO Pool"| PG
    Worker <-->|"SKIP LOCKED + Heartbeat"| PG
    ACL <-->|"PromQL / LogQL / TraceQL"| OTel
    API1 & API2 -.->|"/metrics + OTLP"| OTel
```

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

## 3. Product UX Architecture (Why Three Role-Scoped Workspaces Win)

Judges evaluate **workflow clarity, cognitive safety, and speed of problem resolution** above decorative visuals:

| Workspace | Route | Primary Persona(s) | Why It Is Scoped & Connected This Way |
|---|---|---|---|
| **Executive Mesh Overview** | `/` | `ENGINEERING_MANAGER`, `SRE_ONCALL` | Instant 10-second situational awareness: live service-mesh topology graph, `[MEASURED]` vs `[SIMULATED]` split, and **1-Click Judge Verification Cards** that evaluate a scenario and route straight into `/ops?incident=...`. |
| **Operations Workbench** | `/ops` | `SRE_ONCALL`, `SERVICE_OWNER`, `PLATFORM_ENGINEER` | Zero-context-switch triage cockpit featuring a **Guided Next-Step Action Banner** (telling the operator the exact next action for the current state with 1-click section jumps), interactive 8-stage stepper, What-If SLO recompute, 4-source evidence explorer, mechanism leaderboard, and GitOps PR Saga controls. |
| **Chaos & Fault Lab** | `/simulate` | `PLATFORM_ADMIN`, `PLATFORM_ENGINEER` | **Intentional Human-Factors Isolation:** Synthetic fault injection (`100% failure`, `latency spike`, `tx_failure`) is isolated from `/ops` so an on-call responder at 02:05 AM can never accidentally trigger chaos on a live triage screen. Every sample carries `[SIMULATED]` provenance and offers a 1-click **"Triage Now → `/ops`"** jump upon creation. |
| **Admin, §14B Alerts & R14** | `/admin` | `PLATFORM_ADMIN`, `ENGINEERING_MANAGER` | Keeps platform self-observability (endpoint `p95` latency, PostgreSQL outbox queue depth, worker heartbeats, circuit breakers, R14 calibration precision, guardrail security feed) accessible without cluttering customer outage triage — while firing §14B alerts surface live in the global `TopNav` badge. |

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

Open **`http://localhost:3000`** (Overview), **`http://localhost:3000/ops`** (Operations Workbench), **`http://localhost:3000/simulate`** (Fault Lab), or **`http://localhost:3000/admin`** (Admin & §14B Alerts).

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
│   │   └── calibration.py    # R14 precision/abstention calibration, §14B platform alerts, PIR markdown generator
│   ├── ports/                # Hexagonal driving.py & driven.py Protocol interfaces
│   ├── adapters/             # Swappable infrastructure implementations
│   │   ├── telemetry/        # ACL normalizer, obs_key dedup, Fixture repo, Prometheus/Loki/Tempo, Meta-OTel
│   │   ├── reasoning/        # Ollama -> OpenRouter -> Grok -> Rules cascade + Scenario R fault replay
│   │   ├── remediation/      # GitPullRequestAdapter (real local Git branch/commit/rollback) & Simulated adapter
│   │   └── persistence/      # Pooled PostgresAuditStore (SKIP LOCKED outbox) & thread-safe InMemoryAuditStore
│   ├── api/                  # FastAPI driving adapter (main.py), DI container (container.py), HS256 RBAC (auth.py)
│   └── worker/               # Standalone transactional outbox consumer & dead-man heartbeat emitter
├── web/                      # Next.js 16 (App Router) + React 19 + TypeScript + Tailwind v4 Operator Console
├── db/migrations/            # PostgreSQL 16 DDL schema (001_initial_schema.sql)
├── config/                   # Externalized slo.yaml & agent.yaml (zero-redeploy policy & SLO tuning)
├── fixtures/                 # Baseline A-H, corrected/, advanced I-Q, 10 Part II variants, agentic/llm-faults.json
├── stack/                    # OTel Collector, Prometheus, Loki, Tempo, Grafana, fault injectors, nginx LB config
├── scripts/                  # start-local.sh launcher & load_test.py Phase 2 concurrency benchmark runner
├── tests/                    # architecture/, unit/, contracts/, api/, acceptance/ test suites
└── docs/                     # Complete specifications, contracts, DB schema, test matrix, and ADRs 0001-0005
```

---

## 6. Documentation Map — How Every Document Connects & Why

Every specification, contract, and Architecture Decision Record in this repository forms a traceable chain from domain language to code enforcement:

```mermaid
flowchart LR
    Ctx["CONTEXT.md<br/>(Canonical Ubiquitous Language)"] --> PRD["docs/prd.md<br/>(Personas, RBAC, R1-R17, 11 UI States)"]
    PRD --> Arch["docs/architecture.md<br/>(Hexagonal C4 + Outbox + Cascade)"]
    Arch --> ADRs["docs/adr/0001..0005<br/>(Binding Design Decisions)"]
    PRD --> APIContract["docs/api-contract.md & docs/API.md<br/>(REST Endpoints & §12 Error Order)"]
    PRD --> GuardSpec["docs/agent-guardrails-spec.md<br/>(5 Code Guardrails & L0-L3 Policy)"]
    Arch --> DBDoc["docs/db.md<br/>(PostgreSQL Schema & Indexes)"]
    FixDoc["docs/FIXTURE_FORMAT.md<br/>(Part I/II + OTLP Schemas)"] --> Matrix["docs/test-matrix.md<br/>(Requirement-to-Test Mapping)"]
    APIContract & GuardSpec & DBDoc & Matrix --> TestGuide["TEST.md<br/>(Executable Judge & Load-Test Suite)"]
```

| Document | Purpose & Why It Exists | Connected Code / Enforcement |
|---|---|---|
| [**`USER_GUIDE.md`**](USER_GUIDE.md) | **Operator Manual:** Dashboard navigation, screen walkthroughs, incident workflow, and an optional demo flow. | [`web/src/components/`](web/src/components/) |
| [**`SWAGGER.md`**](SWAGGER.md) | **Local API & Stack Guide:** Swagger URLs, service links, bearer-token flow, endpoint map, and background service checks. | [`src/api/main.py`](src/api/main.py), [`docker-compose.app.yml`](docker-compose.app.yml), [`stack/docker-compose.yml`](stack/docker-compose.yml) |
| [**`TEST.md`**](TEST.md) | **Start here for Phase 1 & Phase 2 Judging:** Copy-paste unit, contract, `curl` scenario walkthroughs, HA chaos drills, and Phase 2 high-concurrency load-testing commands (`load_test.py`, `hey`, `wrk`, `k6`, `ab`). | [`tests/`](tests/), [`scripts/load_test.py`](scripts/load_test.py) |
| [**`CONTEXT.md`**](CONTEXT.md) | Canonical Domain-Driven Design glossary (`Observation`, `SLI`, `ControlPlaneObject`, `Attribution`, `BlastRadius`, `SafetyGate`). Prevents synonym drift across backend, DB, and UI. | [`src/domain_core/models.py`](src/domain_core/models.py), [`web/src/lib/types.ts`](web/src/lib/types.ts) |
| [**`docs/prd.md`**](docs/prd.md) | Product Requirements Document covering the 6 RBAC personas, functional requirements `R1–R17`, `[MEASURED]` vs `[SIMULATED]` provenance rules, and all 11 mandatory resilient UI states. | [`src/api/auth.py`](src/api/auth.py), [`web/src/components/`](web/src/components/) |
| [**`docs/architecture.md`**](docs/architecture.md) | C4 Context & Container topology, Ports & Adapters dependency rules, Event Sourcing + CQRS state projection, and HA runtime deployment model. | [`tests/architecture/test_hexagonal_boundary.py`](tests/architecture/test_hexagonal_boundary.py) |
| [**`docs/api-contract.md`**](docs/api-contract.md) & [**`docs/API.md`**](docs/API.md) | Exact REST request/response schemas, HTTP status semantics, and the mandatory Section 12 5-step validation sequence (`422 -> 404 -> 200 replay -> 401/403 -> 409`). | [`src/api/main.py`](src/api/main.py), [`examples/api/`](examples/api/) |
| [**`docs/agent-guardrails-spec.md`**](docs/agent-guardrails-spec.md) | Specification for the 5 deterministic guardrail layers (`Input`, `Tool`, `Output`, `Policy`, `Budget`), autonomy tiers `L0–L3`, and Scenario `Q` / `R` adversarial test vectors. | [`src/domain_core/guardrails.py`](src/domain_core/guardrails.py), [`config/agent.yaml`](config/agent.yaml) |
| [**`docs/db.md`**](docs/db.md) | Relational & JSONB schema design, `obs_key` deduplication constraints, `FOR UPDATE SKIP LOCKED` outbox queue, and indexing strategy for zero N+1 queries. | [`db/migrations/001_initial_schema.sql`](db/migrations/001_initial_schema.sql), [`postgres_store.py`](src/adapters/persistence/postgres_store.py) |
| [**`docs/FIXTURE_FORMAT.md`**](docs/FIXTURE_FORMAT.md) | Wire format reference for Part I compact request tables, Section 17 corrected fixtures, Part II 72h counter series, and OTLP logs/traces. | [`src/adapters/telemetry/acl.py`](src/adapters/telemetry/acl.py), [`tools/check_fixtures.py`](tools/check_fixtures.py) |
| [**`docs/test-matrix.md`**](docs/test-matrix.md) & [**`docs/plan.md`**](docs/plan.md) | Traceability matrix mapping every requirement (`R1–R17`) and scenario (`A–R` + 10 variants) to automated unit, contract, and API assertions, plus milestone delivery log. | [`tests/unit/`](tests/unit/), [`tests/api/`](tests/api/), [`tests/contracts/`](tests/contracts/) |
| [**`docs/adr/0001`**](docs/adr/0001-gitops-pr-saga-and-self-heal-contention.md) | Why out-of-band patches against `self-heal` ArgoCD/Flux controllers are refused (`409`) and routed via field-level Git PR Sagas. | [`src/domain_core/safety.py`](src/domain_core/safety.py), [`git_pr.py`](src/adapters/remediation/git_pr.py) |
| [**`docs/adr/0002`**](docs/adr/0002-deterministic-guardrails-outside-the-model.md) | Why all 5 guardrail layers live in deterministic Python outside LLM prompts across the 4-provider cascade. | [`src/domain_core/guardrails.py`](src/domain_core/guardrails.py), [`providers.py`](src/adapters/reasoning/providers.py) |
| [**`docs/adr/0003`**](docs/adr/0003-hexagonal-ports-and-ast-boundary.md) | Why `domain_core` and `ports` ban all third-party SDKs, enforced in CI via Python `ast` import scanning. | [`tests/architecture/test_hexagonal_boundary.py`](tests/architecture/test_hexagonal_boundary.py) |
| [**`docs/adr/0004`**](docs/adr/0004-postgres-outbox-and-idempotency.md) | Why PostgreSQL `SKIP LOCKED` outbox + pre-auth `idempotency_key` records replace external brokers for HA reliability. | [`postgres_store.py`](src/adapters/persistence/postgres_store.py), [`src/worker/main.py`](src/worker/main.py) |
| [**`docs/adr/0005`**](docs/adr/0005-dual-path-sli-and-burn-rate-evaluation.md) | Why SLIs are computed via dual paths (`requests` + `metrics`) with configurable Errata #5 lookback modes (`clean_prior_history` vs `steady_state_projection`). | [`src/domain_core/slo.py`](src/domain_core/slo.py), [`config/slo.yaml`](config/slo.yaml) |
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
uv run pytest && uv run ruff check src tests && uv run python tools/check_fixtures.py && uv run python tests/check_cases.py && uv run python scripts/load_test.py
```

For full functional, chaos, HA failover, and Phase 2 load-testing commands (`hey`, `wrk`, `k6`, `ab`, and `scripts/load_test.py`), see [**`TEST.md`**](TEST.md).
