# Database & Persistence Specification (`db.md`)

**Primary Engine (Runtime & R17 HA):** PostgreSQL 16 (Docker container)  
**Secondary Store (Unit/API Test Adapter):** In-memory `AuditStore` (no SQLite database)
**Timestamp Standard:** All columns use `TIMESTAMPTZ` normalized to `UTC`. Frontend formats all timestamps in `Asia/Dhaka` (`UTC+6`).  
**Design Patterns Enforced:** Event Sourcing + CQRS Projections, Immutable Deduplicated Telemetry, Transactional Outbox, Idempotency Store.

The ordered SQL migrations in [`db/migrations/`](../db/migrations/) are the schema
source of truth. The API applies them at startup under a PostgreSQL advisory lock;
Compose also mounts them as first-initialization scripts. Redis is an optional
cache for model predictions, not part of the persistence schema or a source of
incident state.

---

## 1. Entity-Relationship Overview

```mermaid
erDiagram
    USERS ||--o{ INCIDENT_EVENTS : performs
    TELEMETRY_DATASETS ||--o{ RAW_REQUESTS : contains
    TELEMETRY_DATASETS ||--o{ RAW_METRICS : contains
    TELEMETRY_DATASETS ||--o{ RAW_LOGS : contains
    TELEMETRY_DATASETS ||--o{ RAW_TRACES : contains
    TELEMETRY_DATASETS ||--o{ CHANGE_EVENTS : contains
    TELEMETRY_DATASETS ||--o{ INCIDENTS : triggers
    SLO_CONFIGS ||--o{ ERROR_BUDGETS : governs
    INCIDENTS ||--o{ INCIDENT_EVENTS : logs
    INCIDENTS ||--o{ REMEDIATION_PLANS : owns
    INCIDENTS ||--o{ AGENT_TRAJECTORIES : traces
    INCIDENTS ||--o{ OPERATOR_CORRECTIONS : records
    INCIDENTS ||--o{ LEARNING_FEEDBACK : records
    INCIDENTS ||--o{ IDEMPOTENCY_RECORDS : guards
    INCIDENTS ||--o{ OUTBOX_MESSAGES : dispatches
```

---

## 2. Core PostgreSQL DDL

### 2.1 Auth, Personas & Platform Configuration

```sql
CREATE TABLE users (
    user_id          TEXT PRIMARY KEY,
    email            TEXT NOT NULL UNIQUE,
    display_name     TEXT NOT NULL,
    role             TEXT NOT NULL CHECK (role IN (
                         'SRE_ONCALL',
                         'PLATFORM_ENGINEER',
                         'SERVICE_OWNER',
                         'ENGINEERING_MANAGER',
                         'PLATFORM_ADMIN'
                     )),
    team             TEXT NOT NULL,
    allowed_services JSONB NOT NULL DEFAULT '[]'::jsonb,
    password_hash    TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE services (
    service_id       TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    owning_team      TEXT NOT NULL,
    edge_path        BOOLEAN NOT NULL,
    upstream_deps    JSONB NOT NULL DEFAULT '[]'::jsonb,
    notes            TEXT NOT NULL DEFAULT ''
);

CREATE TABLE slo_configs (
    id               TEXT PRIMARY KEY,
    service_id       TEXT NOT NULL REFERENCES services(service_id),
    measured_at      TEXT NOT NULL,
    objective        DOUBLE PRECISION NOT NULL CHECK (objective > 0.0 AND objective < 1.0),
    window_days      INTEGER NOT NULL CHECK (window_days > 0),
    budgeting_method TEXT NOT NULL CHECK (budgeting_method IN ('occurrences', 'timeslices')),
    lookback_mode    TEXT NOT NULL DEFAULT 'clean_prior_history'
                         CHECK (lookback_mode IN ('clean_prior_history', 'steady_state_projection')),
    latency_threshold_ms DOUBLE PRECISION NOT NULL DEFAULT 300.0,
    latency_objective    DOUBLE PRECISION NOT NULL DEFAULT 0.99,
    min_traffic_rpm      INTEGER NOT NULL DEFAULT 20,
    exclusions_json  JSONB NOT NULL,
    ladder_json      JSONB NOT NULL,
    safety_json      JSONB NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by       TEXT NOT NULL
);

CREATE TABLE runtime_controls (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    kill_switch      BOOLEAN NOT NULL DEFAULT FALSE,
    default_autonomy TEXT NOT NULL DEFAULT 'L1' CHECK (default_autonomy IN ('L0','L1','L2','L3')),
    per_action_json  JSONB NOT NULL,
    active_adapters  JSONB NOT NULL, -- e.g. {"metrics": "fixture|prometheus", "reasoning": "cascade|ollama|openrouter|grok|rules|fault", "remediation": "simulated|git_pr"}
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by       TEXT NOT NULL
);
```

