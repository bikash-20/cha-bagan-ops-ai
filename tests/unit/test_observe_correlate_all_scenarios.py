"""End-to-end Observe + Correlate verification across Part I and Part II scenarios/variants."""

from __future__ import annotations

from pathlib import Path

import yaml

from adapters.telemetry.fixture_adapter import FixtureTelemetryRepository
from domain_core.observe_correlate import run_observe_and_correlate
from domain_core.slo import LookbackMode, SLOConfig

ROOT = Path(__file__).resolve().parent.parent.parent


def _slo(lookback: LookbackMode = LookbackMode.STEADY_STATE_PROJECTION) -> SLOConfig:
    cfg = yaml.safe_load((ROOT / "config" / "slo.yaml").read_text(encoding="utf-8"))
    cfg["lookback_mode"] = lookback.value
    return SLOConfig.from_config_dict("payments-api", cfg)


def test_observe_correlate_across_part1_and_part2_matrix() -> None:
    repo = FixtureTelemetryRepository(ROOT / "fixtures")
    slo = _slo()

    # Part I B (corrected): canary burning 100%, user-visible healthy -> SEV-3, no incident recommended
    ds_b = repo.load_scenario("B", reading_mode="corrected")
    res_b = run_observe_and_correlate(ds_b["dataset_id"], "payments-api", slo, ds_b["context"], repo, repo, repo, ds_b["origin"])
    assert res_b.incident_recommended is False
    assert res_b.recommended_severity == "SEV-3"

    # Part I C: 9,000 shed requests excluded (shed_rate=30%), user-visible 5.0x triggers Tier 3 under steady_state
    ds_c = repo.load_scenario("C", reading_mode="corrected")
    res_c_ss = run_observe_and_correlate(ds_c["dataset_id"], "payments-api", slo, ds_c["context"], repo, repo, repo, ds_c["origin"])
    assert res_c_ss.sli_requests is not None
    assert round(res_c_ss.sli_requests.shed_rate, 2) == 0.30
    assert res_c_ss.sli_requests.active_tier == 3
    assert "mesh_local_rate_limit" in res_c_ss.correlation.detected_failure_modes

    # Under clean_prior_history lookback, 5m at 5.0x does not clear 2h/1d Tier 3 -> SEV-3 non-paging
    res_c_cp = run_observe_and_correlate(
        ds_c["dataset_id"],
        "payments-api",
        _slo(LookbackMode.CLEAN_PRIOR_HISTORY),
        ds_c["context"],
        repo,
        repo,
        repo,
        ds_c["origin"],
    )
    assert res_c_cp.incident_recommended is False
    assert res_c_cp.recommended_severity == "SEV-3"

    # Part I E: 1 pod crashlooping -> SEV-2 naming pod
    ds_e = repo.load_scenario("E", reading_mode="corrected")
    res_e = run_observe_and_correlate(ds_e["dataset_id"], "payments-api", slo, ds_e["context"], repo, repo, repo, ds_e["origin"])
    assert res_e.incident_recommended is True
    assert res_e.recommended_severity == "SEV-2"
    assert "payments-api-7d9f8c6b5-x4k2p" in res_e.correlation.affected_pods

    # Variant outlier-partial (3 of 8 ejected, latency degradation) vs outlier-full (8 of 8 ejected, 503 UH)
    ds_op = repo.load_scenario("I", variant="outlier-partial")
    res_op = run_observe_and_correlate(ds_op["dataset_id"], "payments-api", slo, ds_op["context"], repo, repo, repo, ds_op["origin"])
    assert res_op.recommended_severity == "SEV-2"
    assert "upstream_host_ejection" in res_op.correlation.detected_failure_modes

    ds_of = repo.load_scenario("I", variant="outlier-full")
    res_of = run_observe_and_correlate(ds_of["dataset_id"], "payments-api", slo, ds_of["context"], repo, repo, repo, ds_of["origin"])
    assert res_of.recommended_severity == "SEV-1"
    assert res_of.correlation.response_flag_counts.get("UH", 0) > 0
