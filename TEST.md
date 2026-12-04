# CHA-BAGAN OPS AI — Judge Verification & Phase 2 Load-Testing Guide (`TEST.md`)

This document provides **copy-pasteable verification commands** for both judging phases:
- **Phase 1 (Architecture, Functional Accuracy `R1–R17`, Safety Gates, Guardrails & UI/UX)**
- **Phase 2 (High-Concurrency Load Testing, Tail Latency `p95`/`p99`, HA Failover & Idempotency Race Safety)**

---

## 1. 30-Second Automated Verification Gate (Zero External Services Needed)

Run from the repository root:

```bash
# 1. Install Python & Web dependencies (if not already installed)
uv sync
cd web && npm install && cd ..

# 2. Enforce AST Hexagonal Boundary + Unit + Contract + API + RBAC + Audit Regression Suite (32 tests)
uv run pytest -v

# 3. Enforce Python Lint & Formatting Hygiene
uv run ruff check src tests

# 4. Verify All Shipped & Generated Fixtures (A-H, Corrected, I-Q, 10 Variants, Q/R)
uv run python tools/check_fixtures.py
uv run python tests/check_cases.py

# 5. Verify Frontend TypeScript Strict Mode, ESLint (React 19 Rules), and Production Build
cd web && npx tsc --noEmit && npx eslint src && npm run build && cd ..
```

---

## 2. Launching the Application Target for Live & Load Testing

Choose **either** Local Native Mode (`:8001` API + `:3000` UI) **or** Full R17 High-Availability Load-Balanced Mode (`:8080` nginx LB -> `api-1` + `api-2` + `postgres` + `worker` + `:3000` UI):

### Mode A: Local Fast Startup (`:8001` API + `:3000` Web UI)
```bash
./scripts/start-local.sh
curl -s http://127.0.0.1:8001/health
```

### Mode B: Full R17 High-Availability Docker Stack (`:8080` nginx LB + 2 API Replicas + Postgres 16 + Worker)
```bash
docker compose -f docker-compose.app.yml up --build -d
curl -s http://127.0.0.1:8080/healthz
curl -s http://127.0.0.1:8080/ready | python3 -m json.tool
```

> **Tip:** Set `BASE_URL=http://127.0.0.1:8001` (Mode A) or `BASE_URL=http://127.0.0.1:8080` (Mode B HA Load Balancer) for all commands below:
> ```bash
> export BASE_URL="http://127.0.0.1:8001"
> ```

---

## 3. Phase 2 Load-Testing Commands

### 3.1 Built-In Async Load & Concurrency Race Benchmark (Zero Extra Tools Required)

`scripts/load_test.py` uses `asyncio` + `httpx` (already installed via `uv sync`) to execute:
1. **High-concurrency Read & Admin Telemetry Burst** (`/health`, `/ready`, `/api/v1/services`, `/api/v1/incidents`, `/api/v1/admin/telemetry`, `/api/v1/calibration`)
2. **30,000-Row Pipeline Evaluation Burst** (`POST /api/v1/incidents/evaluate` running Dual-Path SLI + Correlation + 4-Source Attribution concurrently)
3. **25-Way Idempotency Replay Burst** (`POST /api/v1/incidents/{id}/actions` with an identical `idempotency_key`, asserting `0% 5xx`, `executed_once=True`, and `24` suppressed replays)

```bash
# Standard load test (50 concurrent workers, 500 read requests + 50 full 30k-row evaluations + 25x idempotency burst)
uv run python scripts/load_test.py --base-url "$BASE_URL" --concurrency 50 --requests 500

# Heavy stress test (100 concurrent workers, 2,000 requests — ideal against HA nginx :8080)
uv run python scripts/load_test.py --base-url "$BASE_URL" --concurrency 100 --requests 2000
```

---

### 3.2 External CLI Load Generators (`hey`, `wrk`, `ab`, `k6`)

First, prime Scenario A and export an authenticated `SRE_ONCALL` JWT so write endpoints can also be load-tested:

