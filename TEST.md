# Verification and End-to-End Test Guide

This guide covers the test commands and safe workflows available in the current
repository. It distinguishes local automated checks from tests that require the
Docker stack or optional telemetry providers.

## 1. Automated checks

Run from the repository root. Python dependencies are managed by `uv`; web
dependencies are managed by npm.

```bash
uv sync
cd web && npm ci && cd ..

uv run pytest
uv run ruff check src tests
cd web && npm run lint && npm run build
```

The Python suite includes architecture-boundary, unit, contract, and API tests.
The ML tests use the checked-in model artifacts and synthetic fixtures; they do not
need Redis or live observability services. See [`docs/test-matrix.md`](docs/test-matrix.md)
for the current test-file map.

## 2. Start the application

### Native development

```bash
uv sync
cd web && npm ci && cd ..
./scripts/start-local.sh
```

Open `http://localhost:3000`; the native API listens on `http://localhost:8001`.
The local launcher uses in-memory persistence unless `DATABASE_URL` is configured.
It manages the local app ports, so check that ports `8001`, `8002`, and `3000` are
not being used by another application before running it.

### Docker Compose

```bash
docker compose -f docker-compose.app.yml up --build -d
docker compose -f docker-compose.app.yml ps
curl -fsS http://127.0.0.1:8080/healthz
curl -fsS http://127.0.0.1:8080/ready
```

Default host ports are web `3000`, load balancer `8080`, API replicas `8001`/`8002`,
and PostgreSQL `5432`. Override `WEB_HOST_PORT`, `LB_HOST_PORT`,
`API1_HOST_PORT`, `API2_HOST_PORT`, or `POSTGRES_HOST_PORT` when needed. Redis is
private to the Compose network and is an optional prediction cache. The separate
telemetry stack is started with:

```bash
docker compose -f stack/docker-compose.yml up -d
```

`/healthz` checks nginx; `/ready` checks API readiness and reports dependency
degradation. Check `/docs` and `/openapi.json` on the load balancer for the live API
schema.

## 3. Safe frontend-to-backend demo

The `/demo` page sends explicitly simulated telemetry to the backend. The backend
derives severity and incident results; the request does not accept a severity field.
Use the SRE Operator to submit and the read-only `ENGINEERING_MANAGER` persona to
inspect the resulting run history.

```bash
BASE_URL=http://127.0.0.1:8080

OPERATOR_TOKEN=$(curl -fsS -X POST "$BASE_URL/api/v1/auth/demo-switch" \
  -H 'Content-Type: application/json' \
  -d '{"persona_id":"sre-oncall"}' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -fsS -X POST "$BASE_URL/api/v1/demo/ingest" \
  -H "Authorization: Bearer $OPERATOR_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "service_id":"payments-api",
    "window_minutes":5,
    "request_count":100,
    "error_count":8,
    "p99_latency_ms":850,
    "response_flag":"UO",
    "error_message":"upstream connection pool overflow"
  }'
```

The response contains a `request_id`, `dataset_id`, incident evaluation, SLI values,
correlation and attribution details. In the UI, continue with **Open incident
workbench**. To inspect shared demo history, obtain an `eng-manager` token and call
`GET /api/v1/demo/runs`; that role is read-only.

## 4. Scenario and incident workflow

1. Open `/ops` and select a scenario or supported variant.
2. Load and evaluate it; verify the origin badge and the backend-derived severity.
3. Inspect the SLI, evidence gaps, metrics/logs/traces, changes, and attribution.
   Scenario P is useful for checking that insufficient evidence leads to abstention.
4. Review the structured agent trace and any root-cause ML advisory separately.
   The advisory can only reorder evidence-supported candidates.
5. Use the default `simulated` remediation adapter for a safe workflow. Review the
   plan and safety checks, approve only with an authorized persona, and follow the
   verification/closure controls.
6. Do not select or execute the local Git PR adapter unless you intend to write to
   its configured local Git repository. The demo is not connected to a production
   cluster.

For route-by-route screenshots and detailed interaction instructions, use the
[Frontend Study Guide](docs/frontend-user-guide.pdf) and
[`USER_GUIDE.md`](USER_GUIDE.md).

## 5. Experimental ML checks

```bash
curl -fsS "$BASE_URL/api/v1/ml/status"
```

The status response shows model versions, synthetic-only dataset/holdout counts,
evaluation metrics, limitations, and Redis cache configuration. The `/admin` page
also offers failure prediction using operator-entered metrics; it returns an
advisory for the next 15 minutes. It is not live Prometheus forecasting and does not
trigger remediation. For the deterministic training command and the meaning of the
reported synthetic holdout scores, see [`docs/ml-experiments.md`](docs/ml-experiments.md).

## 6. Optional load exercise

The repository includes `scripts/load_test.py` for exercising read, incident
evaluation, and idempotency behavior against a running API. It obtains an Admin
demo token, turns the kill switch off, loads Scenario A, creates incidents/plans,
and runs a simulated action. It changes application state; run it only against a
disposable local test deployment. Review its built-in help and start with modest
values:

```bash
uv run python scripts/load_test.py --help
uv run python scripts/load_test.py --base-url http://127.0.0.1:8080 --concurrency 10 --requests 50
```

Do not point load tests or remediation workflows at production systems.
