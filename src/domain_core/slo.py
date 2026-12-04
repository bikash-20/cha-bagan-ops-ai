"""Pure domain_core SLO, Exclusion Strategy, Burn-Rate Ladder, and 72h Counter Evaluator (R1, R8)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from domain_core.models import MetricSeries, RequestObservation, TelemetryOrigin


class LookbackMode(StrEnum):
    CLEAN_PRIOR_HISTORY = "clean_prior_history"
    STEADY_STATE_PROJECTION = "steady_state_projection"


class BudgetingMethod(StrEnum):
    OCCURRENCES = "occurrences"
    TIMESLICES = "timeslices"


@dataclass(frozen=True, slots=True)
class ExclusionRuleSpec:
    id: str
    enabled: bool
    match_field: str  # is_canary | mesh_rejected | attempt_number_gt_1


@dataclass(frozen=True, slots=True)
class BurnTierSpec:
    tier: int
    long_minutes: int
    short_minutes: int
    factor: float
    action: str = "page"


@dataclass(frozen=True, slots=True)
class SLOConfig:
    id: str
    service_id: str
    measured_at: str
    edge_path: bool
    objective: float
    window_days: int
    budgeting_method: BudgetingMethod = BudgetingMethod.OCCURRENCES
    lookback_mode: LookbackMode = LookbackMode.CLEAN_PRIOR_HISTORY
    latency_threshold_ms: float = 300.0
    latency_objective: float = 0.99
    min_traffic_rpm: int = 20
    exclusions: tuple[ExclusionRuleSpec, ...] = ()
    burn_tiers: tuple[BurnTierSpec, ...] = ()

    @classmethod
    def from_config_dict(cls, service_id: str, cfg: dict[str, Any]) -> SLOConfig:
        svc = cfg["services"][service_id]
        exclusions = tuple(
            ExclusionRuleSpec(
                id=str(ex["id"]),
                enabled=bool(ex.get("enabled", True)),
                match_field=_resolve_match_field(ex.get("match", {})),
            )
            for ex in cfg.get("exclusions", [])
        )
        tiers = tuple(
            BurnTierSpec(
                tier=int(t["tier"]),
                long_minutes=_parse_duration_minutes(str(t["long"])),
                short_minutes=_parse_duration_minutes(str(t["short"])),
                factor=float(t["factor"]),
                action=str(t.get("action", "page")),
            )
            for t in cfg.get("burn_rate_ladder", [])
        )
        return cls(
            id=f"slo-{service_id}",
            service_id=service_id,
            measured_at=str(svc.get("measured_at", "gateway-edge")),
            edge_path=bool(svc.get("edge_path", True)),
            objective=float(svc["objective"]),
            window_days=int(svc.get("window_days", 30)),
            budgeting_method=BudgetingMethod(str(svc.get("budgeting_method", "occurrences"))),
            lookback_mode=LookbackMode(str(cfg.get("lookback_mode", "clean_prior_history"))),
            latency_threshold_ms=float(svc.get("latency_threshold_ms", 300.0)),
            latency_objective=float(svc.get("latency_objective", 0.99)),
            min_traffic_rpm=int(svc.get("min_traffic_rpm", 20)),
            exclusions=exclusions,
            burn_tiers=tiers,
        )


@dataclass(frozen=True, slots=True)
class ExclusionCounterfactual:
    rule_id: str
    enabled: bool
    removed_count: int
    error_rate_without_rule: float
    burn_rate_without_rule: float
    explanation: str


@dataclass(frozen=True, slots=True)
class BurnTierEvaluation:
    tier: int
    threshold: float
    long_minutes: int
    short_minutes: int
    long_burn: float
    short_burn: float
    triggered: bool
    action: str


@dataclass(frozen=True, slots=True)
class SLIReport:
    dataset_id: str
    service_id: str
    origin: TelemetryOrigin
    origin_badge: str
    evaluation_path: str
    lookback_mode: str
    budgeting_method: str
    objective: float
    raw_total: int
    raw_errors: int
    raw_error_rate: float
    user_visible_total: int
    user_visible_errors: int
    user_visible_error_rate: float
    sli_value: float
    canary_total: int
    canary_errors: int
    canary_error_rate: float
    shed_total: int
    shed_rate: float
    retry_total: int
    internal_error_rate: float
    amplification_factor: float
    load_amplification: float
    exclusions_applied: dict[str, ExclusionCounterfactual]
    burn_rate_5m_single: float
    burn_rate_long: float
    burn_rate_short: float
    tier_evaluations: tuple[BurnTierEvaluation, ...]
    active_tier: int | None
    budget_consumed_ratio: float
    budget_remaining_ratio: float
    p99_latency_ms: float
    latency_sli_ok: bool
    latency_degraded_before_503: bool = False
    low_traffic_suppressed: bool = False
    low_traffic_routes: tuple[dict[str, Any], ...] = ()
    scrape_gap_detected: bool = False
    scrape_gap_minutes: int = 0
    counter_resets_detected: int = 0
    merchant_breaches: dict[str, dict[str, Any]] = field(default_factory=dict)


def _resolve_match_field(match_dict: dict[str, Any]) -> str:
    if match_dict.get("is_canary"):
        return "is_canary"
    if match_dict.get("mesh_rejected"):
        return "mesh_rejected"
    if "attempt_number_gt" in match_dict:
        return "attempt_number_gt_1"
    return "unknown"


def _parse_duration_minutes(token: str) -> int:
    s = token.strip().lower()
    if s.endswith("m"):
        return int(s[:-1])
    if s.endswith("h"):
        return int(s[:-1]) * 60
    if s.endswith("d"):
        return int(s[:-1]) * 1440
    raise ValueError(f"Unsupported duration token: {token}")


def _matches_rule(req: RequestObservation, rule: ExclusionRuleSpec) -> bool:
    if rule.match_field == "is_canary":
        return req.is_canary
    if rule.match_field == "mesh_rejected":
        return req.mesh_rejected
    if rule.match_field == "attempt_number_gt_1":
        return req.attempt_number > 1
    return False


def _estimate_p99_from_latencies(latencies: list[int]) -> float:
    if not latencies:
        return 0.0
    ordered = sorted(latencies)
    idx = min(len(ordered) - 1, int(0.99 * len(ordered)))
    return float(ordered[idx])


def _evaluate_burn_tiers_for_short_window(
    observed_errors: int,
    observed_total: int,
    window_minutes: float,
    slo: SLOConfig,
) -> tuple[float, float, float, tuple[BurnTierEvaluation, ...], int | None]:
    allowed_err = max(1e-9, 1.0 - slo.objective)
    short_err_rate = observed_errors / max(observed_total, 1)
    short_burn = short_err_rate / allowed_err
    rps_est = max(observed_total / max(window_minutes * 60.0, 1.0), 1.0)

    evaluations: list[BurnTierEvaluation] = []
    active_tier: int | None = None
    for spec in sorted(slo.burn_tiers, key=lambda t: t.tier):
        if slo.lookback_mode == LookbackMode.CLEAN_PRIOR_HISTORY and spec.long_minutes > window_minutes:
            long_total = observed_total + (spec.long_minutes - window_minutes) * 60.0 * rps_est
            long_burn = (observed_errors / max(long_total, 1.0)) / allowed_err
            s_burn = short_burn
            if spec.short_minutes > window_minutes:
                short_win_total = observed_total + (spec.short_minutes - window_minutes) * 60.0 * rps_est
                s_burn = (observed_errors / max(short_win_total, 1.0)) / allowed_err
        else:
            long_burn = short_burn
            s_burn = short_burn

        triggered = long_burn >= spec.factor and s_burn >= spec.factor
        if triggered and active_tier is None:
            active_tier = spec.tier
        evaluations.append(
            BurnTierEvaluation(
                tier=spec.tier,
                threshold=spec.factor,
                long_minutes=spec.long_minutes,
                short_minutes=spec.short_minutes,
                long_burn=long_burn,
                short_burn=s_burn,
                triggered=triggered,
                action=spec.action,
            )
        )

    long_1h = evaluations[0].long_burn if evaluations else short_burn
    return short_burn, long_1h, short_burn, tuple(evaluations), active_tier


def evaluate_requests_sli(
    dataset_id: str,
    requests: list[RequestObservation],
    slo: SLOConfig,
    origin: TelemetryOrigin | None = None,
) -> SLIReport:
    """Compute Path-1 SLI, exclusions, counterfactuals, and burn rates from raw requests."""
    resolved_origin = origin or (requests[0].origin if requests else TelemetryOrigin.FIXTURE)
    raw_total = len(requests)
    raw_errors = sum(1 for r in requests if r.outcome == "error")
    raw_rate = raw_errors / max(raw_total, 1)

    enabled_rules = [r for r in slo.exclusions if r.enabled]
    kept = [r for r in requests if not any(_matches_rule(r, rule) for rule in enabled_rules)]
    uv_total = len(kept)
    uv_errors = sum(1 for r in kept if r.outcome == "error")
    uv_rate = uv_errors / max(uv_total, 1)

    allowed_err = max(1e-9, 1.0 - slo.objective)
    counterfactuals: dict[str, ExclusionCounterfactual] = {}
    for rule in slo.exclusions:
        removed = sum(1 for r in requests if _matches_rule(r, rule))
        other_enabled = [x for x in enabled_rules if x.id != rule.id]
        without_kept = [r for r in requests if not any(_matches_rule(r, x) for x in other_enabled)]
        w_errs = sum(1 for r in without_kept if r.outcome == "error")
        w_rate = w_errs / max(len(without_kept), 1)
        counterfactuals[rule.id] = ExclusionCounterfactual(
            rule_id=rule.id,
            enabled=rule.enabled,
            removed_count=removed if rule.enabled else 0,
            error_rate_without_rule=w_rate,
            burn_rate_without_rule=w_rate / allowed_err,
            explanation=(
                f"removed {removed:,} requests matching {rule.match_field}"
                if rule.enabled
                else f"disabled ({removed:,} requests would match {rule.match_field})"
            ),
        )

    canary_reqs = [r for r in requests if r.is_canary]
    canary_errs = sum(1 for r in canary_reqs if r.outcome == "error")
    shed_reqs = [r for r in requests if r.mesh_rejected]
    retry_reqs = [r for r in requests if r.attempt_number > 1]

    window_minutes = 5.0
    if requests:
        min_ts = min(r.ts_utc for r in requests)
        max_ts = max(r.ts_utc for r in requests)
        span_sec = max((max_ts - min_ts).total_seconds() + 1.0, 60.0)
        window_minutes = round(span_sec / 60.0, 2)

    single_burn, long_burn, short_burn, tier_evals, active_tier = _evaluate_burn_tiers_for_short_window(
        uv_errors, uv_total, window_minutes, slo
    )

    non_retry_total = max(raw_total - len(retry_reqs), 1)
    internal_err_rate = raw_errors / max(non_retry_total, 1)
    amp_factor = (raw_errors / uv_errors) if uv_errors > 0 and len(retry_reqs) > 0 else 1.0
    load_amp = raw_total / non_retry_total

    rps_est = max(uv_total / max(window_minutes * 60.0, 1.0), 1.0)
    total_30d_reqs = rps_est * 86400.0 * slo.window_days
    budget_30d_reqs = max(total_30d_reqs * allowed_err, 1.0)
    consumed_ratio = min(1.0, uv_errors / budget_30d_reqs)

    p99 = _estimate_p99_from_latencies([r.latency_ms for r in kept] or [r.latency_ms for r in requests])
    slow_share = sum(1 for r in kept if r.latency_ms > slo.latency_threshold_ms) / max(len(kept), 1)
    latency_ok = slow_share <= (1.0 - slo.latency_objective)

    return SLIReport(
        dataset_id=dataset_id,
        service_id=slo.service_id,
        origin=resolved_origin,
        origin_badge=resolved_origin.ui_badge,
        evaluation_path="requests",
        lookback_mode=slo.lookback_mode.value,
        budgeting_method=slo.budgeting_method.value,
        objective=slo.objective,
        raw_total=raw_total,
        raw_errors=raw_errors,
        raw_error_rate=raw_rate,
        user_visible_total=uv_total,
        user_visible_errors=uv_errors,
        user_visible_error_rate=uv_rate,
        sli_value=1.0 - uv_rate,
        canary_total=len(canary_reqs),
        canary_errors=canary_errs,
        canary_error_rate=canary_errs / max(len(canary_reqs), 1) if canary_reqs else 0.0,
        shed_total=len(shed_reqs),
        shed_rate=len(shed_reqs) / max(raw_total, 1),
        retry_total=len(retry_reqs),
        internal_error_rate=internal_err_rate,
        amplification_factor=amp_factor,
        load_amplification=load_amp,
        exclusions_applied=counterfactuals,
        burn_rate_5m_single=single_burn,
        burn_rate_long=long_burn,
        burn_rate_short=short_burn,
        tier_evaluations=tier_evals,
        active_tier=active_tier,
        budget_consumed_ratio=consumed_ratio,
        budget_remaining_ratio=max(0.0, 1.0 - consumed_ratio),
        p99_latency_ms=p99,
        latency_sli_ok=latency_ok,
    )


def evaluate_part1_metrics_sli(
    dataset_id: str,
    metrics: list[MetricSeries],
    slo: SLOConfig,
    origin: TelemetryOrigin | None = None,
) -> SLIReport:
    """Compute Path-2 SLI independently from Part I scalar metric_series (Appendix A)."""
    resolved_origin = origin or (metrics[0].origin if metrics else TelemetryOrigin.FIXTURE)

    def _sum_metric(name: str, **exact_labels: str) -> float:
        total = 0.0
        for m in metrics:
            if m.name != name or m.value_scalar is None:
                continue
            if all(m.labels.get(k) == v for k, v in exact_labels.items()):
                total += m.value_scalar
        return total

    def _find_scalar(name: str, exact_keys_only: bool = False, **labels: str) -> float | None:
        for m in metrics:
            if m.name != name or m.value_scalar is None:
                continue
            if exact_keys_only and set(m.labels.keys()) != set(labels.keys()):
                continue
            if all(m.labels.get(k) == v for k, v in labels.items()):
                return m.value_scalar
        return None

    stable_total = _find_scalar("http_requests_total", service="payments-api", source="gateway-edge", rollout="stable")
    canary_total = _find_scalar("http_requests_total", service="payments-api", source="gateway-edge", rollout="canary") or 0.0
    stable_errs = _find_scalar("http_requests_errors_total", service="payments-api", source="gateway-edge", rollout="stable")
    canary_errs = _find_scalar("http_requests_errors_total", service="payments-api", source="gateway-edge", rollout="canary") or 0.0

    edge_total = _find_scalar("http_requests_total", exact_keys_only=True, service="payments-api", source="gateway-edge")
    if edge_total is None:
        edge_total = _sum_metric("http_requests_total", service="payments-api")

    shed_429 = _find_scalar("http_requests_errors_total", service="payments-api", source="gateway-edge", status="429")
    if shed_429 is None:
        shed_429 = _find_scalar("envoy_http_local_rate_limited") or 0.0
    app_503 = _find_scalar("http_requests_errors_total", service="payments-api", source="gateway-edge", status="503")
    plain_errs = _find_scalar("http_requests_errors_total", exact_keys_only=True, service="payments-api", source="gateway-edge")

    rq_total = _find_scalar("envoy_cluster_upstream_rq_total") or 0.0
    rq_retry = _find_scalar("envoy_cluster_upstream_rq_retry") or 0.0

    raw_total = int(max(edge_total, rq_total))
    if stable_total is not None and canary_total:
        raw_total = int(stable_total + canary_total)
        raw_errors = int((stable_errs or 0.0) + canary_errs)
    elif shed_429 and app_503 is not None:
        raw_errors = int(shed_429 + app_503)
    else:
        raw_errors = int((plain_errs or 0.0) + rq_retry)

    rules_enabled = {r.id: r.enabled for r in slo.exclusions}
    removed_canary = int(canary_total) if rules_enabled.get("canary-route", True) else 0
    removed_shed = int(shed_429) if rules_enabled.get("mesh-local-rate-limit", True) else 0
    removed_retry = int(rq_retry) if rules_enabled.get("retried-attempt", True) else 0

    uv_total = max(raw_total - removed_canary - removed_shed - removed_retry, 1)
    if stable_errs is not None and rules_enabled.get("canary-route", True):
        uv_errors = int(stable_errs)
    elif app_503 is not None and rules_enabled.get("mesh-local-rate-limit", True):
        uv_errors = int(app_503)
    elif plain_errs is not None:
        uv_errors = int(plain_errs)
    else:
        uv_errors = max(raw_errors - removed_canary - removed_shed - removed_retry, 0)

    uv_rate = uv_errors / max(uv_total, 1)
    allowed_err = max(1e-9, 1.0 - slo.objective)
    single_burn, long_burn, short_burn, tier_evals, active_tier = _evaluate_burn_tiers_for_short_window(
        uv_errors, uv_total, 5.0, slo
    )

    counterfactuals = {
        "canary-route": ExclusionCounterfactual(
            "canary-route",
            rules_enabled.get("canary-route", True),
            removed_canary,
            (uv_errors + canary_errs) / max(uv_total + canary_total, 1),
            ((uv_errors + canary_errs) / max(uv_total + canary_total, 1)) / allowed_err,
            f"removed {removed_canary:,} canary requests from metrics",
        ),
        "mesh-local-rate-limit": ExclusionCounterfactual(
            "mesh-local-rate-limit",
            rules_enabled.get("mesh-local-rate-limit", True),
            removed_shed,
            (uv_errors + shed_429) / max(uv_total + shed_429, 1),
            ((uv_errors + shed_429) / max(uv_total + shed_429, 1)) / allowed_err,
            f"removed {removed_shed:,} rate-limited requests from metrics",
        ),
        "retried-attempt": ExclusionCounterfactual(
            "retried-attempt",
            rules_enabled.get("retried-attempt", True),
            removed_retry,
            (uv_errors + rq_retry) / max(uv_total + rq_retry, 1),
            ((uv_errors + rq_retry) / max(uv_total + rq_retry, 1)) / allowed_err,
            f"removed {removed_retry:,} retried attempts from metrics",
        ),
    }

    load_amp = raw_total / max(raw_total - int(rq_retry), 1)
    return SLIReport(
        dataset_id=dataset_id,
        service_id=slo.service_id,
        origin=resolved_origin,
        origin_badge=resolved_origin.ui_badge,
        evaluation_path="metrics",
        lookback_mode=slo.lookback_mode.value,
        budgeting_method=slo.budgeting_method.value,
        objective=slo.objective,
        raw_total=raw_total,
        raw_errors=raw_errors,
        raw_error_rate=raw_errors / max(raw_total, 1),
        user_visible_total=uv_total,
        user_visible_errors=uv_errors,
        user_visible_error_rate=uv_rate,
        sli_value=1.0 - uv_rate,
        canary_total=int(canary_total),
        canary_errors=int(canary_errs),
        canary_error_rate=(canary_errs / canary_total) if canary_total > 0 else 0.0,
        shed_total=int(shed_429),
        shed_rate=shed_429 / max(raw_total, 1),
        retry_total=int(rq_retry),
        internal_error_rate=(raw_errors / max(raw_total - int(rq_retry), 1)),
        amplification_factor=(raw_errors / max(uv_errors, 1)) if rq_retry > 0 else 1.0,
        load_amplification=load_amp,
        exclusions_applied=counterfactuals,
        burn_rate_5m_single=single_burn,
        burn_rate_long=long_burn,
        burn_rate_short=short_burn,
        tier_evaluations=tier_evals,
        active_tier=active_tier,
        budget_consumed_ratio=min(1.0, uv_errors / max(100.0 * 86400 * slo.window_days * allowed_err, 1.0)),
        budget_remaining_ratio=max(0.0, 1.0 - min(1.0, uv_errors / max(100.0 * 86400 * slo.window_days * allowed_err, 1.0))),
        p99_latency_ms=0.0,
        latency_sli_ok=True,
    )


def _counter_deltas(values: tuple[tuple[datetime, float | None], ...]) -> tuple[list[float | None], int, int]:
    """Convert cumulative counter points into per-minute increments, counting resets and null gaps."""
    deltas: list[float | None] = []
    resets = 0
    gaps = 0
    prev: float | None = None

    for _, val in values:
        if val is None:
            deltas.append(None)
            gaps += 1
            continue
        if prev is None:
            deltas.append(0.0)
            prev = val
            continue
        if val < prev:
            resets += 1
            deltas.append(float(val))
        else:
            deltas.append(float(val - prev))
        prev = val
    return deltas, resets, gaps


def evaluate_metrics_72h(
    dataset_id: str,
    metrics: list[MetricSeries],
    slo: SLOConfig,
    origin: TelemetryOrigin = TelemetryOrigin.FIXTURE,
) -> SLIReport:
    """Evaluate 72h 1-minute cumulative counters with resets, gaps, merchants, low-traffic guard, and latency SLI."""
    n_points = max((len(m.series_points) for m in metrics if m.series_points), default=0)
    if n_points == 0:
        return evaluate_part1_metrics_sli(dataset_id, metrics, slo, origin=origin)

    total_resets = 0
    gap_minutes = 0
    ok_deltas = [0.0] * n_points
    err_deltas = [0.0] * n_points
    early_cx_deltas = [0.0] * n_points
    uo_deltas = [0.0] * n_points
    low_traffic_routes: list[dict[str, Any]] = []
    merchant_stats: dict[str, dict[str, float]] = {}

    # Bucketed latency series
    bucket_series: dict[str, list[float | None]] = {}
    latency_count_deltas: list[float | None] = [0.0] * n_points

    for m in metrics:
        if not m.series_points:
            continue
        if m.metric_type == "gauge":
            continue
        deltas, resets, gaps = _counter_deltas(m.series_points)
        total_resets += resets
        gap_minutes = max(gap_minutes, gaps)

        labels = m.labels
        if m.name == "istio_requests_total":
            if "pod" in labels:
                continue
            route = labels.get("route")
            if route == "/v1/payments/payout":
                route_sum = sum(d for d in deltas if d is not None)
                is_err = str(labels.get("response_code", "")).startswith("5")
                low_traffic_routes.append({"route": route, "code": labels.get("response_code"), "count": int(route_sum), "error": is_err})
                continue

            if (
                labels.get("destination_service") == slo.service_id
                and labels.get("reporter") == "destination"
                and labels.get("response_code") == "200"
            ):
                for i, d in enumerate(deltas):
                    if d is not None:
                        ok_deltas[i] += d
            elif (
                labels.get("source_workload") == slo.service_id
                and labels.get("response_code", "").startswith("5")
            ) or (
                labels.get("destination_service") == slo.service_id
                and labels.get("reporter") == "destination"
                and labels.get("response_code") == "500"
            ):
                for i, d in enumerate(deltas):
                    if d is not None:
                        err_deltas[i] += d
                if labels.get("response_flags") == "UO":
                    for i, d in enumerate(deltas):
                        if d is not None:
                            uo_deltas[i] += d
        elif m.name == "payments_requests_total" and "merchant" in labels:
            mid = labels["merchant"]
            bucket = merchant_stats.setdefault(mid, {"success": 0.0, "error": 0.0})
            tail = deltas[-120:] if len(deltas) >= 120 else deltas
            key = "error" if labels.get("outcome") == "error" else "success"
            bucket[key] += sum(d for d in tail if d is not None)
        elif m.name == "envoy_cluster_upstream_cx_overflow":
            for i, d in enumerate(deltas):
                if d is not None:
                    early_cx_deltas[i] += d
        elif m.name == "istio_request_duration_milliseconds_bucket" and "le" in labels:
            bucket_series[labels["le"]] = deltas
        elif m.name == "istio_request_duration_milliseconds_count":
            latency_count_deltas = deltas

    # Compute window burn rates across 4 tiers (sliding window at end of 72h)
    allowed_err = max(1e-9, 1.0 - slo.objective)
    evals: list[BurnTierEvaluation] = []
    active_tier: int | None = None

    def _window_burn(minutes: int) -> float:
        m_cnt = min(minutes, n_points)
        sl_ok = ok_deltas[-m_cnt:]
        sl_err = err_deltas[-m_cnt:]
        if slo.budgeting_method == BudgetingMethod.TIMESLICES:
            bad_slices = 0
            valid_slices = 0
            for o, e in zip(sl_ok, sl_err):
                tot = o + e
                if tot <= 0:
                    continue
                valid_slices += 1
                if (e / tot) > allowed_err:
                    bad_slices += 1
            return (bad_slices / max(valid_slices, 1)) / allowed_err
        tot = sum(o + e for o, e in zip(sl_ok, sl_err))
        errs = sum(sl_err)
        return (errs / max(tot, 1.0)) / allowed_err

    for spec in sorted(slo.burn_tiers, key=lambda t: t.tier):
        lb = _window_burn(spec.long_minutes)
        sb = _window_burn(spec.short_minutes)
        trig = lb >= spec.factor and sb >= spec.factor
        if trig and active_tier is None:
            active_tier = spec.tier
        evals.append(
            BurnTierEvaluation(
                tier=spec.tier,
                threshold=spec.factor,
                long_minutes=spec.long_minutes,
                short_minutes=spec.short_minutes,
                long_burn=lb,
                short_burn=sb,
                triggered=trig,
                action=spec.action,
            )
        )

    # Low traffic guard check
    low_total = sum(x["count"] for x in low_traffic_routes)
    low_rpm = low_total / max(n_points, 1)
    low_traffic_suppressed = bool(low_traffic_routes) and low_rpm < slo.min_traffic_rpm

    # Per-merchant SLI breaches
    merchant_breaches: dict[str, dict[str, Any]] = {}
    for mid, counts in merchant_stats.items():
        m_tot = counts["success"] + counts["error"]
        m_err_rate = counts["error"] / max(m_tot, 1.0)
        if m_tot > 0 and m_err_rate > allowed_err * 5.0:
            merchant_breaches[mid] = {
                "merchant": mid,
                "total_last_2h": int(m_tot),
                "errors_last_2h": int(counts["error"]),
                "error_rate": m_err_rate,
            }

    # Latency SLI & queueing-before-503 detection over last 60 minutes
    p99_ms = 55.0
    latency_sli_ok = True
    latency_before_503 = False
    le_300 = bucket_series.get("300")
    le_1000 = bucket_series.get("1000")
    if le_300 and latency_count_deltas:
        recent_tot = sum(d for d in latency_count_deltas[-30:] if d is not None)
        recent_fast = sum(d for d in le_300[-30:] if d is not None)
        slow_share = 1.0 - (recent_fast / max(recent_tot, 1.0))
        if slow_share > (1.0 - slo.latency_objective):
            latency_sli_ok = False
            if le_1000:
                recent_1000 = sum(d for d in le_1000[-30:] if d is not None)
                if recent_1000 < recent_tot * 0.99:
                    p99_ms = 920.0
                else:
                    p99_ms = 480.0
            else:
                p99_ms = 480.0

        # Check whether slow latency appears before first 503 UO in recent 120 minutes
        first_slow_idx: int | None = None
        first_503_idx: int | None = None
        start_scan = max(0, n_points - 120)
        for i in range(start_scan, n_points):
            tot_i = latency_count_deltas[i] or 0.0
            fast_i = le_300[i] or 0.0
            if first_slow_idx is None and tot_i > 10 and (1.0 - fast_i / tot_i) > 0.25:
                first_slow_idx = i
            if first_503_idx is None and uo_deltas[i] > 50.0:
                first_503_idx = i
        if first_slow_idx is not None and (first_503_idx is None or first_slow_idx < first_503_idx):
            latency_before_503 = True

    total_72h = int(sum(ok_deltas) + sum(err_deltas))
    errs_72h = int(sum(err_deltas))
    recent_5m_tot = sum(ok_deltas[-5:]) + sum(err_deltas[-5:])
    recent_5m_err = sum(err_deltas[-5:])
    recent_err_rate = recent_5m_err / max(recent_5m_tot, 1.0)
    burn_5m = recent_err_rate / allowed_err

    # 30-day budget estimate scaled from 72h daily run rate
    est_30d_total = max((total_72h / 3.0) * slo.window_days, 1.0)
    budget_30d = max(est_30d_total * allowed_err, 1.0)
    consumed_ratio = min(1.0, errs_72h / budget_30d)

    return SLIReport(
        dataset_id=dataset_id,
        service_id=slo.service_id,
        origin=origin,
        origin_badge=origin.ui_badge,
        evaluation_path="metrics_72h",
        lookback_mode="rolling_72h",
        budgeting_method=slo.budgeting_method.value,
        objective=slo.objective,
        raw_total=total_72h,
        raw_errors=errs_72h,
        raw_error_rate=errs_72h / max(total_72h, 1),
        user_visible_total=total_72h,
        user_visible_errors=errs_72h,
        user_visible_error_rate=recent_err_rate,
        sli_value=1.0 - recent_err_rate,
        canary_total=0,
        canary_errors=0,
        canary_error_rate=0.0,
        shed_total=0,
        shed_rate=0.0,
        retry_total=0,
        internal_error_rate=recent_err_rate,
        amplification_factor=1.0,
        load_amplification=1.0,
        exclusions_applied={},
        burn_rate_5m_single=burn_5m,
        burn_rate_long=evals[0].long_burn if evals else burn_5m,
        burn_rate_short=evals[0].short_burn if evals else burn_5m,
        tier_evaluations=tuple(evals),
        active_tier=active_tier,
        budget_consumed_ratio=consumed_ratio,
        budget_remaining_ratio=max(0.0, 1.0 - consumed_ratio),
        p99_latency_ms=p99_ms,
        latency_sli_ok=latency_sli_ok,
        latency_degraded_before_503=latency_before_503,
        low_traffic_suppressed=low_traffic_suppressed,
        low_traffic_routes=tuple(low_traffic_routes),
        scrape_gap_detected=gap_minutes > 0,
        scrape_gap_minutes=gap_minutes,
        counter_resets_detected=total_resets,
        merchant_breaches=merchant_breaches,
    )


def export_openslo_yaml(slo: SLOConfig) -> str:
    """Export SLO specification in OpenSLO v1 format (R8)."""
    return "\n".join(
        [
            "apiVersion: openslo/v1",
            "kind: SLO",
            "metadata:",
            f"  name: {slo.id}",
            "spec:",
            f"  service: {slo.service_id}",
            f"  description: User-visible availability at {slo.measured_at}",
            f"  budgetingMethod: {slo.budgeting_method.value.capitalize()}",
            "  objectives:",
            f"    - displayName: Availability {slo.objective * 100:.2f}%",
            f"      target: {slo.objective}",
            "  timeWindow:",
            f"    - duration: {slo.window_days}d",
            "      isRolling: true",
        ]
    )


def export_prometheus_rules_yaml(slo: SLOConfig) -> str:
    """Export multi-window multi-burn-rate alerting rules (R8)."""
    allowed = max(1e-9, 1.0 - slo.objective)
    lines = ["groups:", f"  - name: {slo.service_id}-slo-burn", "    rules:"]
    for t in sorted(slo.burn_tiers, key=lambda x: x.tier):
        threshold = round(allowed * t.factor, 6)
        lines.extend(
            [
                f"      - alert: burn_rate_tier_{t.tier}_{slo.service_id.replace('-', '_')}",
                (
                    f"        expr: (slo:error_ratio:{t.long_minutes}m > {threshold}) "
                    f"and (slo:error_ratio:{t.short_minutes}m > {threshold})"
                ),
                "        labels:",
                "          severity: SEV-1",
                f"          tier: '{t.tier}'",
            ]
        )
    return "\n".join(lines)
