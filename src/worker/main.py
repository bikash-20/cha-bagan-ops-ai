"""Standalone Outbox Worker draining outbox_messages via SKIP LOCKED and reporting dead-man heartbeat (R17)."""

from __future__ import annotations

import os
import time
from typing import Any

from adapters.persistence.postgres_store import create_audit_store


def process_message(store: Any, msg: dict[str, Any], worker_id: str) -> None:
    """Process one claimed outbox message idempotently and record audit trail."""
    topic = str(msg["topic"])
    payload = dict(msg.get("payload_json") or {})
    agg_id = str(msg["aggregate_id"])
    store.append_event(
        {
            "event_id": f"EVT-WRK-{msg['message_id']}",
            "entity_id": agg_id,
            "incident_id": str(payload.get("incident_id", agg_id)),
            "event_type": "indicator_computed",
            "actor": f"worker:{worker_id}",
            "note": f"Outbox dispatched {topic} ({msg['message_id']})",
            "payload": {"topic": topic, "message_id": msg["message_id"]},
        }
    )


def run_once(store: Any | None = None, worker_id: str | None = None) -> dict[str, Any]:
    """Single worker poll cycle: heartbeat + claim outbox batch + dispatch."""
    wid = worker_id or os.getenv("WORKER_ID", "worker-1")
    active_store = store or create_audit_store(os.getenv("DATABASE_URL"))
    hb = active_store.record_worker_heartbeat(wid, status="healthy")
    batch = active_store.claim_outbox_batch(wid, limit=5)

    processed = 0
    failed = 0
    for msg in batch:
        try:
            process_message(active_store, msg, wid)
            active_store.complete_outbox_message(msg["message_id"])
            processed += 1
        except Exception as exc:  # noqa: BLE001
            active_store.fail_outbox_message(msg["message_id"], str(exc)[:200])
            failed += 1

    stats = active_store.queue_stats()
    return {
        "worker_id": wid,
        "status": "processed" if processed else "idle",
        "processed": processed,
        "failed": failed,
        "heartbeat": hb,
        "queue": stats,
    }


def main() -> None:
    store = create_audit_store(os.getenv("DATABASE_URL"))
    wid = os.getenv("WORKER_ID", "worker-1")
    while True:
        run_once(store=store, worker_id=wid)
        time.sleep(3)


if __name__ == "__main__":
    main()
