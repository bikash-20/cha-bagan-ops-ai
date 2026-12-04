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

export interface SLISummary {
  dataset_id: string;
  service_id: string;
  lookback_mode: string;
  budgeting_method: string;
  objective: number;
  raw_total: number;
  raw_errors: number;
  user_visible_total: number;
  user_visible_errors: number;
  canary_total?: number;
  canary_errors?: number;
  canary_error_rate?: number;
  shed_total?: number;
  shed_rate?: number;
  exclusions_applied?: Record<
    string,
    {
      rule_id: string;
      enabled: boolean;
      removed_count: number;
      error_rate_without_rule: number;
      burn_rate_without_rule: number;
      explanation: string;
    }
  >;
  internal_error_rate: number;
  user_visible_error_rate: number;
  amplification_factor: number;
  load_amplification: number;
  burn_rate_5m_single: number;
  burn_rate_long: number;
  burn_rate_short: number;
  budget_consumed_ratio: number;
  budget_remaining_ratio: number;
  p99_latency_ms: number;
  active_tier: number | null;
  low_traffic_suppressed?: boolean;
  merchant_breaches?: Record<string, unknown>;
  tier_evaluations?: Array<{
    tier: number;
    threshold: number;
    long_minutes: number;
    short_minutes: number;
    long_burn: number;
    short_burn: number;
    triggered: boolean;
    action: string;
  }>;
}

export interface EvidenceItem {
  id: string;
  kind: string;
  summary: string;
  response_flags?: string | null;
  reporter?: string | null;
}

export interface CorrelationReport {
  detected_failure_modes: string[];
  evidence_items: EvidenceItem[];
  evidence_gaps: string[];
  response_flag_counts: Record<string, number>;
  affected_upstreams: string[];
  affected_routes: string[];
  affected_pods: string[];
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
  cascade_attempts: ReasoningAttempt[];
  structured_proposal: Record<string, unknown> | null;
  guardrail_checks: GuardrailCheck[];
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
  ranked_candidates?: Array<Record<string, unknown>>;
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
}

export interface PlanRecord {
  id: string;
  incident_id: string;
  ladder_level: string;
  execution_mode: string;
  patch_plan: Record<string, unknown>;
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
