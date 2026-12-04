"""Vertical Slice 1 orchestrator combining Stage 2 (Observe) and Stage 3 (Correlate)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from domain_core.correlate import CorrelationReport, correlate_signals
from domain_core.models import IncidentStatus, Severity, TelemetryOrigin
from domain_core.slo import (
    SLIReport,
    SLOConfig,
    evaluate_metrics_72h,
    evaluate_part1_metrics_sli,
    evaluate_requests_sli,
)
from ports.driven import LogQuery, MetricsQuery, TraceQuery


@dataclass(frozen=True, slots=True)
class ObserveCorrelateResult:
    dataset_id: str
    service_id: str
    origin: TelemetryOrigin
    origin_badge: str
    incident_recommended: bool
    recommended_status: IncidentStatus
    recommended_severity: Severity
    severity_reason: str
    sli_requests: SLIReport | None
    sli_metrics: SLIReport
    correlation: CorrelationReport


def run_observe_and_correlate(
    dataset_id: str,
    service_id: str,
    slo: SLOConfig,
    context: dict[str, Any],
    metrics_port: MetricsQuery,
    log_port: LogQuery,
    trace_port: TraceQuery,
    origin: TelemetryOrigin,
) -> ObserveCorrelateResult:
    """Execute dual-path Observe + multi-signal Correlate using pure driven ports."""
    requests = metrics_port.list_requests(dataset_id, service_id)
    metrics = metrics_port.list_metrics(dataset_id, service_id)
    logs = log_port.list_logs(dataset_id)
    spans = trace_port.list_spans(dataset_id)

    sli_requests = evaluate_requests_sli(dataset_id, requests, slo, origin=origin) if requests else None
    has_72h_series = any(bool(m.series_points) for m in metrics)
    sli_metrics = (
        evaluate_metrics_72h(dataset_id, metrics, slo, origin=origin)
        if has_72h_series
        else evaluate_part1_metrics_sli(dataset_id, metrics, slo, origin=origin)
    )

    primary_sli = sli_requests or sli_metrics
    correlation = correlate_signals(
        dataset_id=dataset_id,
        service_id=service_id,
        metrics=metrics,
        logs=logs,
        spans=spans,
        context=context,
        sli_report=sli_metrics if has_72h_series else primary_sli,
        origin=origin,
    )

    # Determine initial severity and whether an incident is warranted
    check_sli = sli_metrics if has_72h_series else primary_sli
    if check_sli.active_tier is not None:
        sev = Severity.SEV_1
        reason = f"Tier {check_sli.active_tier} dual-window burn threshold breached ({check_sli.burn_rate_5m_single:.1f}x short)"
        recommended = True
    elif check_sli.burn_rate_5m_single >= 14.4 and check_sli.lookback_mode == "clean_prior_history":
        sev = Severity.SEV_1
        reason = (
            f"5m short window burn {check_sli.burn_rate_5m_single:.1f}x >= 14.4x "
            f"(1h clean-prior lookback is {check_sli.burn_rate_long:.1f}x)"
        )
        recommended = True
    elif not check_sli.latency_sli_ok or check_sli.merchant_breaches or correlation.affected_pods:
        sev = Severity.SEV_2
        if correlation.affected_pods:
            reason = f"Localized replica degradation on {', '.join(correlation.affected_pods)}; user-visible SLI healthy"
        elif check_sli.merchant_breaches:
            reason = f"Subset merchant degradation ({', '.join(sorted(check_sli.merchant_breaches))}) inside healthy aggregate"
        else:
            reason = f"Latency SLI breach (p99={check_sli.p99_latency_ms:.0f}ms) on routes {', '.join(correlation.affected_routes) or '/v1/payments/charge'}"
        recommended = True
    elif check_sli.canary_error_rate > 0.5 or check_sli.shed_rate > 0.05:
        sev = Severity.SEV_3
        reason = "Non-user-visible canary or mesh rate-limit shedding anomaly; core edge SLI within objective"
        recommended = False
    else:
        sev = Severity.SEV_3
        reason = "No SLO burn or subset failure detected"
        recommended = False

    status = IncidentStatus.ATTRIBUTING if recommended else IncidentStatus.DETECTED
    return ObserveCorrelateResult(
        dataset_id=dataset_id,
        service_id=service_id,
        origin=origin,
        origin_badge=origin.ui_badge,
        incident_recommended=recommended,
        recommended_status=status,
        recommended_severity=sev,
        severity_reason=reason,
        sli_requests=sli_requests,
        sli_metrics=sli_metrics,
        correlation=correlation,
    )
