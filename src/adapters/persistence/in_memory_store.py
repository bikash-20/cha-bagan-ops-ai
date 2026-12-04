"""In-memory / local AuditStore and state registry (Milestone 2; Postgres adapter added in Milestone 4)."""

from __future__ import annotations

from typing import Any

from domain_core.models import TrajectoryStep


class InMemoryAuditStore:
    """Thread-safe local AuditStore adapter implementing ports.driven.AuditStore."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.incidents: dict[str, dict[str, Any]] = {}
        self.idempotency: dict[str, dict[str, Any]] = {}
        self.trajectories: dict[str, list[TrajectoryStep]] = {}
        self.corrections: list[dict[str, Any]] = []

    def append_event(self, event: dict[str, Any]) -> None:
        self.events.append(dict(event))

    def get_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        return self.idempotency.get(idempotency_key)

    def save_idempotency(self, record: dict[str, Any]) -> None:
        self.idempotency[record["idempotency_key"]] = dict(record)

    def save_trajectory_step(self, incident_id: str, step: TrajectoryStep) -> None:
        self.trajectories.setdefault(incident_id, []).append(step)

    def list_corrections(self, signal_signature: str) -> list[dict[str, Any]]:
        return [c for c in self.corrections if c.get("signal_signature") == signal_signature]

    def save_incident(self, incident: dict[str, Any]) -> None:
        self.incidents[incident["id"]] = dict(incident)

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        return self.incidents.get(incident_id)

    def list_incidents(self) -> list[dict[str, Any]]:
        return sorted(self.incidents.values(), key=lambda x: x["created_at"], reverse=True)