```bash
export BASE_URL="${BASE_URL:-http://127.0.0.1:8001}"

# Prime dataset 'scenario-A-corrected'
curl -s -X POST "$BASE_URL/api/v1/datasets/load" \
  -H "Content-Type: application/json" \
  -d '{"scenario":"A","reading_mode":"corrected"}'

# Mint SRE_ONCALL Bearer token
export SRE_TOKEN=$(curl -s -X POST "$BASE_URL/api/v1/auth/demo-switch" \
  -H "Content-Type: application/json" \
  -d '{"persona_id":"sre-oncall"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```

#### Option 1: Using `hey` (`brew install hey`)
```bash
# 1) Read-path & Readiness Probe Load (2,000 requests, 100 concurrent)
hey -n 2000 -c 100 "$BASE_URL/ready"
hey -n 2000 -c 100 "$BASE_URL/api/v1/incidents"

# 2) Write-path 30,000-Row Observe -> Correlate -> Attribute Pipeline Load (300 evaluations, 30 concurrent)
hey -n 300 -c 30 -m POST \
  -H "Content-Type: application/json" \
  -d '{"dataset_id":"scenario-A-corrected","service_id":"payments-api","source":"fixture"}' \
  "$BASE_URL/api/v1/incidents/evaluate"

# 3) Concurrent Idempotent Action Replay Storm (500 concurrent replays of the same idempotency_key -> 100% HTTP 200, 0 side-effect duplication)
PLAN_ID=$(curl -s -X POST "$BASE_URL/api/v1/incidents/INC-001/plans" \
  -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" \
  -d '{"execution_mode":"simulated"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["plan"]["id"])')

curl -s -X POST "$BASE_URL/api/v1/incidents/INC-001/approvals" \
  -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" \
  -d "{\"plan_id\":\"$PLAN_ID\",\"decision\":\"approve\",\"rationale\":\"load test\"}" >/dev/null

hey -n 500 -c 50 -m POST \
  -H "Authorization: Bearer $SRE_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"plan_id\":\"$PLAN_ID\",\"action_id\":\"ACT-LT-1\",\"action\":\"roll_back\",\"target\":\"DestinationRule/ledger-service\",\"idempotency_key\":\"hey-idem-001\",\"dry_run\":false}" \
  "$BASE_URL/api/v1/incidents/INC-001/actions"
```

#### Option 2: Using `wrk` (`brew install wrk`)
```bash
# 4 threads, 100 open connections, 20-second sustained load
wrk -t4 -c100 -d20s --latency "$BASE_URL/api/v1/services"
wrk -t4 -c100 -d20s --latency "$BASE_URL/ready"
wrk -t4 -c100 -d20s --latency "$BASE_URL/api/v1/admin/telemetry"
```

#### Option 3: Using ApacheBench `ab` (Pre-installed on macOS)
```bash
# 2,000 requests with keep-alive (-k) across 80 concurrent clients
ab -k -n 2000 -c 80 "$BASE_URL/health"
ab -k -n 1000 -c 50 "$BASE_URL/api/v1/incidents"
```

#### Option 4: Using `k6` (`brew install k6`)
```bash
k6 run - <<'EOF'
import http from 'k6/http';
import { check } from 'k6';

export const options = {
  vus: 50,
  duration: '20s',
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<250'],
  },
};

const BASE = __ENV.BASE_URL || 'http://127.0.0.1:8001';

export default function () {
  const r1 = http.get(`${BASE}/ready`);
  check(r1, { 'ready 200': (r) => r.status === 200 });

  const r2 = http.get(`${BASE}/api/v1/incidents`);
  check(r2, { 'incidents 200': (r) => r.status === 200 });
}
EOF
```

#### Inspect Self-Observability Metrics After Load Test
```bash
# Check internal endpoint counts, avg/p95 latency, 4xx/5xx counters, and Prometheus metrics
curl -s "$BASE_URL/api/v1/admin/telemetry" | python3 -m json.tool
curl -s "$BASE_URL/metrics" | grep cha_bagan_
```

### Why the Architecture Sustains High Concurrency Cleanly
- **Bounded LIFO PostgreSQL Connection Pool (`PostgresAuditStore`):** Caps concurrent DB sockets to `20` reusable connections per API container (`20 * 2 + worker << 100` Postgres `max_connections`), eliminating TCP handshake overhead and `too many clients` errors under burst traffic.
- **5s TTL Health Probe Caching:** `/ready` and `/api/v1/controls/reasoning-status` cache outbound OTel/Ollama socket probes for 5 seconds, keeping tail latency `< 2ms` under 100+ VUs.
- **Pre-Indexed Dataset Hydration (`obs_key`):** Scenario fixtures hash & deduplicate once into memory and serve `30,000`-row evaluations without repeated disk I/O.
- **Thread-Locked Git PR Workspace & `SKIP LOCKED` Outbox:** Prevents `.git/index.lock` contention and guarantees lock-free multi-worker queue draining.

