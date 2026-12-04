# System Architecture (`architecture.md`)

**Style:** Hexagonal Architecture (Ports & Adapters) + Event Sourcing / CQRS + Transactional Outbox  
**Scope:** Full Part I + Part II (`R1–R17`)  
**Terminology:** Aligned strictly with [`CONTEXT.md`](CONTEXT.md) and `codebase-design` (`module`, `interface`, `implementation`, `depth`, `seam`, `adapter`, `leverage`, `locality`).

---

## 1. C4 Context Diagram

```mermaid
flowchart TB
    SRE["On-Call SRE / Platform Engineer / Service Owner / Eng Manager"]
    Platform["CHA-BAGAN OPS AI Platform<br/>(HA FastAPI x2, Worker, React Console)"]
    MeshTelemetry["Local Telemetry Stack (stack/)<br/>OTel Collector -> Prometheus, Loki, Tempo, Grafana"]
    Fixtures["Telemetry Fixtures & Generators<br/>(A-H, Corrected, I-Q, 10 Variants, R)"]
    ChangeSources["4 Change Sources<br/>Git (infra/mesh, infra/services), GitOps (Argo/Flux), K8s Audit, flagd"]
    Ollama["Local Ollama (macOS)<br/>llama3.2:3b ($0 primary)"]
    OpenRouter["OpenRouter API<br/>(Cloud Tier 1 Fallback)"]
    Grok["Grok / xAI API<br/>(Cloud Tier 2 Fallback)"]
    GitTarget["Local Git Repo & Simulated Cluster<br/>(PR Saga & Remediation Targets)"]

    SRE -->|"Monitors SLOs, reviews attributions, approves L2 actions, toggles Kill Switch"| Platform
    Fixtures -->|"Replay OTLP / OpenMetrics / Fixture JSON"| MeshTelemetry
    Fixtures -->|"Offline direct fixture adapter"| Platform
    MeshTelemetry -->|"PromQL, LogQL, TraceQL"| Platform
    ChangeSources -->|"4-source change stream"| Platform
    Platform -->|"Self OTel traces, metrics, logs"| MeshTelemetry
    Platform -->|"Primary local reasoning"| Ollama
    Platform -->|"Fallback on local timeout/breaker"| OpenRouter
    Platform -->|"Fallback on Tier 1 failure"| Grok
    Platform -->|"Opens revert PR / field-level patch / cluster sim"| GitTarget
```

---

## 2. C4 Container Diagram (R17 HA + Hybrid macOS/Docker Topology)

```mermaid
flowchart LR
    subgraph Host["Native macOS Host"]
        UI["Operator Console<br/>React 19 + Vite + TS (:5173)"]
        Ollama["Ollama Runtime<br/>llama3.2:3b (:11434)"]
    end

    subgraph CloudOpt["Optional Free/Keyed Cloud Fallbacks"]
        OR["OpenRouter API"]
        Grok["Grok (xAI) API"]
    end

    subgraph DockerHA["Docker: R17 Platform HA Cluster"]
        LB["nginx Load Balancer (:8080)<br/>stack/lb/nginx.conf"]
        API1["Platform API #1<br/>FastAPI (:8001)"]
        API2["Platform API #2<br/>FastAPI (:8002)"]
        Worker["Async Outbox & Agent Worker<br/>(Separate Container/Process)"]
        PG[("PostgreSQL 16 (:5432)<br/>Events, Projections, Outbox, Idempotency")]
        GitRepo[("Local Bare Git Repo<br/>infra/mesh & infra/services")]
    end

    subgraph OTelStack["Docker: Telemetry Stack (stack/)"]
        OTel["OTel Collector (:4317/:4318/:8889)"]
        Prom["Prometheus (:9090)"]
        Loki["Loki (:3100)"]
        Tempo["Tempo (:3200)"]
        Graf["Grafana (:3000)"]
    end

    UI -->|"/api/* -> :8080"| LB
    LB -->|"health-checked round-robin"| API1
    LB -->|"health-checked round-robin"| API2
    API1 <--> PG
    API2 <--> PG
    Worker <-->|"FOR UPDATE SKIP LOCKED"| PG
    API1 & API2 & Worker -->|"Self OTel + /metrics"| OTel
    OTel --> Prom & Loki & Tempo
    Prom & Loki & Tempo --> Graf
    API1 & API2 & Worker -->|"PromQL / LogQL / TraceQL"| Prom & Loki & Tempo
    Worker -->|"Tier 1: host.docker.internal:11434"| Ollama
    Worker -->|"Tier 2 Fallback"| OR
    Worker -->|"Tier 3 Fallback"| Grok
    Worker -->|"Git PR Saga"| GitRepo
```

---

## 3. Hexagonal Seams & Module Boundaries (`problem.md` §19)

`domain_core` owns every seam interface (`ports/`). All outer adapters implement those interfaces and translate external schemas at the Anti-Corruption Layer (`adapters/`). **Zero external dependencies may enter `domain_core`.**

### 3.1 Ports Owned by Core

