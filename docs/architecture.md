# System Architecture

This document describes the **current repository implementation**, not an aspirational
design. Runtime topology and API behavior are defined by
[`docker-compose.app.yml`](../docker-compose.app.yml), [`src/api/main.py`](../src/api/main.py),
and [`src/api/container.py`](../src/api/container.py). Product requirements remain in
[`prd.md`](prd.md).

## 1. System context

CHA-BAGAN OPS AI is a local incident-operations demo. Operators use the web console to
review measured or simulated telemetry, inspect evidence, get a bounded analysis, and
make safety-gated decisions. The demo does not connect to a production cluster by
default.

```mermaid
flowchart LR
    Operator["Operator / Observer"]
    Browser["Next.js 16 + React 19 console<br/>/, /ops, /simulate, /demo, /admin"]
    API["FastAPI incident platform"]
    Fixtures["Fixture and simulated telemetry"]
    OTel["Optional Prometheus / Loki / Tempo / OTLP"]
    LLM["Configured reasoning providers<br/>Ollama → OpenRouter → Grok → Rules"]
    Models["Versioned model artifacts<br/>Synthetic-trained advisories"]
    PG[("PostgreSQL<br/>Incidents, events, corrections, feedback")]
    Redis[("Optional Redis<br/>Prediction cache only")]
    Git["Local Git PR adapter<br/>only when explicitly selected"]

    Operator --> Browser
    Browser --> API
    API --> Fixtures
    API -. "live mode" .-> OTel
    API --> LLM
    API --> Models
    API --> PG
    API -. "optional cache" .-> Redis
    API -. "selected remediation adapter" .-> Git
```

`[MEASURED]`, `[SIMULATED]`, and fixture-origin data are kept distinguishable in API
responses and the UI. The `/demo` and `/simulate` workflows create simulated inputs;
they do not become measured telemetry.

## 2. Runtime topology

The normal Docker deployment is defined in
[`docker-compose.app.yml`](../docker-compose.app.yml):

```mermaid
flowchart LR
    User["Browser"]
    Web["Next.js web container<br/>port 3000"]
    LB["nginx load balancer<br/>port 8080"]
    API1["FastAPI api-1<br/>port 8001"]
    API2["FastAPI api-2<br/>port 8002"]
    Worker["Outbox worker"]
    PG[("PostgreSQL 16<br/>port 5432")]
    Redis[("Redis 7<br/>internal network")]
    HostOTel["Optional host telemetry<br/>Prometheus / Loki / Tempo / OTLP"]

    User --> Web
    Web -->|"Next.js rewrites /api/v1/*"| LB
    LB --> API1
    LB --> API2
    API1 --> PG
    API2 --> PG
    Worker --> PG
    API1 -. "REDIS_URL" .-> Redis
    API2 -. "REDIS_URL" .-> Redis
    API1 -. "optional live adapters" .-> HostOTel
    API2 -. "optional live adapters" .-> HostOTel
```

The Compose defaults publish the web console on `3000`, nginx on `8080`, APIs on
`8001`/`8002`, and PostgreSQL on `5432`. Host-port variables such as `WEB_HOST_PORT`
and `LB_HOST_PORT` can be set when those defaults conflict with another local service.
Redis has no published host port. The web image sets `BACKEND_URL=http://lb:8080`;
native development defaults to `http://127.0.0.1:8001`.

The optional observability services are defined separately in
[`stack/docker-compose.yml`](../stack/docker-compose.yml). Fixture adapters are the
default. Selecting the live telemetry source uses the Prometheus, Loki, and Tempo
adapters; telemetry availability is not required for fixture-based workflows.

## 3. Application boundaries

```mermaid
flowchart TB
    UI["web/src/app and web/src/components"]
    Driving["src/api<br/>FastAPI routes, auth, composition"]
    Core["src/domain_core<br/>SLO, correlation, attribution,<br/>lifecycle, safety, learning"]
    Ports["src/ports<br/>Driving and driven Protocols"]
    Adapters["src/adapters<br/>persistence, telemetry, reasoning,<br/>remediation, ML, resilience"]
    Worker["src/worker<br/>outbox consumer"]

    UI --> Driving
    Driving --> Core
    Driving --> Ports
    Adapters --> Ports
    Worker --> Adapters
    Core -. "no framework or infrastructure imports" .-> Ports
```