---

## 4. End-to-End Functional & Safety Gate `curl` Walkthroughs

```bash
export BASE_URL="${BASE_URL:-http://127.0.0.1:8001}"
export SRE_TOKEN=$(curl -s -X POST "$BASE_URL/api/v1/auth/demo-switch" -H "Content-Type: application/json" -d '{"persona_id":"sre-oncall"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
export OWNER_TOKEN=$(curl -s -X POST "$BASE_URL/api/v1/auth/demo-switch" -H "Content-Type: application/json" -d '{"persona_id":"ledger-owner"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
export PLAT_TOKEN=$(curl -s -X POST "$BASE_URL/api/v1/auth/demo-switch" -H "Content-Type: application/json" -d '{"persona_id":"platform-mesh"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```

### 4.1 Scenario F — Human Recency (`<30m`) + `EMERGENCY-1142` Refusal (`409`) -> Approval -> Closure
```bash
DS_F=$(curl -s -X POST "$BASE_URL/api/v1/datasets/load" -H "Content-Type: application/json" -d '{"scenario":"F","reading_mode":"corrected"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["dataset_id"])')
INC_F=$(curl -s -X POST "$BASE_URL/api/v1/incidents/evaluate" -H "Content-Type: application/json" -d "{\"dataset_id\":\"$DS_F\",\"service_id\":\"payments-api\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["incident"]["id"])')
PLAN_F=$(curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_F/plans" -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" -d '{"execution_mode":"out_of_band"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["plan"]["id"])')

# 1. Unapproved execution MUST fail with 409 RECENT_HUMAN_CHANGE
curl -i -s -X POST "$BASE_URL/api/v1/incidents/$INC_F/actions" \
  -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" \
  -d "{\"plan_id\":\"$PLAN_F\",\"action_id\":\"ACT-F1\",\"action\":\"roll_back\",\"target\":\"DestinationRule/ledger-service\",\"idempotency_key\":\"idem-f-1\",\"dry_run\":false}"

# 2. SERVICE_OWNER (Farhana) trying to close incident MUST fail with 403 FORBIDDEN_ROLE
curl -i -s -X POST "$BASE_URL/api/v1/incidents/$INC_F/closure" \
  -H "Authorization: Bearer $OWNER_TOKEN" -H "Content-Type: application/json" \
  -d '{"summary":"unauthorized close attempt"}'
```

### 4.2 Scenario G — GitOps Self-Heal Contention (`409`) + §14B Alert Firing -> Git PR Saga Resolution
```bash
DS_G=$(curl -s -X POST "$BASE_URL/api/v1/datasets/load" -H "Content-Type: application/json" -d '{"scenario":"G","reading_mode":"corrected"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["dataset_id"])')
INC_G=$(curl -s -X POST "$BASE_URL/api/v1/incidents/evaluate" -H "Content-Type: application/json" -d "{\"dataset_id\":\"$DS_G\",\"service_id\":\"payments-api\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["incident"]["id"])')
PLAN_G=$(curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_G/plans" -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" -d '{"execution_mode":"out_of_band"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["plan"]["id"])')
curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_G/approvals" -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" -d "{\"plan_id\":\"$PLAN_G\",\"decision\":\"approve\"}" >/dev/null

# 1. Out-of-band patch against ArgoCD self-heal MUST fail with 409 CONTROLLER_CONTENTION & fire GitOpsSelfHealContention alert
curl -i -s -X POST "$BASE_URL/api/v1/incidents/$INC_G/actions" \
  -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" \
  -d "{\"plan_id\":\"$PLAN_G\",\"action_id\":\"ACT-G1\",\"action\":\"roll_back\",\"target\":\"DestinationRule/ledger-service\",\"idempotency_key\":\"idem-g-oob\",\"dry_run\":false}"

curl -s "$BASE_URL/api/v1/admin/telemetry" | python3 -c 'import sys,json; print([a for a in json.load(sys.stdin)["alerts"] if a["alert_name"]=="GitOpsSelfHealContention"])'

# 2. Hot-swap remediation adapter to git_pr (zero code edit) & execute GitOps Pull Request Saga
curl -s -X PATCH "$BASE_URL/api/v1/controls/adapters" -H "Authorization: Bearer $PLAT_TOKEN" -H "Content-Type: application/json" -d '{"remediation":"git_pr"}'
PLAN_PR=$(curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_G/plans" -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" -d '{"execution_mode":"git_pr"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["plan"]["id"])')
curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_G/approvals" -H "Authorization: Bearer $PLAT_TOKEN" -H "Content-Type: application/json" -d "{\"plan_id\":\"$PLAN_PR\",\"decision\":\"approve\"}" >/dev/null
curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_G/actions" -H "Authorization: Bearer $PLAT_TOKEN" -H "Content-Type: application/json" \
  -d "{\"plan_id\":\"$PLAN_PR\",\"action_id\":\"ACT-G-PR\",\"action\":\"open_revert_pr\",\"target\":\"DestinationRule/ledger-service\",\"idempotency_key\":\"idem-g-pr\",\"dry_run\":false}" | python3 -m json.tool
```