| Port | Direction | Interface Responsibility | Concrete Adapters |
|---|---|---|---|
| `IncidentCommand` | **Driving** | Execute pipeline evaluation, query projections, apply attribution/plan/approval/action/verification/closure commands | FastAPI REST (`api/`), CLI Acceptance Harness (`tests/`) |
| `MetricsQuery` | **Driven** | Query request-observation slices, metric series, 72h counters, histogram buckets, scrape gaps, and PromQL expressions | `FixtureMetricsAdapter`, `PrometheusMetricsAdapter` |
| `LogQuery` | **Driven** | Query normalized proxy/app log lines by service, window, `trace_id`, `request_id`, `response_flags` | `FixtureLogAdapter`, `LokiLogAdapter` |
| `TraceQuery` | **Driven** | Fetch spans by `trace_id`, detect orphan `CLIENT` spans without `SERVER` spans, verify TraceQL links | `FixtureTraceAdapter`, `TempoTraceAdapter` |
| `ChangeEvent` | **Driven** | Fetch sorted change events across `git`, `gitops`, `k8s_audit`, `feature_flag` with `commit/merge/sync` times | `FixtureChangeAdapter`, `LiveFourSourceChangeAdapter` |
| `Remediation` | **Driven** | Dry-run, execute, verify sync, and compensate (`undo`) remediation steps | `SimulatedClusterAdapter`, `GitPullRequestAdapter` |
| `Reasoning` | **Driven** | Execute single bounded agent turn producing structured tool call / causal narrative | `CascadeReasoningAdapter (Ollama -> OpenRouter -> Grok -> Rules)`, `OllamaAdapter`, `OpenRouterAdapter`, `GrokAdapter`, `RulesAdapter`, `FaultAdapter` |
| `Notification` | **Driven** | Dispatch alerts, approval requests, escalations, and closures | `DomainEventBusNotifier`, `WebhookNotifier` |
| `AuditStore` | **Driven** | Atomic transaction over `incident_events`, `incidents` projection, `idempotency_records`, `outbox_messages`, `agent_trajectories`, `operator_corrections` | `PostgresAuditStore`, `InMemorySQLiteAuditStore` |
| `Clock` | **Driven** | Provide UTC `now()` for human-recency windows, hold periods, and timeouts | `SystemUTCClock`, `FrozenDeterministicClock` |

---

## 4. Mapping All 10 Mandatory Design Patterns

| # | Pattern | Exact Module Implementation | How Judges Verify |
|---|---|---|---|
| 1 | **Pipes & Filters** | `domain_core/agent/pipeline.py`: 8 typed stages (`Collect -> Observe -> Correlate -> Attribute -> Decide -> Remediate -> Verify -> Learn`) | Each stage accepts typed input, returns typed `StageOutcome` with optional early exit reason (`no_burn`, `insufficient_evidence`, `human_hold`). |
| 2 | **Strategy + Specification** | `domain_core/slo/strategies.py`: Composable `ExclusionSpec`, `BudgetingStrategy` (`Occurrences` vs `Timeslices`), `LadderPolicy`, `AutonomyPolicy` | Config swap (`99.9% -> 99%`, toggle exclusion) changes outputs deterministically and prints self-explanation (`"removed 4,242 requests: rollout = canary"`). |
| 3 | **Chain of Responsibility** | `domain_core/safety/chain.py`: `HumanRecencyGuard -> EmergencyRecordGuard -> SelfHealOwnershipGuard -> SyncWindowGuard -> IdempotencyGuard -> BlastRadiusGuard -> AutonomyLevelGuard -> ApprovalGuard` | Refusal cites exact blocking guard; adding a new guard appends to chain without editing existing guards. |
| 4 | **State** | `domain_core/lifecycle/state_machine.py`: Strict transition table (`ALLOWED_TRANSITIONS`) & invariants (`RESOLVED` unreachable without `recovery_verified`) | Invalid transitions raise `InvalidTransitionError` (`409`) by construction. |
| 5 | **Command + Saga** | `domain_core/saga/remediation_saga.py`: `SagaStep(name, idempotency_key, precondition, execute, compensate)` | Multi-step Git PR flow runs reverse compensations (`close_pr <- restore_prev_revision <- reenable_autosync`) if sync/CI fails. |
| 6 | **Transactional Outbox** | `adapters/persistence/postgres_store.py` + `worker/outbox_runner.py` | Action dispatch & notifications stored inside same DB transaction as state change; worker leases via `FOR UPDATE SKIP LOCKED`. |
| 7 | **Event Sourcing + CQRS** | `domain_core/lifecycle/projector.py` + `incident_events` table | Replay test reconstructs `Incident` & `AgentTrajectory` identically from `incident_events` stream. |
| 8 | **Anti-Corruption Layer (ACL)** | `adapters/telemetry/acl.py` & `adapters/reasoning/acl.py` | Normalizes `http.status_code` -> `http.response.status_code`, `Service_Name` -> `service.name`, Envoy TEXT logs -> structured flags, raw LLM text -> schema-checked JSON. |
| 9 | **Circuit Breaker, Bulkhead, Retry Budget** | `adapters/resilience.py` | Wraps every outbound adapter (`Ollama`, `OpenRouter`, `Grok`, `Prom`, `Loki`, `Tempo`). 3 consecutive failures open breaker for 30s -> fast failover down the cascade without blocking sibling adapters. |
| 10 | **Observer / Domain Events** | `domain_core/events.py` | Stages emit domain events (`StageCompleted`, `StateChanged`, `GuardrailBlocked`); `AuditStore`, `Notifier`, and SSE UI stream subscribe without domain stages calling UI/HTTP directly. |

---

## 5. AST Architecture Boundary Enforcement

`tests/architecture/test_hexagonal_boundary.py` parses every `.py` file under `packages/domain_core/` and `packages/ports/` with Python's `ast` module and fails the test run if any import references:
- `fastapi`, `starlette`, `pydantic`, `uvicorn`
- `sqlalchemy`, `psycopg`, `psycopg2`, `sqlite3`, `alembic`
- `httpx`, `requests`, `urllib`, `aiohttp`
- `openai`, `anthropic`, `ollama`, `litellm`, `langchain`
- `prometheus_client`, `opentelemetry`, `git`, `kubernetes`
- `adapters`, `api`, `worker`

This guarantees `domain_core` remains 100% pure, fast to unit test, and framework-agnostic.