### 2.2 Immutable Deduplicated Telemetry Store (`§8`, `R7`)

All telemetry rows carry a deterministic `obs_key` computed from `(signal_type, entity_id, window_start_utc, content_hash)` so collector outage catch-up (`collector_outage.sh 90`) or repeated replay **never double-counts**. Linking observations to incidents never mutates or deletes rows here.

```sql
CREATE TABLE telemetry_datasets (
    dataset_id       TEXT PRIMARY KEY,          -- e.g. "scenario-A-seed20261203", "sim-fault-001", or "live-otlp-stream"
    telemetry_origin TEXT NOT NULL CHECK (telemetry_origin IN ('measured', 'simulated', 'fixture')),
    origin_label     TEXT GENERATED ALWAYS AS (
                         CASE WHEN telemetry_origin = 'measured' THEN 'MEASURED' ELSE 'SIMULATED' END
                     ) STORED,                  -- UI/API strictly distinguishes [MEASURED] vs [SIMULATED]
    source_kind      TEXT NOT NULL CHECK (source_kind IN ('part1_compact', 'part1_corrected', 'part2_advanced', 'part2_variant', 'fault_injection', 'live_otlp')),
    scenario_code    TEXT,
    seed             BIGINT,
    reading_mode     TEXT NOT NULL CHECK (reading_mode IN ('part1', 'corrected', 'live')),
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    context_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    ingested_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE raw_requests (
    id               TEXT NOT NULL,             -- derived REQ-00001..N
    dataset_id       TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    obs_key          TEXT NOT NULL,
    ts_utc           TIMESTAMPTZ NOT NULL,
    route            TEXT NOT NULL,
    service_id       TEXT NOT NULL,
    outcome          TEXT NOT NULL CHECK (outcome IN ('success', 'error')),
    attempt_number   INTEGER NOT NULL CHECK (attempt_number >= 1),
    is_canary        BOOLEAN NOT NULL DEFAULT FALSE,
    mesh_rejected    BOOLEAN NOT NULL DEFAULT FALSE,
    latency_ms       INTEGER NOT NULL CHECK (latency_ms >= 0),
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX idx_raw_req_dataset_ts ON raw_requests (dataset_id, ts_utc);
CREATE INDEX idx_raw_req_flags ON raw_requests (dataset_id, service_id, is_canary, mesh_rejected, attempt_number);

CREATE TABLE raw_metrics (
    id               TEXT NOT NULL,
    dataset_id       TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    obs_key          TEXT NOT NULL,
    metric_name      TEXT NOT NULL,
    metric_type      TEXT NOT NULL CHECK (metric_type IN ('counter', 'gauge', 'histogram_bucket', 'histogram_count')),
    labels_json      JSONB NOT NULL,
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    value_scalar     DOUBLE PRECISION,
    series_points    JSONB,                     -- 72h array of {ts_utc, value_or_null}
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX idx_raw_metrics_name ON raw_metrics (dataset_id, metric_name);
CREATE INDEX idx_raw_metrics_labels_gin ON raw_metrics USING GIN (labels_json);

CREATE TABLE raw_logs (
    id               TEXT NOT NULL,
    dataset_id       TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    obs_key          TEXT NOT NULL,
    ts_utc           TIMESTAMPTZ NOT NULL,
    service_id       TEXT NOT NULL,
    level            TEXT NOT NULL,
    message          TEXT NOT NULL,
    trace_id         TEXT,
    request_id       TEXT,
    response_flags   TEXT,
    reporter         TEXT,
    upstream_cluster TEXT,
    attributes_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX idx_raw_logs_trace ON raw_logs (dataset_id, trace_id);
CREATE INDEX idx_raw_logs_svc_ts ON raw_logs (dataset_id, service_id, ts_utc DESC);

CREATE TABLE raw_traces (
    id               TEXT NOT NULL,
    dataset_id       TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    obs_key          TEXT NOT NULL,
    trace_id         TEXT NOT NULL,
    span_id          TEXT NOT NULL,
    parent_span_id   TEXT,
    service_id       TEXT NOT NULL,
    span_kind        TEXT NOT NULL CHECK (span_kind IN ('SERVER', 'CLIENT', 'INTERNAL')),
    status_code      TEXT NOT NULL,
    start_ts_utc     TIMESTAMPTZ NOT NULL,
    duration_ms      DOUBLE PRECISION NOT NULL,
    attributes_json  JSONB NOT NULL,            -- ACL guarantees normalized http.response.status_code
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX idx_raw_traces_tid ON raw_traces (dataset_id, trace_id);
CREATE INDEX idx_raw_traces_svc ON raw_traces (dataset_id, service_id, span_kind);

CREATE TABLE change_events (
    id               TEXT NOT NULL,
    dataset_id       TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    obs_key          TEXT NOT NULL,
    source           TEXT NOT NULL CHECK (source IN ('git', 'gitops', 'k8s_audit', 'feature_flag')),
    occurred_at      TIMESTAMPTZ NOT NULL,
    merged_at        TIMESTAMPTZ,
    synced_at        TIMESTAMPTZ,
    repository       TEXT,
    path             TEXT,
    object_kind      TEXT,
    object_name      TEXT,
    field            TEXT,
    previous_value   TEXT,
    current_value    TEXT,
    commit_sha       TEXT,
    author           TEXT,
    merged_by        TEXT,
    service_account  TEXT,
    signed           BOOLEAN,
    squash           BOOLEAN,
    message          TEXT,
    is_emergency     BOOLEAN NOT NULL DEFAULT FALSE,
    change_record_id TEXT,
    raw_payload_json JSONB NOT NULL,
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX idx_changes_dataset_time ON change_events (dataset_id, occurred_at DESC);
CREATE INDEX idx_changes_source ON change_events (dataset_id, source);
```