| Area | Responsibilities | Main implementation |
|---|---|---|
| Web console | Route-level workspaces, shared navigation/persona state, API calls, clear provenance and safety explanations | [`web/src/app/`](../web/src/app/), [`web/src/components/`](../web/src/components/) |
| API and composition | REST contract, JWT demo personas, request validation, dependency wiring, adapter selection | [`src/api/main.py`](../src/api/main.py), [`src/api/auth.py`](../src/api/auth.py), [`src/api/container.py`](../src/api/container.py) |
| Domain core | SLO calculation, observe/correlate, attribution, lifecycle transitions, guardrails, safety chain, recovery saga, calibration and correction ranking | [`src/domain_core/`](../src/domain_core/) |
| Ports | Interfaces between domain/application logic and infrastructure | [`src/ports/`](../src/ports/) |
| Adapters | Fixture/live telemetry, provider cascade, PostgreSQL/in-memory storage, remediation adapters, ML inference/cache | [`src/adapters/`](../src/adapters/) |
| Worker | Processes persisted background work and reports its heartbeat | [`src/worker/main.py`](../src/worker/main.py) |
| Persistence schema | PostgreSQL tables for incidents, telemetry, audit, plans, corrections, feedback and worker/outbox state | Ordered SQL files in [`db/migrations/`](../db/migrations/) |

The architecture boundary test checks `src/domain_core/` and `src/ports/` for
infrastructure imports: [`tests/architecture/test_hexagonal_boundary.py`](../tests/architecture/test_hexagonal_boundary.py).

## 4. Incident decision flow

The operator-facing incident lifecycle is:

```text
Collect → Observe → Correlate → Attribute → Safety Gate
        → Remediate → Verify → Learn
```

1. **Collect:** Load a fixture, submit a bounded `/demo` telemetry request, inject a
   `/simulate` fault, or explicitly select live telemetry.
2. **Observe:** Calculate service-level availability/latency indicators and severity
   from the input measurements and configured objectives. Severity is derived by the
   backend; demo users do not choose it.
3. **Correlate:** Compare metrics, logs, traces, and available changes. Missing or
   inconsistent evidence remains visible as a gap.
4. **Attribute:** Produce a deterministic evidence-backed cause or abstain when the
   evidence is inadequate. The optional root-cause model can reorder supported
   candidates, but does not create evidence or replace the deterministic decision.
5. **Safety Gate:** Apply role, autonomy, kill-switch, approval, and safety-chain
   constraints before any action.
6. **Remediate:** Propose a plan; execution uses the selected adapter. The default is
   simulated. The Git PR adapter is a separate, explicit choice and may write to a
   local Git repository.
7. **Verify:** Track cause removal and symptom recovery separately. A proposed repair
   is not an executed repair, and a removed cause alone does not close an incident.
8. **Learn:** Record operator feedback/corrections and make eligible corrections
   available to later matching decisions.

The structured agent explanation is a six-phase trace (`collect`, `observe`,
`correlate`, `reason`, `validate`, `decide`) attached to an incident analysis. It is
not the same thing as the eight-stage incident lifecycle and does not authorize or
execute a repair by itself. See
[`src/domain_core/agent_pipeline.py`](../src/domain_core/agent_pipeline.py).

Incident and action history is persisted with the incident state. In the Docker HA
deployment PostgreSQL is shared by both API instances and the worker. Unit/API tests
can use the in-memory store. Redis is not used as a message broker or source of truth.

## 5. Frontend workspaces

