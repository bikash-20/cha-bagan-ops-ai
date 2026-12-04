"""Outbound resilience primitives: CircuitBreaker and QueryBudgetTracker (Section 19, R9)."""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class CircuitBreaker:
    """Trips after consecutive failures and cools down without blocking sibling adapters."""

    name: str
    failure_threshold: int = 3
    cooldown_seconds: float = 30.0
    _failures: int = 0
    _opened_at: float | None = None
    last_error: str | None = None

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if (time.monotonic() - self._opened_at) >= self.cooldown_seconds:
            # Half-open transition: allow one probe
            self._opened_at = None
            return False
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None
        self.last_error = None

    def record_failure(self, err: str) -> None:
        self._failures += 1
        self.last_error = err
        if self._failures >= self.failure_threshold:
            self._opened_at = time.monotonic()

    def status_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "state": "OPEN" if self.is_open else "CLOSED",
            "consecutive_failures": self._failures,
            "last_error": self.last_error,
        }


@dataclass
class QueryBudgetTracker:
    """Bounds the platform's own query fan-out against telemetry backends (R9, 14C)."""

    max_queries: int = 50
    used_queries: int = 0

    def try_consume(self, count: int = 1) -> bool:
        if self.used_queries + count > self.max_queries:
            return False
        self.used_queries += count
        return True

    def reset(self) -> None:
        self.used_queries = 0
