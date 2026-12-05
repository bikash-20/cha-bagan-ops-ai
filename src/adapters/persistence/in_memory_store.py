"""In-memory AuditStore & outbox/alert state adapter for fast tests and zero-DB mode."""

from __future__ import annotations

import copy
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from domain_core.models import TrajectoryStep


class InMemoryAuditStore:
    """Local AuditStore adapter supporting events, idempotency, plans, outbox, heartbeats, and alerts."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.events: list[dict[str, Any]] = []
        self.incidents: dict[str, dict[str, Any]] = {}
        self.plans: dict[str, dict[str, Any]] = {}
        self.idempotency: dict[str, dict[str, Any]] = {}
        self.trajectories: dict[str, list[TrajectoryStep]] = {}
        self.corrections: list[dict[str, Any]] = []
        self.learning_feedback: list[dict[str, Any]] = []
        self.outbox: list[dict[str, Any]] = []
        self.worker_heartbeats: dict[str, dict[str, Any]] = {}
        self.alerts: dict[str, dict[str, Any]] = {}
        self.runtime_controls: dict[str, Any] | None = None
        self._outbox_seq = 0

    def append_event(self, event: dict[str, Any]) -> None:
        with self._lock:
            self.events.append(copy.deepcopy(event))

    def list_events(self, entity_or_incident_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if not entity_or_incident_id:
                return list(self.events)
            return [
                e
                for e in self.events
                if e.get("entity_id") == entity_or_incident_id or e.get("incident_id") == entity_or_incident_id
            ]

    def get_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self.idempotency.get(idempotency_key)
            return copy.deepcopy(rec) if rec is not None else None

    def save_idempotency(self, record: dict[str, Any]) -> None:
        with self._lock:
            self.idempotency[record["idempotency_key"]] = copy.deepcopy(record)

    def next_trajectory_step_index(self, incident_id: str) -> int:
        with self._lock:
            return len(self.trajectories.get(incident_id, [])) + 1

    def save_trajectory_step(self, incident_id: str, step: TrajectoryStep) -> None:
        with self._lock:
            self.trajectories.setdefault(incident_id, []).append(step)

    def list_corrections(self, signal_signature: str) -> list[dict[str, Any]]:
        with self._lock:
            return [c for c in self.corrections if c.get("signal_signature") == signal_signature]

    def list_all_corrections(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.corrections)

    def add_correction(self, correction: dict[str, Any]) -> None:
        with self._lock:
            self.corrections.append(copy.deepcopy(correction))

    def list_learning_feedback(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self.learning_feedback)

    def add_learning_feedback(self, feedback: dict[str, Any]) -> None:
        with self._lock:
            self.learning_feedback.append(copy.deepcopy(feedback))

    def save_incident(self, incident: dict[str, Any]) -> None:
        with self._lock:
            self.incidents[incident["id"]] = copy.deepcopy(incident)

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        with self._lock:
            inc = self.incidents.get(incident_id)
            return copy.deepcopy(inc) if inc is not None else None

    def list_incidents(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(x) for x in sorted(self.incidents.values(), key=lambda x: x["created_at"])]

    def save_plan(self, plan: dict[str, Any]) -> None:
        with self._lock:
            self.plans[plan["id"]] = copy.deepcopy(plan)

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self._lock:
            plan = self.plans.get(plan_id)
            return copy.deepcopy(plan) if plan is not None else None

    def list_plans_for_incident(self, incident_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(p) for p in self.plans.values() if p.get("incident_id") == incident_id]

    def get_runtime_controls(self) -> dict[str, Any] | None:
        return copy.deepcopy(self.runtime_controls) if self.runtime_controls is not None else None

    def save_runtime_controls(
        self,
        kill_switch: bool,
        default_autonomy: str,
        active_adapters: dict[str, str],
        updated_by: str = "system",
    ) -> None:
        self.runtime_controls = {
            "kill_switch": bool(kill_switch),
            "default_autonomy": str(default_autonomy),
            "active_adapters": dict(active_adapters),
            "updated_by": updated_by,
        }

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
