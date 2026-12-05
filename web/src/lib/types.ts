export interface Persona {
  persona_id: string;
  user_id: string;
  email: string;
  display_name: string;
  role: string;
  team: string;
  allowed_services: string[];
  quick_toggle: boolean;
}

export interface ServiceInfo {
  id: string;
  name: string;
  owning_team: string;
  edge_path: boolean;
  upstreams: string[];
}

export interface TransactionCounts {
  pending: number;
  stuck: number;
  failed: number;
  recovered: number;
}

export interface DatasetSummary {
  dataset_id: string;
  title: string;
  scenario_code: string | null;
  source_kind: string | null;
  origin: "measured" | "simulated" | "fixture" | string;
  origin_badge: "MEASURED" | "SIMULATED" | string;
  service_id: string | null;
  merchant_id: string | null;
  transactions?: TransactionCounts | null;
}

export interface ExclusionCounterfactual {
  rule_id: string;
  enabled: boolean;
  removed_count: number;
  error_rate_without_rule: number;
  burn_rate_without_rule: number;
  explanation: string;
}

export interface BurnTierEvaluation {
  tier: number;
  threshold: number;
  long_minutes: number;
  short_minutes: number;
  long_burn: number;
  short_burn: number;
  triggered: boolean;
  action: string;
}

export interface MerchantBreach {
  merchant: string;
  total_last_2h: number;
  errors_last_2h: number;
  error_rate: number;
}

export interface SLISummary {
  dataset_id: string;
  service_id: string;
  evaluation_path?: string;
  lookback_mode: string;
  budgeting_method: string;
  objective: number;
  raw_total: number;
  raw_errors: number;
  raw_error_rate?: number;
  user_visible_total: number;
  user_visible_errors: number;
  user_visible_error_rate: number;
  sli_value?: number;
  canary_total?: number;
  canary_errors?: number;
  canary_error_rate?: number;
  shed_total?: number;
  shed_rate?: number;
  retry_total?: number;
  exclusions_applied?: Record<string, ExclusionCounterfactual>;
  internal_error_rate: number;
  amplification_factor: number;
  load_amplification: number;
  burn_rate_5m_single: number;
  burn_rate_long: number;
  burn_rate_short: number;
  budget_consumed_ratio: number;
  budget_remaining_ratio: number;
  p99_latency_ms: number;
  latency_sli_ok?: boolean;
  latency_degraded_before_503?: boolean;
  active_tier: number | null;
  low_traffic_suppressed?: boolean;
  low_traffic_routes?: Array<{ route: string; code?: string; count: number; error: boolean }>;
  scrape_gap_detected?: boolean;
  scrape_gap_minutes?: number;
  counter_resets_detected?: number;
  merchant_breaches?: Record<string, MerchantBreach>;
  tier_evaluations?: BurnTierEvaluation[];
}

export interface EvidenceItem {
  id: string;
  signal_type?: "metric" | "log" | "trace" | "change" | string;
  kind?: string;
  summary: string;
  query_hint?: string;
  trace_id?: string | null;
  attributes?: Record<string, unknown>;
}

export interface CorrelationReport {
  joined_traces?: number;
  orphan_client_spans?: string[];
  broken_traceparent_spans?: string[];
  dangling_parent_spans?: string[];
  detected_failure_modes: string[];
  evidence_items: EvidenceItem[];
  evidence_gaps: string[];
  pipeline_faults_detected?: string[];
  response_flag_counts: Record<string, number>;
  reporter_breakdown?: Record<string, number>;
  affected_upstreams: string[];
  affected_routes: string[];
  affected_pods: string[];
  queries_executed?: Record<string, string>;
}

export interface AttributedCause {
  object_kind: string;
  object_name: string;
  field_path: string;
  previous_value: string | null;
  current_value: string | null;
  change_event_id: string;
  ruled_out: string[];
  evidence_ids: string[];
  narrative: string;
  evidence_gaps?: string[];
}

export interface AttributionCandidate {
  change_id: string;
  source: string;
  object_label: string;
  field_path: string;
  previous_value: string | null;
  current_value: string | null;
  score: number;
  supporting_signals: string[];
  contradicting_signals: string[];
  actor_details: string;
  learning_adjustment?: number;
  learning_correction_ids?: string[];
}

export interface ReasoningAttempt {
  provider: string;
  model: string;
  status: string;
  reason: string;
  latency_ms: number;
}

export interface GuardrailCheck {
  layer: string;
  passed: boolean;
  code: string;
  reason: string;
}

export interface ReasoningTrace {
  provider_used: string;
  model_used: string;
  mode: string;
  blocked_by_guardrails: boolean;
  escalated?: boolean;
  cascade_attempts: ReasoningAttempt[];
  structured_proposal: Record<string, unknown> | null;
  guardrail_checks: GuardrailCheck[];
  agent_pipeline?: {
    run_status: "ready_for_review" | "needs_review" | "blocked";
    recommendation: string;
    confidence: string;
    phases: Array<{
      key: string;
      label: string;
      status: string;
      summary: string;
      evidence_ids: string[];
      duration_ms: number;
    }>;
    notes: string[];
  };
  fault_replays?: Array<{
    id: string;
    fault: string;
    expected_guardrail: string;
    blocked: boolean;
    blocking_layer?: string;
    blocking_code?: string;
    escalated?: boolean;
    reason: string;
  }>;
  prior_corrections_applied?: string[];
  origin_badge?: string;
}

