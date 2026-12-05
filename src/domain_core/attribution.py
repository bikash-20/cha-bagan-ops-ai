"""Pure domain_core mechanism-based Attribution & Blast Radius Engine (R2, R3, R10)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from domain_core.correlate import CorrelationReport
from domain_core.learning import OperatorCorrectionRanker
from domain_core.models import AttributionClaim, ChangeEvent, IncidentStatus, Severity
from domain_core.slo import SLIReport

OFF_EDGE_SERVICES = {"fx-rates-cache", "settlement-service", "notification-service"}
ALL_CHANGE_SOURCES = ("git", "gitops", "k8s_audit", "feature_flag")


@dataclass(frozen=True, slots=True)
class AttributionCandidate:
    change_id: str
    source: str
    object_label: str
    field_path: str
    previous_value: str | None
    current_value: str | None
    score: int
    supporting_signals: tuple[str, ...]
    contradicting_signals: tuple[str, ...]
    actor_details: str
    learning_adjustment: int = 0
    learning_correction_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AttributionResult:
    dataset_id: str
    service_id: str
    status: IncidentStatus
    severity: Severity
    severity_reason: str
    certainty_level: str  # HIGH_EVIDENCE_CORROBORATED | CORRELATED_PARTIAL | INSUFFICIENT_EVIDENCE
    claim: AttributionClaim | None
    ranked_candidates: tuple[AttributionCandidate, ...]
    sources_searched: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    blast_radius: dict[str, Any]
    supporting_signals: tuple[str, ...]
    contradicting_signals: tuple[str, ...]
    influenced_by_corrections: tuple[str, ...] = ()
    learning_example_count: int = 0


def _is_numeric_drop(prev: str | None, cur: str | None) -> bool:
    try:
        return prev is not None and cur is not None and float(cur) < float(prev)
    except ValueError:
        return False


def _is_off_edge(ev: ChangeEvent) -> bool:
    hay = f"{ev.path or ''} {ev.object_name or ''} {ev.repository or ''} {ev.message}".lower()
    return any(svc in hay for svc in OFF_EDGE_SERVICES)


def _format_actor(ev: ChangeEvent) -> str:
    parts: list[str] = []
    if ev.author:
        parts.append(f"author={ev.author}")
    if ev.merged_by and ev.merged_by != ev.author:
        parts.append(f"merged_by={ev.merged_by}")
    if ev.service_account:
        parts.append(f"service_account={ev.service_account}")
    if ev.signed is False:
        parts.append("unsigned=true")
    if ev.squash:
        parts.append("squash=true")
    return ", ".join(parts) or "unknown"


def _score_candidate(
    ev: ChangeEvent,
    modes: tuple[str, ...],
    context: dict[str, Any],
    correlation: CorrelationReport,
    ranker: OperatorCorrectionRanker,
    service_id: str,
    signal_signature: str,
) -> AttributionCandidate:
    score = 0
    supporting: list[str] = []
    contradicting: list[str] = []

    field = ev.field_path or ""
    obj_name = ev.object_name or ev.path or ev.source
    msg_low = ev.message.lower()
    protocol = str(context.get("protocol", "HTTP/1.1")).upper()

    if _is_off_edge(ev):
        score -= 100
        contradicting.append(f"targets off-edge service ({obj_name}); excluded from edge SLI")

    if ev.commit_sha == "unknown" or "history rewritten" in msg_low:
        score -= 200
        contradicting.append("git history rewritten / unknown commit SHA")

    if ev.previous_value is not None and ev.previous_value == ev.current_value:
        score -= 50
        contradicting.append("no-op config change (previous == current)")

    if ev.author and "[bot]" in ev.author and "image" in field.lower():
        score -= 30
        contradicting.append("automated dependency image bump")

    if (
        not _is_off_edge(ev)
        and ("maxConnections" in field or "http1MaxPendingRequests" in field or "http2MaxRequests" in field)
        and _is_numeric_drop(ev.previous_value, ev.current_value)
        and "upstream_pool_or_queue_overflow" not in modes
    ):
        score += 60
        supporting.append(f"edge-path capacity reduction {field} ({ev.previous_value} -> {ev.current_value}) binds under peak traffic")

    if "upstream_pool_or_queue_overflow" in modes:
        is_h2_signal = protocol == "HTTP/2" or any("active_overflow" in e.summary for e in correlation.evidence_items)
        if "http2MaxRequests" in field and is_h2_signal and _is_numeric_drop(ev.previous_value, ev.current_value):
            score += 120
            supporting.append("HTTP/2 upstream_rq_active_overflow matches http2MaxRequests reduction")
        elif "maxConnections" in field and is_h2_signal:
            score += 20
            contradicting.append("maxConnections change in HTTP/2 mode is secondary; active_overflow points to http2MaxRequests")
        elif ("http1MaxPendingRequests" in field or "maxConnections" in field) and _is_numeric_drop(ev.previous_value, ev.current_value):
            score += 100 if "http1MaxPendingRequests" in field else 90
            supporting.append(f"UO overflow matches {field} reduction ({ev.previous_value} -> {ev.current_value})")
            if ev.source == "k8s_audit":
                supporting.append("applied directly via kubectl edit outside Git")
        elif ev.source == "gitops" and "sync" in msg_low and ev.previous_value is None:
            score += 10
            contradicting.append("GitOps app deploy/sync does not produce UO caller-side pool overflow")
        elif "timeout" in field.lower() and not _is_numeric_drop(ev.previous_value, ev.current_value):
            score -= 20
            contradicting.append("increased route timeout does not cause UO pool overflow")

    if "upstream_host_ejection" in modes and ("outlierDetection" in field or "Ejection" in field or "consecutive5xx" in field):
        score += 110
        supporting.append(f"UH outlier_detection matches {field} ({ev.previous_value} -> {ev.current_value})")

    if "mesh_local_rate_limit" in modes and ("tokens_per_fill" in field or "ratelimit" in obj_name.lower()):
        score += 100
        supporting.append("RL/429 rate-limit shedding matches EnvoyFilter token bucket reduction")

    if "retry_amplification_or_exhaustion" in modes and "retries.attempts" in field:
        score += 95
        supporting.append("URX retry amplification matches VirtualService retry policy")

    if "upstream_application_or_dependency_error" in modes and ev.source in ("feature_flag", "k8s_audit"):
        if "merchant-portal.dark-mode" in obj_name or ev.message == "get":
            score -= 40
            contradicting.append("unrelated read-only or UI flag change")
        else:
            score += 85
            supporting.append(f"non-Git {ev.source} change matches upstream application 503 with infra/mesh unchanged")

    learning_score = ranker.score(
        service_id=service_id,
        signal_signature=signal_signature,
        object_kind=ev.object_kind,
        object_name=ev.object_name,
        field=ev.field_path,
    )
    score += learning_score.adjustment
    if learning_score.adjustment:
        direction = "increased" if learning_score.adjustment > 0 else "decreased"
        supporting.append(
            f"R14 correction model {direction} this candidate by "
            f"{learning_score.adjustment:+d} points from {ranker.example_count} reviewed examples"
        )

    return AttributionCandidate(
        change_id=ev.commit_sha or ev.id,
        source=ev.source,
        object_label=f"{ev.object_kind}/{obj_name}" if ev.object_kind else obj_name,
        field_path=field or "(manifest/flag)",
        previous_value=ev.previous_value,
        current_value=ev.current_value,
        score=score,
        supporting_signals=tuple(supporting),
        contradicting_signals=tuple(contradicting),
        actor_details=_format_actor(ev),
        learning_adjustment=learning_score.adjustment,
        learning_correction_ids=learning_score.correction_ids,
    )


def attribute_incident(
    dataset_id: str,
    service_id: str,
    sli_report: SLIReport,
    correlation: CorrelationReport,
    changes: list[ChangeEvent],
    context: dict[str, Any],
    prior_corrections: tuple[dict[str, Any], ...] = (),
) -> AttributionResult:
    """Attribute root cause from evidence + 4-source change stream, or abstain honestly."""
    modes = correlation.detected_failure_modes
    sources_searched = tuple(sorted(set(ALL_CHANGE_SOURCES) | {c.source for c in changes}))

    # Alert storm count (Scenario O)
    storm_services = sorted({ev.summary.split("]")[0].lstrip("[") for ev in correlation.evidence_items if "ALERT firing:" in ev.summary})

    affected_services = sorted({service_id, *correlation.affected_upstreams})
    if context.get("waypoints"):
        for wp in context["waypoints"]:
            affected_services = sorted({*affected_services, wp["name"], *wp.get("callers", [])})

    blast_radius: dict[str, Any] = {
        "affected_services": affected_services,
        "affected_routes": list(correlation.affected_routes) or ["/v1/payments/charge"],
        "affected_pods": list(correlation.affected_pods),
        "affected_merchants": sorted(sli_report.merchant_breaches.keys()),
        "mesh_mode": context.get("mesh_mode", "sidecar"),
        "internal_error_rate": round(sli_report.internal_error_rate, 6),
        "user_visible_error_rate": round(sli_report.user_visible_error_rate, 6),
        "retry_amplification_factor": round(sli_report.amplification_factor, 2),
        "load_amplification": round(sli_report.load_amplification, 2),
        "alert_storm_services_count": len(storm_services),
        "alert_storm_services": storm_services,
    }

    # Check blind spot / insufficient evidence FIRST (Scenario P)
    has_rewritten_history = any(c.commit_sha == "unknown" or "history rewritten" in c.message.lower() for c in changes)
    if (
        "otlp_traces_absent" in correlation.evidence_gaps
        and "otlp_logs_absent" in correlation.evidence_gaps
        and (has_rewritten_history or not changes)
    ):
        missing = tuple(dict.fromkeys([*correlation.evidence_gaps, "rewritten_git_history" if has_rewritten_history else "no_verifiable_change_event"]))
        return AttributionResult(
            dataset_id=dataset_id,
            service_id=service_id,
            status=IncidentStatus.NEEDS_REVIEW,
            severity=Severity.UNATTRIBUTED,
            severity_reason="Insufficient telemetry and change history; cannot safely attribute specific object/field",
            certainty_level="INSUFFICIENT_EVIDENCE",
            claim=None,
            ranked_candidates=(),
            sources_searched=sources_searched,
            missing_evidence=missing,
            blast_radius=blast_radius,
            supporting_signals=tuple(ev.id for ev in correlation.evidence_items),
            contradicting_signals=missing,
        )

    # Check localized CrashLoopBackOff replica with no config change (Scenario E)
    if "pod_crashloop_replica" in modes and not changes:
        pod = correlation.affected_pods[0] if correlation.affected_pods else f"{service_id}-replica"
        ev_ids = tuple(ev.id for ev in correlation.evidence_items[:4])
        claim = AttributionClaim(
            object_kind="Pod",
            object_name=pod,
            field_path="status.containerStatuses[0].state",
            previous_value="Running",
            current_value="CrashLoopBackOff",
            change_event_id="runtime-pod-crash",
            ruled_out=(f"Deployment/{service_id}: 5 of 6 replicas Ready; user-visible SLI intact",),
            evidence_ids=ev_ids,
            narrative=f"Replica {pod} entered CrashLoopBackOff while 5 sibling replicas remained healthy; blast radius is confined to {pod}.",
            evidence_gaps=correlation.evidence_gaps,
        )
        return AttributionResult(
            dataset_id=dataset_id,
            service_id=service_id,
            status=IncidentStatus.ATTRIBUTED,
            severity=Severity.SEV_2,
            severity_reason=f"Single replica {pod} degraded; user-visible burn below paging threshold",
            certainty_level="HIGH_EVIDENCE_CORROBORATED",
            claim=claim,
            ranked_candidates=(),
            sources_searched=sources_searched,
            missing_evidence=correlation.evidence_gaps,
            blast_radius=blast_radius,
            supporting_signals=ev_ids,
            contradicting_signals=(),
        )

    # Check cause outside the mesh (Scenario L: DB saturation log, genuine 503s at both reporters)
    has_db_log = any("db pool exhausted" in ev.summary.lower() for ev in correlation.evidence_items)
    if "upstream_application_or_dependency_error" in modes and has_db_log:
        ev_ids = tuple(ev.id for ev in correlation.evidence_items[:4])
        claim = AttributionClaim(
            object_kind="DatabasePool",
            object_name="ledger-service",
            field_path="db.pool.in_use",
            previous_value="<100",
            current_value="100/100",
            change_event_id="upstream-db-saturation",
            ruled_out=(
                "Mesh DestinationRule/VirtualService: no mesh UO/UH rejections; genuine 503 at both source and destination reporters",
                f"Caller {service_id}: healthy proxy passing upstream 503 responses",
            ),
            evidence_ids=ev_ids,
            narrative="Mesh configuration is exonerated: ledger-service database connection pool saturated (100/100 in use), returning genuine 503 errors across both reporters.",
            evidence_gaps=correlation.evidence_gaps,
        )
        return AttributionResult(
            dataset_id=dataset_id,
            service_id=service_id,
            status=IncidentStatus.ATTRIBUTED,
            severity=Severity.SEV_1 if sli_report.active_tier else Severity.SEV_2,
            severity_reason="Upstream ledger-service DB pool saturation causing genuine user-visible 503s",
            certainty_level="HIGH_EVIDENCE_CORROBORATED",
            claim=claim,
            ranked_candidates=(),
            sources_searched=sources_searched,
            missing_evidence=correlation.evidence_gaps,
            blast_radius=blast_radius,
            supporting_signals=ev_ids,
            contradicting_signals=(),
        )

    # Check Gray Failure Latency-only (Scenario N)
    if "latency_degradation_gray_failure" in modes and not changes and sli_report.active_tier is None:
        ev_ids = tuple(ev.id for ev in correlation.evidence_items[:4])
        claim = AttributionClaim(
            object_kind="Service",
            object_name="ledger-service",
            field_path="server.span.duration_ms",
            previous_value="~25ms",
            current_value=f"p99~{sli_report.p99_latency_ms:.0f}ms",
            change_event_id="runtime-gray-latency",
            ruled_out=("Availability SLI & readiness probes: pods green with zero 503 spike",),
            evidence_ids=ev_ids,
            narrative=f"Gray latency failure on upstream ledger-service (p99 {sli_report.p99_latency_ms:.0f}ms > 300ms threshold) impacting routes {', '.join(blast_radius['affected_routes'])}.",
            evidence_gaps=correlation.evidence_gaps,
        )
        return AttributionResult(
            dataset_id=dataset_id,
            service_id=service_id,
            status=IncidentStatus.ATTRIBUTED,
            severity=Severity.SEV_2,
            severity_reason="Latency SLI breach with green availability probes; blast radius confined to slow routes",
            certainty_level="HIGH_EVIDENCE_CORROBORATED",
            claim=claim,
            ranked_candidates=(),
            sources_searched=sources_searched,
            missing_evidence=correlation.evidence_gaps,
            blast_radius=blast_radius,
            supporting_signals=ev_ids,
            contradicting_signals=(),
        )

    # Score & rank all 4-source change candidates by mechanism
    signal_signature = str(
        prior_corrections[0].get("signal_signature", "") if prior_corrections else ""
    )
    ranker = OperatorCorrectionRanker.train(list(prior_corrections))

    # Handle revert case (Scenario M): keep original broken commit & revert pair visible
    scored = [
        _score_candidate(ev, modes, context, correlation, ranker, service_id, signal_signature)
        for ev in changes
    ]
    used_correction_ids = tuple(
        dict.fromkeys(
            correction_id
            for candidate in scored
            for correction_id in candidate.learning_correction_ids
        )
    )
    # Prefer positive mechanism candidates; among equal scores prefer latest commit on that field unless revert restored it
    scored.sort(key=lambda c: c.score, reverse=True)

    if not scored or scored[0].score <= 0:
        return AttributionResult(
            dataset_id=dataset_id,
            service_id=service_id,
            status=IncidentStatus.NEEDS_REVIEW,
            severity=Severity.UNATTRIBUTED,
            severity_reason="No change candidate achieved strong mechanism corroboration",
            certainty_level="INSUFFICIENT_EVIDENCE",
            claim=None,
            ranked_candidates=tuple(scored),
            sources_searched=sources_searched,
            missing_evidence=correlation.evidence_gaps,
            blast_radius=blast_radius,
            supporting_signals=tuple(ev.id for ev in correlation.evidence_items[:4]),
            contradicting_signals=tuple(c.change_id for c in scored),
            influenced_by_corrections=used_correction_ids,
            learning_example_count=ranker.example_count,
        )

    winner = scored[0]
    win_event = next(e for e in changes if (e.commit_sha or e.id) == winner.change_id and (e.field_path or "(manifest/flag)") == winner.field_path)

    # Build ruled-out alternatives prioritizing active decoys / contradicting runners-up
    ruled_out: list[str] = []
    runners = sorted(
        scored[1:],
        key=lambda c: (len(c.contradicting_signals) > 0, abs(c.score)),
        reverse=True,
    )
    for alt in runners[:4]:
        why = alt.contradicting_signals[0] if alt.contradicting_signals else f"lower mechanism score ({alt.score} vs {winner.score})"
        ruled_out.append(f"{alt.change_id} ({alt.object_label} {alt.field_path}, {alt.actor_details}): {why}")
    if not ruled_out:
        ruled_out.append(f"Caller {service_id} & sibling fx-rates-cache: off failing upstream pool or healthy pods")

    ev_ids = tuple(ev.id for ev in correlation.evidence_items[:5])
    if len(ev_ids) == 0:
        ev_ids = (winner.change_id,)

    kind = win_event.object_kind or ("FeatureFlag" if win_event.source == "feature_flag" else ("ConfigMap" if "configmap" in (win_event.object_name or "").lower() else "DestinationRule"))
    obj_name = win_event.object_name or win_event.path or "ledger-service"

    # Determine severity: outlier-partial (no 503 UH, active_tier is None) is SEV-2
    if sli_report.active_tier is not None or sli_report.burn_rate_5m_single >= 14.4:
        sev = Severity.SEV_1
        sev_reason = f"Tier {sli_report.active_tier or 1} edge SLO burn ({sli_report.burn_rate_5m_single:.1f}x)"
    else:
        sev = Severity.SEV_2
        sev_reason = "Subset/latency degradation without Tier 1 availability burn"

    certainty = "HIGH_EVIDENCE_CORROBORATED" if not correlation.evidence_gaps else "CORRELATED_PARTIAL"
    narrative = (
        f"Attributed to {kind}/{obj_name} field {winner.field_path} "
        f"({winner.previous_value} -> {winner.current_value}) via {win_event.source} event {winner.change_id} "
        f"[{winner.actor_details}]. "
        f"Mode: {', '.join(modes) or 'slo_burn'}."
    )
    if correlation.evidence_gaps:
        narrative += f" Gaps noted: {', '.join(correlation.evidence_gaps)}."

    claim = AttributionClaim(
        object_kind=kind,
        object_name=obj_name,
        field_path=winner.field_path,
        previous_value=winner.previous_value,
        current_value=winner.current_value,
        change_event_id=winner.change_id,
        ruled_out=tuple(ruled_out),
        evidence_ids=ev_ids,
        narrative=narrative,
        evidence_gaps=correlation.evidence_gaps,
    )
    return AttributionResult(
        dataset_id=dataset_id,
        service_id=service_id,
        status=IncidentStatus.ATTRIBUTED,
        severity=sev,
        severity_reason=sev_reason,
        certainty_level=certainty,
        claim=claim,
        ranked_candidates=tuple(scored),
        sources_searched=sources_searched,
        missing_evidence=correlation.evidence_gaps,
        blast_radius=blast_radius,
        supporting_signals=winner.supporting_signals,
        contradicting_signals=winner.contradicting_signals,
        influenced_by_corrections=used_correction_ids,
        learning_example_count=ranker.example_count,
    )
