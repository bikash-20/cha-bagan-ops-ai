"""Driving port (IncidentCommand) owned by domain_core."""

from __future__ import annotations

from typing import Any, Protocol


class IncidentCommand(Protocol):
    """Primary driving interface consumed by REST API, worker, and test harnesses."""

    def evaluate_dataset(self, dataset_id: str, service_id: str, actor_id: str, actor_role: str) -> dict[str, Any]: ...

    def confirm_attribution(
        self,
        incident_id: str,
        payload: dict[str, Any],
        actor_id: str,
        actor_role: str,
        actor_team: str,
    ) -> dict[str, Any]: ...

    def submit_action(
        self,
        incident_id: str,
        payload: dict[str, Any],
        actor_id: str,
        actor_role: str,
    ) -> tuple[int, dict[str, Any]]: ...

    def close_incident(
        self,
        incident_id: str,
        payload: dict[str, Any],
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]: ...