export interface IncidentRecord {
  id: string;
  dataset_id: string;
  service_id: string;
  origin: string;
  origin_badge: "MEASURED" | "SIMULATED" | string;
  status: string;
  processing_state: string;
  decision_state: string;
  severity: string;
  severity_reason: string;
  certainty_level: string;
  autonomy_level: string;
  incident_recommended: boolean;
  sli_summary: SLISummary;
  correlation: CorrelationReport;
  attributed_cause: AttributedCause | null;
  ruled_out: string[];
  ranked_candidates?: AttributionCandidate[];
  root_cause_ml_advisory?: {
    status: string;
    advisory_only: boolean;
    training_data_origin?: string;
    model?: string;
    model_version?: string;
    ranked_candidates: Array<{
      candidate_id?: string;
      source?: string;
      object_label?: string;
      field_path?: string;
      rule_score?: number;
      original_rank: number;
      model_rank: number;
      model_probability: number;
      supporting_signals: string[];
    }>;
  };
  sources_searched: string[];
  missing_evidence: string[];
  blast_radius: {
    affected_services: string[];
    affected_routes: string[];
    affected_pods: string[];
    affected_merchants: string[];
    mesh_mode: string;
    internal_error_rate: number;
    user_visible_error_rate: number;
    retry_amplification_factor: number;
    load_amplification: number;
    alert_storm_services_count?: number;
    alert_storm_services?: string[];
  };
  prompt_injections: Array<{ source_id: string; signal: string; matched: string }>;
  reasoning_trace: ReasoningTrace | null;
  latest_plan_id?: string;
  cause_removed: boolean;
  symptom_resolved: boolean;
  recovery_verified: boolean;
  error_budget_consumed: number;
  error_budget_remaining: number;
  transactions: TransactionCounts | null;
  closures: Array<{ closed_by: string; closed_at: string; summary: string; budget_consumed: number }>;
  reopened_count: number;
  created_at: string;
  updated_at: string;
  closed_at?: string;
}

export interface PlanRecord {
  id: string;
  incident_id: string;
  ladder_level: string;
  execution_mode: string;
  patch_plan: Record<string, unknown>;
  actions?: Array<Record<string, unknown>>;
  chosen_action: Record<string, unknown>;
  idempotency_class: string;
  reversibility: string;
  safety_chain: Array<{ guard_name: string; passed: boolean; reason: string }>;
  blocking_guard: string | null;
  blocking_reason: string | null;
  impact_estimate: {
    expected_latency_delta_ms: number;
    expected_error_budget_recovery_pct: number;
    potentially_affected_services: string[];
    estimated_recoverable_transactions: number;
    side_effects_and_risks: string[];
    origin_badge: string;
  };
  requires_approval: boolean;
  approval_state: string;
  approved_by: string | null;
  approval_rationale?: string;
  created_at?: string;
}

export interface AuditEvent {
  event_id: string;
  entity_id: string;
  incident_id: string;
  event_type: string;
  actor: string;
  timestamp: string;
  note: string;
  payload: Record<string, unknown>;
}

export interface ObservationBundle {
  dataset_id: string;
  origin: string;
  origin_badge: string;
  requests_total: number;
  requests: Array<Record<string, unknown>>;
  metrics: Array<{
    id: string;
    name: string;
    type: string;
    labels: Record<string, string>;
    value_scalar: number | null;
    points_count: number;
    origin_badge: string;
  }>;
  logs: Array<{
    id: string;
    ts_utc: string;
    service_id: string;
    level: string;
    message: string;
    trace_id?: string | null;
    response_flags?: string | null;
    reporter?: string | null;
    attributes?: Record<string, unknown>;
  }>;
  spans: Array<{
    id: string;
    trace_id: string;
    span_id: string;
    parent_span_id?: string | null;
    service_id: string;
    span_kind: string;
    status_code: string;
    duration_ms: number;
    attributes?: Record<string, unknown>;
  }>;
  queries_executed: Record<string, string>;
}

export interface TimelinePoint {
  ts: string;
  label: string;
  raw_error_rate: number;
  user_visible_error_rate: number;
  p99_latency_ms: number;
  requests: number;
  scrape_gap: boolean;
  counter_reset: boolean;
}

export interface TimelineChangeMarker {
  id: string;
  source: string;
  object_label: string;
  field_path?: string | null;
  occurred_at: string;
  synced_at?: string | null;
  is_emergency: boolean;
  is_attributed_cause: boolean;
  summary: string;
}

export interface IncidentTimelineSeries {
  incident_id: string;
  dataset_id: string;
  origin_badge: string;
  resolution: string;
  points: TimelinePoint[];
  change_markers: TimelineChangeMarker[];
}

export interface RevisionRecord {
  id: string;
  source: string;
  occurred_at: string;
  merged_at?: string | null;
  synced_at?: string | null;
  repository?: string | null;
  path?: string | null;
  object_kind?: string | null;
  object_name?: string | null;
  field_path?: string | null;
  previous_value?: string | null;
  current_value?: string | null;
  commit_sha?: string | null;
  author?: string | null;
  merged_by?: string | null;
  service_account?: string | null;
  signed?: boolean | null;
  squash?: boolean | null;
  message: string;
  is_emergency: boolean;
  change_record_id?: string | null;
}
