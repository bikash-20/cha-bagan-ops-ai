"""Clock adapters implementing ports.driven.Clock."""

from __future__ import annotations

from datetime import UTC, datetime


class SystemUTCClock:
    """Live UTC wall clock."""

    def now_utc(self) -> datetime:
        return datetime.now(UTC)


class FrozenDeterministicClock:
    """Deterministic clock for replay and unit tests."""

    def __init__(self, fixed_utc: datetime) -> None:
        self._fixed = fixed_utc.astimezone(UTC)

    def now_utc(self) -> datetime:
        return self._fixed

    def advance(self, delta_seconds: float) -> None:
        from datetime import timedelta

        self._fixed = self._fixed + timedelta(seconds=delta_seconds)
