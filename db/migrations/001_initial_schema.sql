-- CHA-BAGAN OPS AI PostgreSQL Initial Schema (001)
-- Canonical timestamps stored in UTC (TIMESTAMPTZ); display in BST (UTC+6).

CREATE TABLE IF NOT EXISTS users (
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

CREATE TABLE IF NOT EXISTS services (
    service_id       TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    owning_team      TEXT NOT NULL,
    edge_path        BOOLEAN NOT NULL,
    upstream_deps    JSONB NOT NULL DEFAULT '[]'::jsonb,
    notes            TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS slo_configs (
    id                   TEXT PRIMARY KEY,
    service_id           TEXT NOT NULL REFERENCES services(service_id),
    measured_at          TEXT NOT NULL,
    objective            DOUBLE PRECISION NOT NULL CHECK (objective > 0.0 AND objective < 1.0),
    window_days          INTEGER NOT NULL CHECK (window_days > 0),
    budgeting_method     TEXT NOT NULL CHECK (budgeting_method IN ('occurrences', 'timeslices')),
    lookback_mode        TEXT NOT NULL DEFAULT 'clean_prior_history'
                             CHECK (lookback_mode IN ('clean_prior_history', 'steady_state_projection')),
    latency_threshold_ms DOUBLE PRECISION NOT NULL DEFAULT 300.0,
    latency_objective    DOUBLE PRECISION NOT NULL DEFAULT 0.99,
    min_traffic_rpm      INTEGER NOT NULL DEFAULT 20,
    exclusions_json      JSONB NOT NULL,
    ladder_json          JSONB NOT NULL,
    safety_json          JSONB NOT NULL,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runtime_controls (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    kill_switch      BOOLEAN NOT NULL DEFAULT FALSE,
    default_autonomy TEXT NOT NULL DEFAULT 'L1' CHECK (default_autonomy IN ('L0','L1','L2','L3')),
    per_action_json  JSONB NOT NULL,
    active_adapters  JSONB NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_datasets (
    dataset_id       TEXT PRIMARY KEY,
    telemetry_origin TEXT NOT NULL CHECK (telemetry_origin IN ('measured', 'simulated', 'fixture')),
    origin_label     TEXT GENERATED ALWAYS AS (
                         CASE WHEN telemetry_origin = 'measured' THEN 'MEASURED' ELSE 'SIMULATED' END
                     ) STORED,
    source_kind      TEXT NOT NULL CHECK (source_kind IN (
                         'part1_compact', 'part1_corrected', 'part2_advanced',
                         'part2_variant', 'fault_injection', 'live_otlp'
                     )),
    scenario_code    TEXT,
    seed             BIGINT,
    reading_mode     TEXT NOT NULL CHECK (reading_mode IN ('part1', 'corrected', 'live')),
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    context_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    ingested_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw_requests (
    id               TEXT NOT NULL,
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
CREATE INDEX IF NOT EXISTS idx_raw_req_dataset_ts ON raw_requests (dataset_id, ts_utc);
CREATE INDEX IF NOT EXISTS idx_raw_req_flags ON raw_requests (dataset_id, service_id, is_canary, mesh_rejected, attempt_number);

CREATE TABLE IF NOT EXISTS raw_metrics (
    id               TEXT NOT NULL,
    dataset_id       TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    obs_key          TEXT NOT NULL,
    metric_name      TEXT NOT NULL,
    metric_type      TEXT NOT NULL CHECK (metric_type IN ('counter', 'gauge', 'histogram_bucket', 'histogram_count')),
    labels_json      JSONB NOT NULL,
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    value_scalar     DOUBLE PRECISION,
    series_points    JSONB,
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX IF NOT EXISTS idx_raw_metrics_name ON raw_metrics (dataset_id, metric_name);
CREATE INDEX IF NOT EXISTS idx_raw_metrics_labels_gin ON raw_metrics USING GIN (labels_json);

CREATE TABLE IF NOT EXISTS raw_logs (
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
CREATE INDEX IF NOT EXISTS idx_raw_logs_trace ON raw_logs (dataset_id, trace_id);
CREATE INDEX IF NOT EXISTS idx_raw_logs_svc_ts ON raw_logs (dataset_id, service_id, ts_utc DESC);

CREATE TABLE IF NOT EXISTS raw_traces (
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
    attributes_json  JSONB NOT NULL,
    PRIMARY KEY (dataset_id, id),
    UNIQUE (dataset_id, obs_key)
);
CREATE INDEX IF NOT EXISTS idx_raw_traces_tid ON raw_traces (dataset_id, trace_id);
CREATE INDEX IF NOT EXISTS idx_raw_traces_svc ON raw_traces (dataset_id, service_id, span_kind);

CREATE TABLE IF NOT EXISTS change_events (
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
CREATE INDEX IF NOT EXISTS idx_changes_dataset_time ON change_events (dataset_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_changes_source ON change_events (dataset_id, source);

CREATE TABLE IF NOT EXISTS error_budgets (
    service_id            TEXT PRIMARY KEY REFERENCES services(service_id),
    slo_id                TEXT NOT NULL REFERENCES slo_configs(id),
    window_days           INTEGER NOT NULL DEFAULT 30,
    total_budget_requests DOUBLE PRECISION NOT NULL,
    consumed_requests     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    remaining_ratio       DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    last_updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS incident_events (
    seq_id           BIGSERIAL PRIMARY KEY,
    event_id         TEXT NOT NULL UNIQUE,
    entity_id        TEXT NOT NULL,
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
CREATE INDEX IF NOT EXISTS idx_events_incident_seq ON incident_events (incident_id, seq_id ASC);
CREATE INDEX IF NOT EXISTS idx_events_entity ON incident_events (entity_id, seq_id ASC);

CREATE TABLE IF NOT EXISTS incidents (
    id                     TEXT PRIMARY KEY,
    dataset_id             TEXT NOT NULL REFERENCES telemetry_datasets(dataset_id),
    service_id             TEXT NOT NULL REFERENCES services(service_id),
    telemetry_origin       TEXT NOT NULL CHECK (telemetry_origin IN ('measured', 'simulated', 'fixture')),
    summary                TEXT NOT NULL,
    status                 TEXT NOT NULL CHECK (status IN (
                               'DETECTED', 'ATTRIBUTING', 'NEEDS_REVIEW', 'ATTRIBUTED',
                               'PLANNING', 'AWAITING_APPROVAL', 'EXECUTING',
                               'VERIFYING', 'RESOLVED', 'ESCALATED'
                           )),
    processing_state       TEXT NOT NULL,
    decision_state         TEXT NOT NULL,
    severity               TEXT NOT NULL CHECK (severity IN ('SEV-1', 'SEV-2', 'SEV-3', 'UNATTRIBUTED')),
    severity_reason        TEXT NOT NULL,
    autonomy_level         TEXT NOT NULL CHECK (autonomy_level IN ('L0','L1','L2','L3')),
    sli_result_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
    attributed_cause_json  JSONB,
    ruled_out_json         JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_links_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence_gaps_json     JSONB NOT NULL DEFAULT '[]'::jsonb,
    blast_radius_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
    cause_removed          BOOLEAN NOT NULL DEFAULT FALSE,
    symptom_resolved       BOOLEAN NOT NULL DEFAULT FALSE,
    error_budget_consumed  DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    error_budget_remaining DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    recurrence_of_id       TEXT REFERENCES incidents(id),
    reopened_count         INTEGER NOT NULL DEFAULT 0,
    version                INTEGER NOT NULL DEFAULT 1,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at              TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_incidents_status_sev ON incidents (status, severity, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_incidents_service ON incidents (service_id, created_at DESC);

CREATE TABLE IF NOT EXISTS remediation_plans (
    id                  TEXT PRIMARY KEY,
    incident_id         TEXT NOT NULL REFERENCES incidents(id),
    ladder_level        TEXT NOT NULL CHECK (ladder_level IN (
                            'retry_with_backoff', 'refresh', 'circuit_break',
                            'fall_back', 'roll_back', 'quarantine', 'escalate'
                        )),
    actions_json        JSONB NOT NULL,
    idempotency_class   TEXT NOT NULL CHECK (idempotency_class IN ('idempotent', 'non-idempotent', 'irreversible')),
    reversibility       TEXT NOT NULL CHECK (reversibility IN ('reversible', 'irreversible')),
    blast_radius_json   JSONB NOT NULL,
    safety_chain_json   JSONB NOT NULL,
    impact_sim_json     JSONB,
    requires_approval   BOOLEAN NOT NULL,
    approval_state      TEXT NOT NULL CHECK (approval_state IN ('NOT_REQUIRED', 'PENDING', 'APPROVED', 'EDITED_APPROVED', 'REJECTED', 'TIMED_OUT', 'BLOCKED')),
    approved_by         TEXT,
    approval_rationale  TEXT,
    approval_expires_at TIMESTAMPTZ,
    saga_state_json     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_plans_incident ON remediation_plans (incident_id, created_at DESC);

CREATE TABLE IF NOT EXISTS idempotency_records (
    idempotency_key  TEXT PRIMARY KEY,
    incident_id      TEXT NOT NULL REFERENCES incidents(id),
    action_id        TEXT,
    actor_id         TEXT NOT NULL,
    request_hash     TEXT NOT NULL,
    status_code      INTEGER NOT NULL,
    response_json    JSONB NOT NULL,
    replay_count     INTEGER NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_replayed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS outbox_messages (
    id           BIGSERIAL PRIMARY KEY,
    message_id   TEXT NOT NULL UNIQUE,
    aggregate_id TEXT NOT NULL,
    topic        TEXT NOT NULL CHECK (topic IN ('run_agent', 'execute_action', 'open_revert_pr', 'verify_recovery', 'notify')),
    payload_json JSONB NOT NULL,
    status       TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'IN_FLIGHT', 'DONE', 'DEAD_LETTER')),
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    locked_by    TEXT,
    locked_until TIMESTAMPTZ,
    last_error   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_outbox_poll ON outbox_messages (status, locked_until, created_at) WHERE status IN ('PENDING', 'IN_FLIGHT');

CREATE TABLE IF NOT EXISTS agent_trajectories (
    step_id                  TEXT PRIMARY KEY,
    incident_id              TEXT NOT NULL REFERENCES incidents(id),
    step_index               INTEGER NOT NULL,
    agent_role               TEXT NOT NULL,
    provider_used            TEXT NOT NULL,
    input_digest             TEXT NOT NULL,
    reasoning_summary        TEXT NOT NULL,
    tool_name                TEXT NOT NULL,
    arguments_json           JSONB NOT NULL,
    result_json              JSONB NOT NULL,
    guardrail_decisions_json JSONB NOT NULL,
    duration_ms              INTEGER NOT NULL,
    tokens_used              INTEGER NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (incident_id, step_index)
);

CREATE TABLE IF NOT EXISTS operator_corrections (
    correction_id    TEXT PRIMARY KEY,
    incident_id      TEXT NOT NULL REFERENCES incidents(id),
    correction_type  TEXT NOT NULL CHECK (correction_type IN ('attribution', 'plan', 'severity')),
    service_id       TEXT NOT NULL,
    signal_signature TEXT NOT NULL,
    original_json    JSONB NOT NULL,
    corrected_json   JSONB NOT NULL,
    rationale        TEXT NOT NULL,
    actor_id         TEXT NOT NULL,
    actor_role       TEXT NOT NULL,
    times_reused     INTEGER NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_corrections_sig ON operator_corrections (signal_signature, created_at DESC);

CREATE TABLE IF NOT EXISTS learning_feedback (
    feedback_id          TEXT PRIMARY KEY,
    incident_id          TEXT NOT NULL REFERENCES incidents(id),
    service_id           TEXT NOT NULL,
    signal_signature     TEXT NOT NULL,
    attribution_correct BOOLEAN,
    correct_abstention  BOOLEAN,
    evidence_path_valid BOOLEAN,
    correction_id        TEXT,
    feedback_json        JSONB NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_learning_feedback_signature
    ON learning_feedback (signal_signature, created_at DESC);

CREATE TABLE IF NOT EXISTS platform_alerts (
    alert_id        TEXT PRIMARY KEY,
    alert_name      TEXT NOT NULL CHECK (alert_name IN ('SLOBurnThresholdExceeded', 'WorkerStalledOrQueueBacklog', 'GitOpsSelfHealContention', 'TelemetryScrapeGapNoData')),
    state           TEXT NOT NULL CHECK (state IN ('FIRING', 'CLEARED')),
    service_id      TEXT,
    incident_id     TEXT,
    condition_text  TEXT NOT NULL,
    observation_win TEXT NOT NULL,
    recovery_cond   TEXT NOT NULL,
    evidence_json   JSONB NOT NULL,
    fired_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    cleared_at      TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS worker_heartbeats (
    worker_id      TEXT PRIMARY KEY,
    last_beat_at   TIMESTAMPTZ NOT NULL,
    queue_depth    INTEGER NOT NULL DEFAULT 0,
    oldest_age_sec DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    status         TEXT NOT NULL
);
