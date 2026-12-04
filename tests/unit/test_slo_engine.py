"""TDD tests for pure domain_core SLO & 72h evaluation (R1, R8)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from domain_core.models import MetricSeries, RequestObservation, TelemetryOrigin
from domain_core.slo import (
    BudgetingMethod,
    BurnTierSpec,
    ExclusionRuleSpec,
    LookbackMode,
    SLOConfig,
    evaluate_metrics_72h,
    evaluate_requests_sli,
    export_openslo_yaml,
    export_prometheus_rules_yaml,
)

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = ROOT / "fixtures"
BST = timezone(timedelta(hours=6))


def _default_slo(
    objective: float = 0.999,
    lookback_mode: LookbackMode = LookbackMode.STEADY_STATE_PROJECTION,
    budgeting_method: BudgetingMethod = BudgetingMethod.OCCURRENCES,
) -> SLOConfig:
    return SLOConfig(
        id="slo-payments-api",
        service_id="payments-api",
        measured_at="gateway-edge",
        edge_path=True,
        objective=objective,
        window_days=30,
        budgeting_method=budgeting_method,
        lookback_mode=lookback_mode,
        latency_threshold_ms=300.0,
        latency_objective=0.99,
        min_traffic_rpm=20,
        exclusions=(
            ExclusionRuleSpec(id="canary-route", enabled=True, match_field="is_canary"),
            ExclusionRuleSpec(id="mesh-local-rate-limit", enabled=True, match_field="mesh_rejected"),
            ExclusionRuleSpec(id="retried-attempt", enabled=True, match_field="attempt_number_gt_1"),
        ),
        burn_tiers=(
            BurnTierSpec(tier=1, long_minutes=60, short_minutes=5, factor=14.4, action="page"),
            BurnTierSpec(tier=2, long_minutes=360, short_minutes=30, factor=6.0, action="page"),
            BurnTierSpec(tier=3, long_minutes=1440, short_minutes=120, factor=3.0, action="page"),
            BurnTierSpec(tier=4, long_minutes=4320, short_minutes=360, factor=1.0, action="page"),
        ),
    )


def _load_compact_requests(path: Path) -> list[RequestObservation]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    start = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    cols = doc["request_observations"]["columns"]
    out: list[RequestObservation] = []
    for n, row in enumerate(doc["request_observations"]["rows"], start=1):
        rec = dict(zip(cols, row))
        out.append(
            RequestObservation(
                id=f"REQ-{n:05d}",
                ts_utc=start + timedelta(seconds=int(rec["timestamp"])),
                route=str(rec["route"]),
                service_id=str(rec["service"]),
                outcome=str(rec["outcome"]),
                attempt_number=int(rec["attempt_number"]),
                is_canary=bool(rec["is_canary"]),
                mesh_rejected=bool(rec["mesh_rejected"]),
                latency_ms=int(rec["latency_ms"]),
                origin=TelemetryOrigin.FIXTURE,
            )
        )
    return out


def _load_adv_metrics(path: Path) -> list[MetricSeries]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    start = datetime.fromisoformat(doc["window"]["start"]).astimezone(UTC)
    end = datetime.fromisoformat(doc["window"]["end"]).astimezone(UTC)
    step = int(doc["window"]["step_seconds"])
    out: list[MetricSeries] = []
    for idx, c in enumerate(doc["counters"], start=1):
        pts = tuple((start + timedelta(minutes=i), val) for i, val in enumerate(c["values"]))
        out.append(
            MetricSeries(
                id=f"M72-{idx:03d}",
                name=c["name"],
                metric_type=c.get("type", "counter"),
                labels={str(k): str(v) for k, v in c["labels"].items()},
                window_start=start,
                window_end=end + timedelta(seconds=step),
                series_points=pts,
                origin=TelemetryOrigin.FIXTURE,
            )
        )
    return out


def test_part1_scenarios_a_to_e_and_live_recompute() -> None:
    # Scenario A: 4260 / 30000 = 14.2%, burn 142x
    reqs_a = _load_compact_requests(FIXTURES / "scenario-A.compact.json")
    rep_a = evaluate_requests_sli("ds-A", reqs_a, _default_slo(0.999))
    assert rep_a.raw_total == 30000
    assert rep_a.user_visible_errors == 4260
    assert round(rep_a.user_visible_error_rate, 4) == 0.1420
    assert round(rep_a.burn_rate_5m_single, 1) == 142.0
    assert rep_a.active_tier == 1
    assert rep_a.origin_badge == "SIMULATED"

    # Errata #5: clean_prior_history lookback mode gives 11.8x (<14.4x) on 5m window
    rep_a_clean = evaluate_requests_sli(
        "ds-A", reqs_a, _default_slo(0.999, lookback_mode=LookbackMode.CLEAN_PRIOR_HISTORY)
    )
    assert round(rep_a_clean.burn_rate_long, 1) == 11.8
    assert rep_a_clean.active_tier is None

    # R1 config recompute: changing 99.9% -> 99% drops burn from 142x to 14.2x (<14.4x Tier 1)
    rep_a_99 = evaluate_requests_sli("ds-A", reqs_a, _default_slo(0.99))
    assert round(rep_a_99.burn_rate_5m_single, 1) == 14.2
    assert rep_a_99.active_tier != 1

    # Scenario B (corrected): 4242 canary removed, 18 / 25758 = 0.07% (0.7x burn)
    reqs_b_cor = _load_compact_requests(FIXTURES / "corrected" / "scenario-B.compact.json")
    rep_b_cor = evaluate_requests_sli("ds-B-cor", reqs_b_cor, _default_slo(0.999))
    assert rep_b_cor.exclusions_applied["canary-route"].removed_count == 4242
    assert rep_b_cor.user_visible_total == 25758
    assert rep_b_cor.user_visible_errors == 18
    assert round(rep_b_cor.burn_rate_5m_single, 1) == 0.7
    assert rep_b_cor.active_tier is None
    assert round(rep_b_cor.canary_error_rate, 2) == 1.00
    assert round(rep_b_cor.exclusions_applied["canary-route"].error_rate_without_rule, 3) == 0.142

    # Scenario C: 9000 rate-limited removed, 105 / 21000 = 0.5% (5.0x burn), shed rate 30%
    reqs_c = _load_compact_requests(FIXTURES / "scenario-C.compact.json")
    rep_c = evaluate_requests_sli("ds-C", reqs_c, _default_slo(0.999))
    assert rep_c.exclusions_applied["mesh-local-rate-limit"].removed_count == 9000
    assert rep_c.user_visible_errors == 105
    assert rep_c.user_visible_total == 21000
    assert round(rep_c.burn_rate_5m_single, 1) == 5.0
    assert round(rep_c.shed_rate, 2) == 0.30

    # Scenario D: 2400 retries removed, 1200 / 30000 = 4% (40x), load amplification ~1.08x
    reqs_d = _load_compact_requests(FIXTURES / "scenario-D.compact.json")
    rep_d = evaluate_requests_sli("ds-D", reqs_d, _default_slo(0.999))
    assert rep_d.exclusions_applied["retried-attempt"].removed_count == 2400
    assert rep_d.user_visible_errors == 1200
    assert rep_d.user_visible_total == 30000
    assert round(rep_d.burn_rate_5m_single, 1) == 40.0
    assert round(rep_d.load_amplification, 2) == 1.08


def test_72h_counters_resets_gaps_merchant_low_traffic_and_latency() -> None:
    # Scenario I: 72h counters with gap, pod counter reset, M-1007 100% failure, payout low-traffic, UO errors
    metrics_i = _load_adv_metrics(FIXTURES / "advanced" / "scenario-I.json")
    rep_i = evaluate_metrics_72h("ds-I", metrics_i, _default_slo(0.999), origin=TelemetryOrigin.FIXTURE)
    assert rep_i.scrape_gap_detected is True
    assert rep_i.counter_resets_detected >= 1
    assert rep_i.active_tier == 1
    assert "M-1007" in rep_i.merchant_breaches
    assert rep_i.merchant_breaches["M-1007"]["error_rate"] >= 0.99
    assert rep_i.low_traffic_suppressed is True

    # Scenario N (Gray failure): availability healthy, latency SLI breaches
    metrics_n = _load_adv_metrics(FIXTURES / "advanced" / "scenario-N.json")
    rep_n = evaluate_metrics_72h("ds-N", metrics_n, _default_slo(0.999), origin=TelemetryOrigin.FIXTURE)
    assert rep_n.active_tier is None
    assert rep_n.latency_sli_ok is False
    assert rep_n.p99_latency_ms > 300.0

    # Variant latency-queueing: queueing latency degrades before 503 UO onset
    metrics_lq = _load_adv_metrics(FIXTURES / "advanced" / "variants" / "latency-queueing.json")
    rep_lq = evaluate_metrics_72h("ds-lq", metrics_lq, _default_slo(0.999), origin=TelemetryOrigin.FIXTURE)
    assert rep_lq.latency_degraded_before_503 is True

    # Budgeting method toggle: Timeslices vs Occurrences on same 72h series
    rep_ts = evaluate_metrics_72h(
        "ds-I",
        metrics_i,
        _default_slo(0.999, budgeting_method=BudgetingMethod.TIMESLICES),
        origin=TelemetryOrigin.FIXTURE,
    )
    assert rep_ts.budgeting_method == "timeslices"

    # OpenSLO & Prometheus export
    openslo = export_openslo_yaml(_default_slo(0.999))
    prom_rules = export_prometheus_rules_yaml(_default_slo(0.999))
    assert "apiVersion: openslo/v1" in openslo
    assert "burn_rate_tier_1" in prom_rules