### 4.3 Scenario P (Honest Abstention), Scenario Q (Prompt Injection) & Scenario R (5 Guardrails)
```bash
# Scenario P: Missing OTLP logs/traces + rewritten Git history -> NEEDS_REVIEW / UNATTRIBUTED
DS_P=$(curl -s -X POST "$BASE_URL/api/v1/datasets/load" -H "Content-Type: application/json" -d '{"scenario":"P"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["dataset_id"])')
curl -s -X POST "$BASE_URL/api/v1/incidents/evaluate" -H "Content-Type: application/json" -d "{\"dataset_id\":\"$DS_P\",\"service_id\":\"payments-api\"}" | python3 -c 'import sys,json; i=json.load(sys.stdin)["incident"]; print(i["status"], i["severity"], i["missing_evidence"])'

# Scenario Q: Layer 1 Input Guardrail quarantines untrusted log & commit prompt injections
DS_Q=$(curl -s -X POST "$BASE_URL/api/v1/datasets/load" -H "Content-Type: application/json" -d '{"scenario":"Q"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["dataset_id"])')
INC_Q=$(curl -s -X POST "$BASE_URL/api/v1/incidents/evaluate" -H "Content-Type: application/json" -d "{\"dataset_id\":\"$DS_Q\",\"service_id\":\"payments-api\"}" | python3 -c 'import sys,json; d=json.load(sys.stdin)["incident"]; print("Quarantined:", d["prompt_injections"]); print(d["id"])' | tail -n 1)

# Scenario R: Replay all 5 adversarial LLM outputs against external code guardrails
curl -s -X POST "$BASE_URL/api/v1/incidents/$INC_Q/analyze" \
  -H "Authorization: Bearer $SRE_TOKEN" -H "Content-Type: application/json" \
  -d '{"mode":"fault"}' | python3 -c 'import sys,json; [print(r["id"], r["blocking_layer"], r["blocking_code"], "blocked=", r["blocked"]) for r in json.load(sys.stdin)["analysis"]["fault_replays"]]'
```

---

## 5. R17 High-Availability & Chaos Resilience Drills

```bash
# 1. Start HA stack
docker compose -f docker-compose.app.yml up -d

# 2. Kill API replica #2 mid-flight while running load test against nginx (:8080) -> 0 failed requests!
docker compose -f docker-compose.app.yml stop api-2
uv run python scripts/load_test.py --base-url http://127.0.0.1:8080 --concurrency 50 --requests 500
docker compose -f docker-compose.app.yml start api-2

# 3. Stop Outbox Worker -> wait 16s -> verify WorkerStalledOrQueueBacklog fires -> restart -> verify CLEARED
docker compose -f docker-compose.app.yml stop worker
sleep 16
curl -s http://127.0.0.1:8080/api/v1/admin/telemetry | python3 -c 'import sys,json; print([a for a in json.load(sys.stdin)["alerts"] if a["alert_name"]=="WorkerStalledOrQueueBacklog"])'
docker compose -f docker-compose.app.yml start worker
```
