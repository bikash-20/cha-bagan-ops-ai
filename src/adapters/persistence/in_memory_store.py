"""In-memory AuditStore & outbox/alert state adapter for fast tests and zero-DB mode."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

from domain_core.models import TrajectoryStep


class InMemoryAuditStore:
    """Local AuditStore adapter supporting events, idempotency, plans, outbox, heartbeats, and alerts."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.incidents: dict[str, dict[str, Any]] = {}
        self.plans: dict[str, dict[str, Any]] = {}
        self.idempotency: dict[str, dict[str, Any]] = {}
        self.trajectories: dict[str, list[TrajectoryStep]] = {}
        self.corrections: list[dict[str, Any]] = []
        self.outbox: list[dict[str, Any]] = []
        self.worker_heartbeats: dict[str, dict[str, Any]] = {}
        self.alerts: dict[str, dict[str, Any]] = {}
        self._outbox_seq = 0

    def append_event(self, event: dict[str, Any]) -> None:
        self.events.append(copy.deepcopy(event))

    def list_events(self, entity_or_incident_id: str | None = None) -> list[dict[str, Any]]:
        if not entity_or_incident_id:
            return list(self.events)
        return [
            e
            for e in self.events
            if e.get("entity_id") == entity_or_incident_id or e.get("incident_id") == entity_or_incident_id
        ]

    def get_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        return self.idempotency.get(idempotency_key)

    def save_idempotency(self, record: dict[str, Any]) -> None:
        self.idempotency[record["idempotency_key"]] = copy.deepcopy(record)

    def save_trajectory_step(self, incident_id: str, step: TrajectoryStep) -> None:
        self.trajectories.setdefault(incident_id, []).append(step)

    def list_corrections(self, signal_signature: str) -> list[dict[str, Any]]:
        return [c for c in self.corrections if c.get("signal_signature") == signal_signature]

    def list_all_corrections(self) -> list[dict[str, Any]]:
        return list(self.corrections)

    def add_correction(self, correction: dict[str, Any]) -> None:
        self.corrections.append(copy.deepcopy(correction))

    def save_incident(self, incident: dict[str, Any]) -> None:
        self.incidents[incident["id"]] = copy.deepcopy(incident)

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        return self.incidents.get(incident_id)

    def list_incidents(self) -> list[dict[str, Any]]:
        return sorted(self.incidents.values(), key=lambda x: x["created_at"])

    def save_plan(self, plan: dict[str, Any]) -> None:
        self.plans[plan["id"]] = copy.deepcopy(plan)

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        return self.plans.get(plan_id)

    def list_plans_for_incident(self, incident_id: str) -> list[dict[str, Any]]:
        return [p for p in self.plans.values() if p.get("incident_id") == incident_id]

    def enqueue_outbox(self, aggregate_id: str, topic: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._outbox_seq += 1
        msg = {
            "id": self._outbox_seq,
            "message_id": f"OUT-{self._outbox_seq:05d}",
            "aggregate_id": aggregate_id,
            "topic": topic,
            "payload_json": copy.deepcopy(payload),
            "status": "PENDING",
            "attempts": 0,
            "max_attempts": 3,
            "locked_by": None,
            "locked_until": None,
            "last_error": None,
            "created_at": datetime.now(UTC).isoformat(),
            "completed_at": None,
        }
        self.outbox.append(msg)
        return msg

    def claim_outbox_batch(self, worker_id: str, limit: int = 5) -> list[dict[str, Any]]:
        now = datetime.now(UTC)
        claimed: list[dict[str, Any]] = []
        for msg in self.outbox:
            if len(claimed) >= limit:
                break
            if msg["status"] == "PENDING" or (
                msg["status"] == "IN_FLIGHT"
                and msg["locked_until"]
                and datetime.fromisoformat(msg["locked_until"]) < now
            ):
                msg["status"] = "IN_FLIGHT"
                msg["locked_by"] = worker_id
                msg["locked_until"] = (now + timedelta(seconds=30)).isoformat()
                msg["attempts"] += 1
                claimed.append(msg)
        return claimed

    def complete_outbox_message(self, message_id: str) -> None:
        for msg in self.outbox:
            if msg["message_id"] == message_id:
                msg["status"] = "DONE"
                msg["completed_at"] = datetime.now(UTC).isoformat()

    def fail_outbox_message(self, message_id: str, error: str) -> None:
        for msg in self.outbox:
            if msg["message_id"] == message_id:
                msg["last_error"] = error
                if msg["attempts"] >= msg["max_attempts"]:
                    msg["status"] = "DEAD_LETTER"
                else:
                    msg["status"] = "PENDING"
                    msg["locked_by"] = None
                    msg["locked_until"] = None

    def record_worker_heartbeat(self, worker_id: str, status: str = "healthy") -> dict[str, Any]:
        stats = self.queue_stats()
        hb = {
            "worker_id": worker_id,
            "last_beat_at": datetime.now(UTC).isoformat(),
            "queue_depth": stats["pending_count"],
            "oldest_age_sec": stats["oldest_age_sec"],
            "status": status,
        }
        self.worker_heartbeats[worker_id] = hb
        return hb

    def list_worker_heartbeats(self) -> list[dict[str, Any]]:
        return list(self.worker_heartbeats.values())

    def queue_stats(self) -> dict[str, Any]:
        now = datetime.now(UTC)
        pending = [m for m in self.outbox if m["status"] in ("PENDING", "IN_FLIGHT")]
        oldest_age = 0.0
        if pending:
            oldest = min(datetime.fromisoformat(m["created_at"]) for m in pending)
            oldest_age = max(0.0, (now - oldest).total_seconds())
        return {
            "pending_count": len(pending),
            "done_count": sum(1 for m in self.outbox if m["status"] == "DONE"),
            "dead_letter_count": sum(1 for m in self.outbox if m["status"] == "DEAD_LETTER"),
            "oldest_age_sec": oldest_age,
        }
