from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Self

from adapters.persistence.postgres_store import PostgresAuditStore


class _Cursor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...] | None]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> None:
        self.calls.append((query, params))


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor
        self.committed = False

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def cursor(self) -> _Cursor:
        return self._cursor

    def commit(self) -> None:
        self.committed = True


def _store_with_fake_connection(
    root_dir: Path,
) -> tuple[PostgresAuditStore, _Cursor, _Connection]:
    store = PostgresAuditStore.__new__(PostgresAuditStore)
    store.root_dir = root_dir
    cursor = _Cursor()
    connection = _Connection(cursor)

    @contextmanager
    def connect():
        yield connection

    store._connect = connect
    return store, cursor, connection


def test_bootstrap_applies_ordered_migrations(tmp_path: Path) -> None:
    migrations = tmp_path / "db" / "migrations"
    migrations.mkdir(parents=True)
    (migrations / "001_initial_schema.sql").write_text("CREATE TABLE sample (id INT);")
    (migrations / "002_demo_run_completed_event.sql").write_text(
        "ALTER TABLE incident_events ADD CHECK (event_type = 'demo_run_completed');"
    )
    store, cursor, connection = _store_with_fake_connection(tmp_path)

    store._bootstrap_schema()

    assert cursor.calls[0][0] == "SELECT pg_advisory_xact_lock(8402026)"
    assert cursor.calls[1][0].startswith("CREATE TABLE sample")
    assert cursor.calls[2][0].startswith("ALTER TABLE incident_events")
    assert connection.committed


def test_postgres_event_store_preserves_demo_completion_type(tmp_path: Path) -> None:
    store, cursor, connection = _store_with_fake_connection(tmp_path)

    store.append_event(
        {
            "event_type": "demo_run_completed",
            "entity_id": "INC-1",
            "incident_id": "INC-1",
            "actor": "operator@example.test",
            "payload": {"request_id": "demo-request-1"},
            "note": "Demo completed",
        }
    )

    assert cursor.calls[0][1] is not None
    assert cursor.calls[0][1][3] == "demo_run_completed"
    assert connection.committed
