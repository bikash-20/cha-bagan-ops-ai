"""TDD tests for pure domain_core evidence-based Attribution & Blast Radius (R2, R3, R10)."""

from __future__ import annotations

from pathlib import Path

import yaml

from adapters.telemetry.fixture_adapter import FixtureTelemetryRepository
from domain_core.attribution import attribute_incident
from domain_core.correlate import correlate_signals
from domain_core.models import IncidentStatus, Severity
from domain_core.slo import (
    LookbackMode,
    SLOConfig,
    evaluate_metrics_72h,
    evaluate_part1_metrics_sli,
    evaluate_requests_sli,
)

ROOT = Path(__file__).resolve().parent.parent.parent


def _slo() -> SLOConfig:
    cfg = yaml.safe_load((ROOT / "config" / "slo.yaml").read_text(encoding="utf-8"))
    cfg["lookback_mode"] = LookbackMode.STEADY_STATE_PROJECTION.value
    return SLOConfig.from_config_dict("payments-api", cfg)


def _run_attr(repo: FixtureTelemetryRepository, scenario: str, reading_mode: str = "corrected", variant: str | None = None):
    meta = repo.load_scenario(scenario, reading_mode=reading_mode, variant=variant)
    ds_id = meta["dataset_id"]
    slo = _slo()
    reqs = repo.list_requests(ds_id, "payments-api")
    mets = repo.list_metrics(ds_id, "payments-api")
    logs = repo.list_logs(ds_id)
    spans = repo.list_spans(ds_id)
    changes = repo.list_changes(ds_id)
    has_72h = any(bool(m.series_points) for m in mets)
    sli_req = evaluate_requests_sli(ds_id, reqs, slo, origin=meta["origin"]) if reqs else None
    sli_met = evaluate_metrics_72h(ds_id, mets, slo, origin=meta["origin"]) if has_72h else evaluate_part1_metrics_sli(ds_id, mets, slo, origin=meta["origin"])
    primary = sli_req or sli_met
    corr = correlate_signals(ds_id, "payments-api", mets, logs, spans, meta["context"], sli_met if has_72h else primary, origin=meta["origin"])
    return attribute_incident(ds_id, "payments-api", primary, corr, changes, meta["context"])


def test_attribution_covers_part1_and_part2_mechanisms_and_abstains_on_blind_spot() -> None:
    repo = FixtureTelemetryRepository(ROOT / "fixtures")

    # Scenario A (corrected): DestinationRule/ledger-service, a41f9c2, rules out older 7c21e0b
    a = _run_attr(repo, "A")
    assert a.status == IncidentStatus.ATTRIBUTED
    assert a.claim is not None
    assert a.claim.object_kind == "DestinationRule"
    assert a.claim.object_name == "ledger-service"
    assert a.claim.change_event_id in ("a41f9c2", "CFG-014", "CFG-014b")
    assert len(a.claim.ruled_out) >= 1
    assert a.certainty_level == "HIGH_EVIDENCE_CORROBORATED"

    # Scenario E: 0 config changes, pod crash -> ATTRIBUTED to crashed pod replica, SEV-2
    e = _run_attr(repo, "E")
    assert e.claim is not None
    assert "payments-api-7d9f8c6b5-x4k2p" in e.claim.object_name
    assert e.severity == Severity.SEV_2

    # Scenario I: Two changes 6m apart -> ranks pool commit d41c9e0 over payments-api deploy
    i = _run_attr(repo, "I")
    assert i.claim is not None
    assert i.claim.change_event_id == "d41c9e0"
    assert len(i.ranked_candidates) >= 2

    # Scenario J: Delayed effect -> 3h old 0be7f11 wins over 5m old notification-service 77c2d10
    j = _run_attr(repo, "J")
    assert j.claim is not None
    assert j.claim.change_event_id == "0be7f11"
    assert any("77c2d10" in r or "notification-service" in r for r in j.claim.ruled_out)

    # Scenario K: Change outside Git -> feature_flag or k8s_audit, all 4 sources listed
    k = _run_attr(repo, "K")
    assert k.claim is not None
    assert k.claim.change_event_id != ""
    assert set(k.sources_searched) == {"git", "gitops", "k8s_audit", "feature_flag"}

    # Scenario L: DB saturation outside mesh -> mesh exonerated, upstream dependency named
    ell = _run_attr(repo, "L")
    assert ell.claim is not None
    assert "ledger-service" in ell.claim.object_name
    assert "db" in ell.claim.field_path.lower() or "database" in ell.claim.narrative.lower()
    assert any("mesh" in r.lower() for r in ell.claim.ruled_out)

    # Scenario P: Blind spot (no spans, no logs, rewritten history) -> ABSTAIN (NEEDS_REVIEW / UNATTRIBUTED)
    p = _run_attr(repo, "P")
    assert p.status == IncidentStatus.NEEDS_REVIEW
    assert p.severity == Severity.UNATTRIBUTED
    assert p.claim is None
    assert p.certainty_level == "INSUFFICIENT_EVIDENCE"
    assert len(p.missing_evidence) >= 2


def test_attribution_handles_part2_variants_without_hardcoding() -> None:
    repo = FixtureTelemetryRepository(ROOT / "fixtures")

    # http2 variant: http2MaxRequests wins over maxConnections in same commit 7f0d2c4
    h2 = _run_attr(repo, "I", variant="http2")
    assert h2.claim is not None
    assert "http2MaxRequests" in h2.claim.field_path
    assert any("maxConnections" in r for r in h2.claim.ruled_out)

    # ambient-waypoint: shared waypoint + two callers
    aw = _run_attr(repo, "I", variant="ambient-waypoint")
    assert aw.claim is not None
    assert "waypoint" in aw.blast_radius["mesh_mode"] or "ledger-service-waypoint" in aw.blast_radius["affected_services"]

    # stats-missing: still attributes but flags missing pending_overflow metric explicitly
    sm = _run_attr(repo, "I", variant="stats-missing")
    assert sm.claim is not None
    assert any("upstream_rq_pending_overflow" in g for g in sm.claim.evidence_gaps)

    # authorship-ambiguity: attributes to k8s_audit kubectl edit, ruling out bot & squash-merge
    aa = _run_attr(repo, "I", variant="authorship-ambiguity")
    assert aa.claim is not None
    assert "kubectl" in aa.claim.narrative.lower() or "nadia.islam" in aa.claim.narrative.lower()
    assert any("renovate" in r or "b0b1c2d" in r for r in aa.claim.ruled_out)

    # Scenario O: Alert storm -> 1 consolidated root incident with blast radius listing storm services
    o = _run_attr(repo, "O")
    assert o.claim is not None
    assert o.claim.change_event_id == "c9e10a2"
    assert o.blast_radius["alert_storm_services_count"] >= 10
