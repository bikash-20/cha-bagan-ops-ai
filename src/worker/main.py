"""Separate outbox worker entrypoint skeleton (extended across Milestones 3-4)."""

from __future__ import annotations

import os
import time


def run_once() -> dict[str, str]:
    """Single heartbeat tick placeholder for Milestone 1 smoke verification."""
    return {"worker_id": os.getenv("WORKER_ID", "worker-1"), "status": "idle"}


def main() -> None:
    while True:
        run_once()
        time.sleep(5)


if __name__ == "__main__":
    main()