### 2.3 Persistent Error Budgets, Event Sourcing & CQRS Read Projections

```sql
CREATE TABLE error_budgets (
    service_id           TEXT PRIMARY KEY REFERENCES services(service_id),
    slo_id               TEXT NOT NULL REFERENCES slo_configs(id),
    window_days          INTEGER NOT NULL DEFAULT 30,
    total_budget_requests DOUBLE PRECISION NOT NULL,
    consumed_requests    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    remaining_ratio      DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    last_updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Append-only event stream (source of truth for Incident & Audit replay)
CREATE TABLE incident_events (
    seq_id           BIGSERIAL PRIMARY KEY,
    event_id         TEXT NOT NULL UNIQUE,
    entity_id        TEXT NOT NULL,             -- INC-..., PLAN-..., ACT-...
    incident_id      TEXT NOT NULL,
    event_type       TEXT NOT NULL CHECK (event_type IN (
                         'incident_detected', 'indicator_computed', 'cause_attributed',
                         'cause_declined', 'severity_changed', 'plan_proposed',
                         'approval_requested', 'action_executed', 'action_replayed',
                         'action_refused', 'recovery_verified', 'incident_resolved',
                         'incident_escalated', 'incident_reopened',
                         'prompt_injection_detected', 'guardrail_rejected', 'correction_recorded'
                     )),
    actor_id         TEXT NOT NULL,
    actor_role       TEXT NOT NULL,
    payload_json     JSONB NOT NULL,
    note             TEXT NOT NULL,
    occurred_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_events_incident_seq ON incident_events (incident_id, seq_id ASC);
CREATE INDEX idx_events_entity ON incident_events (entity_id, seq_id ASC);

-- CQRS Read Projection (rebuilt deterministically from incident_events)
CREATE TABLE incidents (
    id                    TEXT PRIMARY KEY,
    dataset_id            TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    service_id            TEXT NOT NULL REFERENCES services(service_id),
    telemetry_origin      TEXT NOT NULL CHECK (telemetry_origin IN ('measured', 'simulated', 'fixture')),
    summary               TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN (
                              'DETECTED', 'ATTRIBUTING', 'NEEDS_REVIEW', 'ATTRIBUTED',
                              'PLANNING', 'AWAITING_APPROVAL', 'EXECUTING',
                              'VERIFYING', 'RESOLVED', 'ESCALATED'
                          )),
    processing_state      TEXT NOT NULL,        -- Pipeline progress, kept strictly separate from human decision_state
    decision_state        TEXT NOT NULL,        -- PENDING_HUMAN | CONFIRMED | OVERRIDDEN | REJECTED | ESCALATED | CLOSED
    severity              TEXT NOT NULL CHECK (severity IN ('SEV-1', 'SEV-2', 'SEV-3', 'UNATTRIBUTED')),
    severity_reason       TEXT NOT NULL,
    autonomy_level        TEXT NOT NULL CHECK (autonomy_level IN ('L0','L1','L2','L3')),
    sli_result_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    attributed_cause_json JSONB,
    ruled_out_json        JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_links_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence_gaps_json    JSONB NOT NULL DEFAULT '[]'::jsonb,
    blast_radius_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    cause_removed         BOOLEAN NOT NULL DEFAULT FALSE,
    symptom_resolved      BOOLEAN NOT NULL DEFAULT FALSE,
    error_budget_consumed DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    error_budget_remaining DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    recurrence_of_id      TEXT REFERENCES incidents(id),
    reopened_count        INTEGER NOT NULL DEFAULT 0,
    version               INTEGER NOT NULL DEFAULT 1, -- Optimistic concurrency control
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at             TIMESTAMPTZ
);
CREATE INDEX idx_incidents_status_sev ON incidents (status, severity, updated_at DESC);
CREATE INDEX idx_incidents_service ON incidents (service_id, created_at DESC);

CREATE TABLE remediation_plans (
    id                 TEXT PRIMARY KEY,
    incident_id        TEXT NOT NULL REFERENCES incidents(id),
    ladder_level       TEXT NOT NULL CHECK (ladder_level IN (
                           'retry_with_backoff', 'refresh', 'circuit_break',
                           'fall_back', 'roll_back', 'quarantine', 'escalate'
                       )),
    actions_json       JSONB NOT NULL,
    idempotency_class  TEXT NOT NULL CHECK (idempotency_class IN ('idempotent', 'non-idempotent', 'irreversible')),
    reversibility      TEXT NOT NULL CHECK (reversibility IN ('reversible', 'irreversible')),
    blast_radius_json  JSONB NOT NULL,
    safety_chain_json  JSONB NOT NULL,          -- Per-guard pass/refusal audit trail
    requires_approval  BOOLEAN NOT NULL,
    approval_state     TEXT NOT NULL CHECK (approval_state IN ('NOT_REQUIRED', 'PENDING', 'APPROVED', 'EDITED_APPROVED', 'REJECTED', 'TIMED_OUT', 'BLOCKED')),
    approved_by        TEXT,
    approval_rationale TEXT,
    approval_expires_at TIMESTAMPTZ,
    saga_state_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_plans_incident ON remediation_plans (incident_id, created_at DESC);
```

