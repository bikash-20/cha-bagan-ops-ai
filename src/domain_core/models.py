"""Pure domain models for CHA-BAGAN OPS AI (zero external dependencies)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class TelemetryOrigin(StrEnum):
    """Distinguishes real live measured telemetry from simulated/fixture data."""

    MEASURED = "measured"
    SIMULATED = "simulated"
    FIXTURE = "fixture"

    @property
    def ui_badge(self) -> str:
        """Return explicit UI provenance badge ([MEASURED] vs [SIMULATED])."""
        return "MEASURED" if self == TelemetryOrigin.MEASURED else "SIMULATED"


class IncidentStatus(StrEnum):
    """Section 9 incident lifecycle states."""

    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    ATTRIBUTED = "ATTRIBUTED"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class Severity(StrEnum):
    """Section 3 incident severity classification."""

    SEV_1 = "SEV-1"
    SEV_2 = "SEV-2"
    SEV_3 = "SEV-3"
    UNATTRIBUTED = "UNATTRIBUTED"


class AutonomyLevel(StrEnum):
    """Section 20 code-enforced agent autonomy tiers."""

    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class LadderLevel(StrEnum):
    """Ordered recovery ladder from least to most invasive (R4)."""

    RETRY_WITH_BACKOFF = "retry_with_backoff"
    REFRESH = "refresh"
    CIRCUIT_BREAK = "circuit_break"
    FALL_BACK = "fall_back"
    ROLL_BACK = "roll_back"
    QUARANTINE = "quarantine"
    ESCALATE = "escalate"


class IdempotencyClass(StrEnum):
    IDEMPOTENT = "idempotent"
    NON_IDEMPOTENT = "non-idempotent"
    IRREVERSIBLE = "irreversible"


@dataclass(frozen=True, slots=True)
class RequestObservation:
    id: str
    ts_utc: datetime
    route: str
    service_id: str
    outcome: str
    attempt_number: int
    is_canary: bool
    mesh_rejected: bool
    latency_ms: int
    origin: TelemetryOrigin = TelemetryOrigin.FIXTURE


@dataclass(frozen=True, slots=True)
class MetricSeries:
    id: str
    name: str
    metric_type: str
    labels: dict[str, str]
    window_start: datetime
    window_end: datetime
    value_scalar: float | None = None
    series_points: tuple[tuple[datetime, float | None], ...] = ()
    origin: TelemetryOrigin = TelemetryOrigin.FIXTURE


@dataclass(frozen=True, slots=True)
class LogLine:
    id: str
    ts_utc: datetime
    service_id: str
    level: str
    message: str
    trace_id: str | None = None
    request_id: str | None = None
    response_flags: str | None = None
    reporter: str | None = None
    upstream_cluster: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TraceSpan:
    id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service_id: str
    span_kind: str
    status_code: str
    start_ts_utc: datetime
    duration_ms: float
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ChangeEvent:
    id: str
    source: str
    occurred_at: datetime
    merged_at: datetime | None = None
    synced_at: datetime | None = None
    repository: str | None = None
    path: str | None = None
    object_kind: str | None = None
    object_name: str | None = None
    field_path: str | None = None
    previous_value: str | None = None
    current_value: str | None = None
    commit_sha: str | None = None
    author: str | None = None
    merged_by: str | None = None
    service_account: str | None = None
    signed: bool | None = None
    squash: bool | None = None
    message: str = ""
    is_emergency: bool = False
    change_record_id: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    signal_type: str  # metric | log | trace | change
    id: str
    summary: str
    query_hint: str
    trace_id: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AttributionClaim:
    object_kind: str
    object_name: str
    field_path: str
    previous_value: str | None
    current_value: str | None
    change_event_id: str
    ruled_out: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    narrative: str
    evidence_gaps: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SafetyGuardDecision:
    guard_name: str
    passed: bool
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ImpactSimulationEstimate:
    """Simulated pre-approval impact estimate (always distinct from measured data)."""

    expected_latency_delta_ms: float
    expected_error_budget_recovery_pct: float
    potentially_affected_services: tuple[str, ...]
    estimated_recoverable_transactions: int
    side_effects_and_risks: tuple[str, ...]
    origin: TelemetryOrigin = TelemetryOrigin.SIMULATED


@dataclass(frozen=True, slots=True)
class TrajectoryStep:
    step_index: int
    agent_role: str
    provider_used: str
    input_digest: str
    reasoning_summary: str
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    guardrail_decisions: tuple[dict[str, Any], ...]
    duration_ms: int
    tokens_used: int = 0