| Route | Purpose | Typical workflow |
|---|---|---|
| [`/`](../web/src/app/page.tsx) | Overview, service topology, current incidents and quick scenario entry points | Choose a service or scenario, then open its incident in Operations |
| [`/ops`](../web/src/app/ops/page.tsx) | Main investigation and incident lifecycle workspace | Load a scenario, inspect SLI and evidence, review attribution, follow safety-gated plan through verification |
| [`/simulate`](../web/src/app/simulate/page.tsx) | Controlled synthetic fault injection | Choose service/fault, submit, inspect generated transaction and incident results |
| [`/demo`](../web/src/app/demo/page.tsx) | Two-person end-to-end proof from frontend input to backend analysis | Operator submits telemetry; read-only `ENGINEERING_MANAGER` observes the result/history |
| [`/admin`](../web/src/app/admin/page.tsx) | Platform health, alerts, R14 calibration, experimental ML, cache status and security feed | Review operational status and optionally submit operator-supplied metrics to the failure-prediction advisory |

The shared navigation provides persona selection, theme, command palette, and the
role-protected kill switch. Error, offline, slow-request, and dependency-degraded
states are presented in the UI rather than being represented as successful data.
The step-by-step screenshots and test instructions are in the
[`frontend user guide`](frontend-user-guide.pdf) and [`USER_GUIDE.md`](../USER_GUIDE.md).

## 6. Experimental ML and R14 learning

The ML models are separate advisory adapters; the deterministic incident pipeline
remains authoritative.

```mermaid
flowchart LR
    Candidate["Evidence-supported change candidates"] --> RF["Random Forest / XGBoost ranker"]
    RF --> Advisory["Separate root-cause advisory<br/>may reorder supplied candidates"]
    Operator["Operator-entered current metrics<br/>and 5-minute deltas"] --> XGB["XGBoost deterioration predictor"]
    XGB --> Risk["15-minute advisory score"]
    RF --> Cache["Optional Redis cache<br/>version + normalized-input hash"]
    XGB --> Cache
    Feedback["Explicit operator labels/corrections"] --> Ranker["R14 interpretable correction ranker"]
    Ranker --> Later["Later matching candidate ordering"]
```

- Training rows and holdouts are synthetic, versioned artifacts are under
  [`models/`](../models/), and source datasets are under [`datasets/ml/`](../datasets/ml/).
  Metrics describe performance on the synthetic generator only. See
  [`ml-experiments.md`](ml-experiments.md) for counts, training procedure and holdout
  results.
- Root-cause ML only reranks candidates already supported by independent evidence.
  It cannot invent evidence, establish the final attribution, change an abstention,
  or pass the safety gate.
- The failure predictor accepts operator-entered metrics; it is not automatically
  fed from live Prometheus and does not trigger remediation.
- If `REDIS_URL` is unset, the prediction cache is disabled. Redis errors are logged
  and inference continues without a cache. Keys include the model version and a hash
  of normalized input; root-cause and failure predictions use separate TTLs.
- Stage 8 R14 is a separate feedback loop: explicit operator labels support
  calibration reporting, while saved attribution corrections train the
  interpretable correction ranker. Synthetic ML labels are not treated as operator
  feedback or ground truth.

## 7. Persistence and trust boundaries

- PostgreSQL stores incidents, append-only incident events, plans, trajectories,
  idempotency records, outbox work, runtime controls, operator corrections and
  learning feedback. See [`db.md`](db.md) and the migration for the exact schema.
- Redis stores expiring prediction results only; loss or unavailability does not
  lose incident state or change a decision.
- Fixture/demo/fault-lab data is explicitly synthetic or fixture-origin. Live
  telemetry is labelled measured. Model artifacts and all telemetry text are
  untrusted inputs; model output cannot override human approval, autonomy or the
  kill switch.
- The default remediation adapter is simulated. Do not select the Git PR adapter in
  a live environment without understanding its local repository side effects.

## 8. Verification and related documentation

The current automated suites live under `tests/architecture/`, `tests/unit/`,
`tests/contracts/`, and `tests/api/`. Run them with:

```bash
uv run pytest
uv run ruff check src tests
cd web && npm run lint && npm run build
```

For Docker startup, service addresses and safe end-to-end workflows, see
[`README.md`](../README.md), [`SWAGGER.md`](../SWAGGER.md), and
[`USER_GUIDE.md`](../USER_GUIDE.md). The API paths are also listed in
[`api-contract.md`](api-contract.md); the live OpenAPI document at `/openapi.json`
is authoritative for request and response schemas.
