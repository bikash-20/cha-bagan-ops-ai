# CHA-BAGAN OPS AI Domain Glossary

Canonical terminology for the Kolapata Pay service-mesh incident platform. Every module, seam, database table, API payload, and UI view uses these terms verbatim and avoids listed synonyms.

## Language

### Core Signals & Telemetry

**Observation**:
A single immutable measurement of one entity over one moment or window (a request observation, metric series sample, log line, trace span, or change event).
_Avoid_: Alert, event, telemetry item, log entry

**SLI (Service Level Indicator)**:
The measured ratio of successful user-visible requests to total user-visible requests (or qualifying latency share) computed at the edge request path after configured exclusions.
_Avoid_: Uptime, raw error rate, dashboard failure rate

**SLO (Service Level Objective)**:
A service's externalized target reliability threshold, budget window, exclusion specification, and multi-window burn-rate ladder.
_Avoid_: SLA, hardcoded threshold

**ErrorBudget**:
The finite failure allowance implied by `1 - SLO` over the budget window, tracked persistently across restarts and decremented strictly by user-visible failures.
_Avoid_: Allowance, failure quota

**BurnRate**:
The speed at which an ErrorBudget is being spent relative to the objective-permitted failure rate (`observed_error_rate / (1 - objective)`), evaluated across a paired long window and short window (`AND`).
_Avoid_: Spike rate, 5m error rate

**ExclusionRule**:
A composable, config-driven predicate (such as canary route, mesh local rate-limit, or retried attempt) that removes non-user-visible or duplicate-attempt requests from the SLI denominator and records the exact removed count.
_Avoid_: Filter, ignore rule

### Entities & Causality

**EdgeRequestPath**:
The customer-facing synchronous call chain `gateway-edge -> payments-api -> {ledger-service, kyc-service, fx-rates-service}` where user-visible reliability is measured.
_Avoid_: Production path, critical path

**ControlPlaneObject**:
A named Kubernetes or service-mesh configuration entity (such as `DestinationRule/ledger-service`, `VirtualService/payments-to-ledger`, or `Deployment/payments-api`) whose mutable field can cause or remediate an incident.
_Avoid_: Resource, YAML file, config target

**ChangeEvent**:
An immutable configuration or state mutation record ingested from one of four sources: `git`, `gitops`, `k8s_audit`, or `feature_flag`.
_Avoid_: Commit, deploy (too narrow — covers only one of four sources)

**Attribution**:
A structured causal claim naming the specific `ControlPlaneObject` (or external dependency/pod), `field`, `previous_value`, `current_value`, `ChangeEvent`, linked evidence IDs across signals, and at least one ruled-out alternative.
_Avoid_: Root cause, diagnosis, guess

**BlastRadius**:
The exact set of impacted services, routes, pods, merchants, and user-visible journeys derived from the dependency graph and telemetry, separate from raw error log counts.
_Avoid_: Impact scope, severity

### Lifecycle, Safety & Agent Control

**Incident**:
The stateful lifecycle record created when an anomaly or SLO burn is detected, carrying separate `processing_state` and `decision_state`, persistent audit history, and human closure.
_Avoid_: Ticket, alert, bug

**SafetyGuard**:
One independent deterministic step in the Chain-of-Responsibility safety gate (`human_recency`, `emergency_record`, `self_heal_ownership`, `sync_window`, `idempotency`, `blast_radius`, `autonomy_level`, `approval`) that evaluates and may refuse a proposed action with a named reason.
_Avoid_: Check, validation rule

**LadderLevel**:
The ordered invasiveness rank of a remediation action: `retry_with_backoff`, `refresh`, `circuit_break`, `fall_back`, `roll_back`, `quarantine`, `escalate`.
_Avoid_: Fix step, action type

**RemediationSaga**:
A compensable multi-step recovery workflow (such as `safety_gate -> open_revert_pr -> human_approval_and_ci -> controller_sync -> verify`) where each completed step has a registered reverse compensation (`close_pr`, `reapply_prior_revision`, `reenable_autosync`).
_Avoid_: Script, rollback job

**AutonomyLevel**:
The code-enforced operating boundary (`L0` Observe, `L1` Suggest, `L2` Act with Approval, `L3` Act within Guardrails) governing whether an agent action waits for a human or executes autonomously.
_Avoid_: Mode, permission

**Guardrail**:
A deterministic code enforcement layer sitting outside the reasoning model (`Input`, `Tool`, `Output`, `Policy`, `Budget`) that validates inputs, tool calls, outputs, policy transitions, and execution limits.
_Avoid_: System prompt, safety prompt

**TrajectoryStep**:
An immutable, persisted record of one `Observe -> Plan -> Act -> Reflect` iteration of the bounded agent, storing `input_digest`, `reasoning_summary`, `tool_name`, `arguments`, `result`, `guardrail_decisions`, `duration_ms`, and `tokens_used`.
_Avoid_: Chat message, agent log

**OperatorCorrection**:
A persisted human edit to an agent-proposed attribution, severity, or remediation plan that is recorded with rationale and reused as grounding context in future incidents.
_Avoid_: Override, feedback
