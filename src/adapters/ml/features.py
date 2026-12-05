from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

ROOT_CAUSE_FEATURES = (
    "mode_pool",
    "mode_rate_limit",
    "mode_retry",
    "mode_outlier",
    "mode_upstream",
    "mode_other",
    "candidate_pool",
    "candidate_rate_limit",
    "candidate_retry",
    "candidate_outlier",
    "candidate_upstream",
    "candidate_other",
    "source_git",
    "source_gitops",
    "source_k8s_audit",
    "source_feature_flag",
    "mode_candidate_match",
    "rule_score",
    "support_count",
    "contradiction_count",
    "numeric_drop",
    "change_delta_ratio",
)

FAILURE_FEATURES = (
    "p99_latency_ms",
    "p99_delta_5m",
    "error_rate_pct",
    "error_delta_5m",
    "cpu_pct",
    "cpu_delta_5m",
    "memory_pct",
    "memory_delta_5m",
    "traffic_growth_pct",
    "retry_rate_pct",
)

_FAMILIES = ("pool", "rate_limit", "retry", "outlier", "upstream", "other")
_MODE_FAMILY = {
    "upstream_pool_or_queue_overflow": "pool",
    "mesh_local_rate_limit": "rate_limit",
    "retry_amplification_or_exhaustion": "retry",
    "upstream_host_ejection": "outlier",
    "upstream_application_or_dependency_error": "upstream",
}
_SOURCES = ("git", "gitops", "k8s_audit", "feature_flag")


def _family(value: str) -> str:
    normalized = value.lower().replace("_", "").replace("-", "")
    if any(token in normalized for token in ("http1maxpendingrequests", "maxconnections", "http2maxrequests", "connectionpool")):
        return "pool"
    if any(token in normalized for token in ("tokensperfill", "ratelimit", "tokenbucket")):
        return "rate_limit"
    if any(token in normalized for token in ("retriesattempts", "retry", "maxretries")):
        return "retry"
    if any(token in normalized for token in ("outlierdetection", "consecutive5xx", "ejection")):
        return "outlier"
    if any(token in normalized for token in ("database", "featureflag", "dependency", "upstream")):
        return "upstream"
    return "other"


def _change_values(candidate: Mapping[str, Any]) -> tuple[bool, float]:
    previous = candidate.get("previous_value")
    current = candidate.get("current_value")
    try:
        old_value = float(previous)
        new_value = float(current)
    except (TypeError, ValueError):
        return False, 0.0
    ratio = min(abs(new_value - old_value) / max(abs(old_value), 1.0), 10.0)
    return new_value < old_value, ratio


def root_cause_features(candidate: Mapping[str, Any], modes: Sequence[str]) -> list[float]:
    """Encode only observed incident modes and already-correlated change candidates."""
    mode_families = {_MODE_FAMILY[mode] for mode in modes if mode in _MODE_FAMILY}
    object_label = str(candidate.get("object_label") or "")
    candidate_family = _family(
        " ".join(
            (
                str(candidate.get("field_path") or ""),
                object_label,
                str(candidate.get("change_id") or ""),
            )
        )
    )
    source = str(candidate.get("source") or "")
    numeric_drop, change_delta_ratio = _change_values(candidate)
    values = {
        **{
            f"mode_{family}": float(family in mode_families if family != "other" else not mode_families)
            for family in _FAMILIES
        },
        **{f"candidate_{family}": float(candidate_family == family) for family in _FAMILIES},
        **{f"source_{source_name}": float(source == source_name) for source_name in _SOURCES},
        "mode_candidate_match": float(candidate_family in mode_families),
        "rule_score": float(candidate.get("score") or 0),
        "support_count": float(len(candidate.get("supporting_signals") or [])),
        "contradiction_count": float(len(candidate.get("contradicting_signals") or [])),
        "numeric_drop": float(numeric_drop),
        "change_delta_ratio": change_delta_ratio,
    }
    return [values[name] for name in ROOT_CAUSE_FEATURES]


def failure_features(observation: Mapping[str, Any]) -> list[float]:
    return [float(observation[name]) for name in FAILURE_FEATURES]
