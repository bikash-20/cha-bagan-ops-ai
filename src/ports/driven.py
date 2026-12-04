"""Driven ports owned by domain_core (implemented exclusively by adapters)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from domain_core.models import (
    ChangeEvent,
    LogLine,
    MetricSeries,
    RequestObservation,
    TraceSpan,
    TrajectoryStep,
)


class MetricsQuery(Protocol):
    def list_requests(self, dataset_id: str, service_id: str) -> list[RequestObservation]: ...

    def list_metrics(self, dataset_id: str, service_id: str | None = None) -> list[MetricSeries]: ...


class LogQuery(Protocol):
    def list_logs(
        self,
        dataset_id: str,
        service_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[LogLine]: ...


class TraceQuery(Protocol):
    def list_spans(
        self,
        dataset_id: str,
        service_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[TraceSpan]: ...


class ChangeEventPort(Protocol):
    def list_changes(
        self,
        dataset_id: str,
        sources: tuple[str, ...] = ("git", "gitops", "k8s_audit", "feature_flag"),
    ) -> list[ChangeEvent]: ...


class RemediationPort(Protocol):
    def dry_run(self, action: str, target: str, params: dict[str, Any]) -> dict[str, Any]: ...

    def execute(self, action: str, target: str, params: dict[str, Any], idempotency_key: str) -> dict[str, Any]: ...

    def compensate(self, step_record: dict[str, Any]) -> dict[str, Any]: ...


class ReasoningPort(Protocol):
    def step(
        self,
        prompt_payload: dict[str, Any],
        allowed_tools: tuple[str, ...],
        role: str,
    ) -> dict[str, Any]: ...


class NotificationPort(Protocol):
    def publish(self, event_type: str, payload: dict[str, Any]) -> None: ...


class AuditStore(Protocol):
    def append_event(self, event: dict[str, Any]) -> None: ...

    def get_idempotency(self, idempotency_key: str) -> dict[str, Any] | None: ...

    def save_idempotency(self, record: dict[str, Any]) -> None: ...

    def save_trajectory_step(self, incident_id: str, step: TrajectoryStep) -> None: ...

    def list_corrections(self, signal_signature: str) -> list[dict[str, Any]]: ...


class Clock(Protocol):
    def now_utc(self) -> datetime: ...