### 2.4 Idempotency, Transactional Outbox, Trajectories, Corrections & Meta-Telemetry

```sql
CREATE TABLE idempotency_records (
    idempotency_key TEXT PRIMARY KEY,
    incident_id     TEXT NOT NULL REFERENCES incidents(id),
    action_id       TEXT,
    actor_id        TEXT NOT NULL,
    request_hash    TEXT NOT NULL,
    status_code     INTEGER NOT NULL,
    response_json   JSONB NOT NULL,
    replay_count    INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_replayed_at TIMESTAMPTZ
);

-- Written in the SAME DB transaction as incident_events & state updates
CREATE TABLE outbox_messages (
    id              BIGSERIAL PRIMARY KEY,
    message_id      TEXT NOT NULL UNIQUE,
    aggregate_id    TEXT NOT NULL,
    topic           TEXT NOT NULL CHECK (topic IN ('run_agent', 'execute_action', 'open_revert_pr', 'verify_recovery', 'notify')),
    payload_json    JSONB NOT NULL,
    status          TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'IN_FLIGHT', 'DONE', 'DEAD_LETTER')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    max_attempts    INTEGER NOT NULL DEFAULT 3, -- Never retry indefinitely (R6)
    locked_by       TEXT,
    locked_until    TIMESTAMPTZ,
    last_error      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMPTZ
);
CREATE INDEX idx_outbox_poll ON outbox_messages (status, locked_until, created_at) WHERE status IN ('PENDING', 'IN_FLIGHT');

CREATE TABLE agent_trajectories (
    step_id                  TEXT PRIMARY KEY,
    incident_id              TEXT NOT NULL REFERENCES incidents(id),
    step_index               INTEGER NOT NULL,
    agent_role               TEXT NOT NULL,
    provider_used            TEXT NOT NULL,     -- ollama | openrouter | grok | rules | fault
    input_digest             TEXT NOT NULL,
    reasoning_summary        TEXT NOT NULL,
    tool_name                TEXT NOT NULL,
    arguments_json           JSONB NOT NULL,
    result_json              JSONB NOT NULL,
    guardrail_decisions_json JSONB NOT NULL,    -- [{layer, passed, reason, detail}]
    duration_ms              INTEGER NOT NULL,
    tokens_used              INTEGER NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (incident_id, step_index)
);

CREATE TABLE operator_corrections (
    correction_id        TEXT PRIMARY KEY,
    incident_id          TEXT NOT NULL REFERENCES incidents(id),
    correction_type      TEXT NOT NULL CHECK (correction_type IN ('attribution', 'plan', 'severity')),
    service_id           TEXT NOT NULL,
    signal_signature     TEXT NOT NULL,         -- e.g. "UO:source:payments-api->ledger-service"
    original_json        JSONB NOT NULL,
    corrected_json       JSONB NOT NULL,
    rationale            TEXT NOT NULL,
    actor_id             TEXT NOT NULL,
    actor_role           TEXT NOT NULL,
    times_reused         INTEGER NOT NULL DEFAULT 0,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_corrections_sig ON operator_corrections (signal_signature, created_at DESC);

-- Explicit operator review labels used for R14 calibration reporting.
CREATE TABLE learning_feedback (
    feedback_id          TEXT PRIMARY KEY,
    incident_id          TEXT NOT NULL REFERENCES incidents(id),
    service_id           TEXT NOT NULL,
    signal_signature     TEXT NOT NULL,
    attribution_correct  BOOLEAN,
    correct_abstention   BOOLEAN,
    evidence_path_valid  BOOLEAN,
    correction_id        TEXT,
    feedback_json        JSONB NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_learning_feedback_signature
    ON learning_feedback (signal_signature, created_at DESC);

CREATE TABLE platform_alerts (
    alert_id         TEXT PRIMARY KEY,
    alert_name       TEXT NOT NULL CHECK (alert_name IN ('SLOBurnThresholdExceeded', 'WorkerStalledOrQueueBacklog', 'GitOpsSelfHealContention', 'TelemetryScrapeGapNoData')),
    state            TEXT NOT NULL CHECK (state IN ('FIRING', 'CLEARED')),
    service_id       TEXT,
    incident_id      TEXT,
    condition_text   TEXT NOT NULL,
    observation_win  TEXT NOT NULL,
    recovery_cond    TEXT NOT NULL,
    evidence_json    JSONB NOT NULL,
    fired_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    cleared_at       TIMESTAMPTZ
);

CREATE TABLE worker_heartbeats (
    worker_id        TEXT PRIMARY KEY,          -- Dead-man's switch source (R13)
    last_beat_at     TIMESTAMPTZ NOT NULL,
    queue_depth      INTEGER NOT NULL DEFAULT 0,
    oldest_age_sec   DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    status           TEXT NOT NULL
);
```

---

## 3. Concurrency and in-memory test-store behavior

1. **Multi-Instance Safe Worker Leasing (PostgreSQL):**
   ```sql
   WITH candidate AS (
     SELECT id FROM outbox_messages
     WHERE status = 'PENDING' OR (status = 'IN_FLIGHT' AND locked_until < NOW())
     ORDER BY created_at ASC
     LIMIT 1
     FOR UPDATE SKIP LOCKED
   )
   UPDATE outbox_messages m
   SET status = 'IN_FLIGHT',
       locked_by = :worker_id,
       locked_until = NOW() + INTERVAL '30 seconds',
       attempts = m.attempts + 1
   FROM candidate
   WHERE m.id = candidate.id
   RETURNING m.*;
   ```
   - If the worker is killed mid-step, `locked_until` expires cleanly and the resumed worker re-acquires the job without duplicating executed actions (because the action executor checks `idempotency_records` inside its DB transaction).
2. **State Projection Consistency:** Every write to `incidents` increments `version` and writes its matching `incident_events` record (and any `outbox_messages`) inside **one ACID transaction**.
3. **In-memory test store:** API and unit tests can inject the in-memory `AuditStore`
   for isolated tests. It is not SQLite and is not shared across API processes; use
   PostgreSQL for the multi-instance Docker topology.
4. **R14 feedback:** `operator_corrections` stores reviewed changes that may influence
   later matching decisions. `learning_feedback` stores explicit attribution,
   abstention, and evidence-path review labels for calibration summaries. These are
   operator records, not synthetic model-training labels.
