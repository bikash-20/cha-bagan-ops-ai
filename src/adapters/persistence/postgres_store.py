"""PostgreSQL HA AuditStore adapter using psycopg + FOR UPDATE SKIP LOCKED outbox (R5, R17)."""

from __future__ import annotations

import json
import queue
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from domain_core.models import TrajectoryStep


class PostgresAuditStore:
    """Multi-instance PostgreSQL store backed by ordered SQL migrations."""

    def __init__(self, database_url: str, root_dir: Path | None = None, pool_size: int = 20) -> None:
        self.database_url = database_url
        self.root_dir = root_dir or Path(__file__).resolve().parent.parent.parent.parent
        self._pool: queue.LifoQueue[psycopg.Connection[dict[str, Any]]] = queue.LifoQueue(maxsize=pool_size)
        self._sem = threading.BoundedSemaphore(pool_size)
        self._bootstrap_schema()

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        """Bounded LIFO connection pool preventing PostgreSQL max_connections exhaustion under load."""
        self._sem.acquire()
        conn: psycopg.Connection[dict[str, Any]] | None = None
        try:
            try:
                conn = self._pool.get_nowait()
                if conn.closed or conn.broken:
                    conn = None
            except queue.Empty:
                conn = None

            if conn is None:
                conn = psycopg.connect(self.database_url, row_factory=dict_row)

            yield conn

            if not conn.closed and not conn.broken:
                if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                    conn.rollback()
                self._pool.put_nowait(conn)
                conn = None
        except Exception:
            if conn is not None and not conn.closed:
                conn.close()
            conn = None
            raise
        finally:
            if conn is not None and not conn.closed:
                conn.close()
            self._sem.release()

    def _bootstrap_schema(self) -> None:
        migrations_dir = self.root_dir / "db" / "migrations"
        migration_paths = sorted(migrations_dir.glob("*.sql"))
        if not migration_paths:
            return
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(8402026)")
            for migration_path in migration_paths:
                cur.execute(migration_path.read_text(encoding="utf-8"))
            # Seed challenge services so foreign keys on incidents/error_budgets always succeed
            services = [
                ("payments-api", "Payments API", "TEAM-PAYMENTS", True, ["ledger-service", "kyc-service", "fx-rates-service"]),
                ("ledger-service", "Ledger Core", "TEAM-LEDGER", True, ["ledger-postgres"]),
                ("kyc-service", "Identity & KYC", "TEAM-RISK", True, []),
                ("fx-rates-service", "FX Rates", "TEAM-PLATFORM", True, []),
                ("fx-rates-cache", "FX Rates Cache", "TEAM-PLATFORM", False, []),
                ("settlement-service", "Settlement", "TEAM-SETTLEMENT", False, []),
                ("notification-service", "Notifications", "TEAM-PLATFORM", False, []),
                ("gateway-edge", "Edge Gateway", "TEAM-PLATFORM", True, ["payments-api"]),
            ]
            for sid, name, team, edge, deps in services:
                cur.execute(
                    """
                    INSERT INTO services (service_id, name, owning_team, edge_path, upstream_deps)
                    VALUES (%s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (service_id) DO NOTHING
                    """,
                    (sid, name, team, edge, json.dumps(deps)),
                )
            conn.commit()

    def _ensure_dataset_row(self, cur: psycopg.Cursor[dict[str, Any]], incident: dict[str, Any]) -> None:
        ds_id = str(incident["dataset_id"])
        origin = str(incident.get("origin", "fixture"))
        if origin not in ("measured", "simulated", "fixture"):
            origin = "fixture"
        cur.execute(
            """
            INSERT INTO telemetry_datasets (
                dataset_id, telemetry_origin, source_kind, scenario_code, reading_mode,
                window_start, window_end, context_json
            )
            VALUES (%s, %s, %s, %s, %s, NOW(), NOW(), '{}'::jsonb)
            ON CONFLICT (dataset_id) DO NOTHING
            """,
            (ds_id, origin, "fault_injection" if origin == "simulated" else "part2_advanced", ds_id, "corrected"),
        )

    def append_event(self, event: dict[str, Any]) -> None:
        ev_type = str(event.get("event_type", "indicator_computed"))
        allowed = {
            "incident_detected", "indicator_computed", "cause_attributed", "cause_declined",
            "severity_changed", "plan_proposed", "approval_requested", "action_executed",
            "action_replayed", "action_refused", "recovery_verified", "incident_resolved",
            "incident_escalated", "incident_reopened", "prompt_injection_detected",
            "guardrail_rejected", "correction_recorded", "demo_run_completed",
        }
        mapped_type = ev_type if ev_type in allowed else "indicator_computed"
        payload = dict(event.get("payload") or {})
        payload["raw_event_type"] = ev_type
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO incident_events (
                    event_id, entity_id, incident_id, event_type, actor_id, actor_role, payload_json, note
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                ON CONFLICT (event_id) DO NOTHING
                """,
                (
                    str(event.get("event_id") or f"EVT-{uuid.uuid4().hex[:10]}"),
                    str(event["entity_id"]),
                    str(event["incident_id"]),
                    mapped_type,
                    str(event.get("actor", "system")),
                    "SYSTEM",
                    json.dumps(payload, default=str),
                    str(event.get("note", "")),
                ),
            )
            conn.commit()

    def list_events(self, entity_or_incident_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            if entity_or_incident_id:
                cur.execute(
                    """
                    SELECT event_id, entity_id, incident_id, event_type, actor_id, occurred_at, note, payload_json
                    FROM incident_events
                    WHERE entity_id = %s OR incident_id = %s
                    ORDER BY seq_id ASC
                    """,
                    (entity_or_incident_id, entity_or_incident_id),
                )
            else:
                cur.execute(
                    """
                    SELECT event_id, entity_id, incident_id, event_type, actor_id, occurred_at, note, payload_json
                    FROM incident_events
                    ORDER BY seq_id ASC
                    """
                )
            rows = cur.fetchall()
        out = []
        for r in rows:
            p = dict(r["payload_json"] or {})
            out.append(
                {
                    "event_id": r["event_id"],
                    "entity_id": r["entity_id"],
                    "incident_id": r["incident_id"],
                    "event_type": p.get("raw_event_type", r["event_type"]),
                    "actor": r["actor_id"],
                    "timestamp": r["occurred_at"].isoformat(),
                    "note": r["note"],
                    "payload": p,
                }
            )
        return out

    def get_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT idempotency_key, incident_id, action_id, status_code, response_json, replay_count
                FROM idempotency_records
                WHERE idempotency_key = %s
                """,
                (idempotency_key,),
            )
            row = cur.fetchone()
        return dict(row) if row else None

    def save_idempotency(self, record: dict[str, Any]) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO idempotency_records (
                    idempotency_key, incident_id, action_id, actor_id, request_hash, status_code, response_json, replay_count
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                ON CONFLICT (idempotency_key) DO UPDATE SET
                    replay_count = EXCLUDED.replay_count,
                    last_replayed_at = NOW()
                """,
                (
                    record["idempotency_key"],
                    record["incident_id"],
                    record.get("action_id"),
                    str(record.get("actor_id", "api")),
                    record["idempotency_key"],
                    int(record.get("status_code", 200)),
                    json.dumps(record["response_json"], default=str),
                    int(record.get("replay_count", 0)),
                ),
            )
            conn.commit()

    def next_trajectory_step_index(self, incident_id: str) -> int:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(step_index), 0) + 1 AS next_idx FROM agent_trajectories WHERE incident_id = %s",
                (incident_id,),
            )
            row = cur.fetchone()
        return int(row["next_idx"]) if row else 1

    def save_trajectory_step(self, incident_id: str, step: TrajectoryStep) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agent_trajectories (
                    step_id, incident_id, step_index, agent_role, provider_used, input_digest,
                    reasoning_summary, tool_name, arguments_json, result_json, guardrail_decisions_json,
                    duration_ms, tokens_used
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s)
                ON CONFLICT (incident_id, step_index) DO NOTHING
                """,
                (
                    f"STEP-{incident_id}-{step.step_index}",
                    incident_id,
                    step.step_index,
                    step.agent_role,
                    step.provider_used,
                    step.input_digest,
                    step.reasoning_summary,
                    step.tool_name,
                    json.dumps(step.arguments, default=str),
                    json.dumps(step.result, default=str),
                    json.dumps(list(step.guardrail_decisions), default=str),
                    step.duration_ms,
                    step.tokens_used,
                ),
            )
            conn.commit()

    def list_corrections(self, signal_signature: str) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT correction_id, incident_id, correction_type, service_id, signal_signature, original_json, corrected_json, rationale, actor_id AS actor
                FROM operator_corrections
                WHERE signal_signature = %s
                ORDER BY created_at ASC
                """,
                (signal_signature,),
            )
            return [dict(r) for r in cur.fetchall()]

    def list_all_corrections(self) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT correction_id, incident_id, correction_type, service_id, signal_signature, original_json, corrected_json, rationale, actor_id AS actor
                FROM operator_corrections
                ORDER BY created_at ASC
                """
            )
            return [dict(r) for r in cur.fetchall()]

    def add_correction(self, correction: dict[str, Any]) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO operator_corrections (
                    correction_id, incident_id, correction_type, service_id, signal_signature,
                    original_json, corrected_json, rationale, actor_id, actor_role
                )
                VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s)
                ON CONFLICT (correction_id) DO NOTHING
                """,
                (
                    correction["correction_id"],
                    correction["incident_id"],
                    str(correction.get("correction_type", "attribution")),
                    str(correction.get("service_id", "payments-api")),
                    correction["signal_signature"],
                    json.dumps(correction.get("original_json", {}), default=str),
                    json.dumps(correction.get("corrected_json", {}), default=str),
                    str(correction.get("rationale", "")),
                    str(correction.get("actor", "operator")),
                    str(correction.get("actor_role", "SRE_ONCALL")),
                ),
            )
            conn.commit()

    def list_learning_feedback(self) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT feedback_id, incident_id, service_id, signal_signature,
                       attribution_correct, correct_abstention, evidence_path_valid,
                       correction_id, feedback_json, created_at
                FROM learning_feedback
                ORDER BY created_at ASC
                """
            )
            rows = cur.fetchall()
        return [
            {
                **(row["feedback_json"] or {}),
                "feedback_id": row["feedback_id"],
                "incident_id": row["incident_id"],
                "service_id": row["service_id"],
                "signal_signature": row["signal_signature"],
                "attribution_correct": row["attribution_correct"],
                "correct_abstention": row["correct_abstention"],
                "evidence_path_valid": row["evidence_path_valid"],
                "correction_id": row["correction_id"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]

    def add_learning_feedback(self, feedback: dict[str, Any]) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO learning_feedback (
                    feedback_id, incident_id, service_id, signal_signature,
                    attribution_correct, correct_abstention, evidence_path_valid,
                    correction_id, feedback_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (feedback_id) DO NOTHING
                """,
                (
                    feedback["feedback_id"],
                    feedback["incident_id"],
                    feedback["service_id"],
                    feedback["signal_signature"],
                    feedback.get("attribution_correct"),
                    feedback.get("correct_abstention"),
                    feedback.get("evidence_path_valid"),
                    feedback.get("correction_id"),
                    json.dumps(feedback, default=str),
                ),
            )
            conn.commit()

    def save_incident(self, incident: dict[str, Any]) -> None:
        origin = str(incident.get("origin", "fixture"))
        if origin not in ("measured", "simulated", "fixture"):
            origin = "fixture"
        with self._connect() as conn, conn.cursor() as cur:
            self._ensure_dataset_row(cur, incident)
            cur.execute(
                """
                INSERT INTO incidents (
                    id, dataset_id, service_id, telemetry_origin, summary, status, processing_state,
                    decision_state, severity, severity_reason, autonomy_level, sli_result_json,
                    attributed_cause_json, ruled_out_json, evidence_links_json, evidence_gaps_json,
                    blast_radius_json, cause_removed, symptom_resolved, error_budget_consumed,
                    error_budget_remaining, reopened_count
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb,
                    %s, %s, %s, %s, %s
                )
                ON CONFLICT (id) DO UPDATE SET
                    status = EXCLUDED.status,
                    processing_state = EXCLUDED.processing_state,
                    decision_state = EXCLUDED.decision_state,
                    severity = EXCLUDED.severity,
                    severity_reason = EXCLUDED.severity_reason,
                    autonomy_level = EXCLUDED.autonomy_level,
                    sli_result_json = EXCLUDED.sli_result_json,
                    attributed_cause_json = EXCLUDED.attributed_cause_json,
                    ruled_out_json = EXCLUDED.ruled_out_json,
                    blast_radius_json = EXCLUDED.blast_radius_json,
                    cause_removed = EXCLUDED.cause_removed,
                    symptom_resolved = EXCLUDED.symptom_resolved,
                    error_budget_consumed = EXCLUDED.error_budget_consumed,
                    error_budget_remaining = EXCLUDED.error_budget_remaining,
                    reopened_count = EXCLUDED.reopened_count,
                    updated_at = NOW()
                """,
                (
                    incident["id"],
                    incident["dataset_id"],
                    incident["service_id"],
                    origin,
                    str(incident.get("severity_reason", ""))[:200],
                    incident["status"],
                    incident["processing_state"],
                    incident["decision_state"],
                    incident["severity"],
                    incident["severity_reason"],
                    incident["autonomy_level"],
                    json.dumps(incident, default=str),
                    json.dumps(incident.get("attributed_cause"), default=str) if incident.get("attributed_cause") else None,
                    json.dumps(incident.get("ruled_out", []), default=str),
                    json.dumps(incident.get("correlation", {}), default=str),
                    json.dumps(incident.get("missing_evidence", []), default=str),
                    json.dumps(incident.get("blast_radius", {}), default=str),
                    bool(incident.get("cause_removed", False)),
                    bool(incident.get("symptom_resolved", False)),
                    float(incident.get("error_budget_consumed", 0.0)),
                    float(incident.get("error_budget_remaining", 1.0)),
                    int(incident.get("reopened_count", 0)),
                ),
            )
            conn.commit()

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT sli_result_json FROM incidents WHERE id = %s", (incident_id,))
            row = cur.fetchone()
        return dict(row["sli_result_json"]) if row and row["sli_result_json"] else None

    def list_incidents(self) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT sli_result_json FROM incidents ORDER BY created_at ASC")
            rows = cur.fetchall()
        return [dict(r["sli_result_json"]) for r in rows if r["sli_result_json"]]

    def save_plan(self, plan: dict[str, Any]) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO remediation_plans (
                    id, incident_id, ladder_level, actions_json, idempotency_class, reversibility,
                    blast_radius_json, safety_chain_json, impact_sim_json, requires_approval,
                    approval_state, approved_by, approval_rationale, saga_state_json
                )
                VALUES (
                    %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb,
                    %s, %s, %s, %s, %s::jsonb
                )
                ON CONFLICT (id) DO UPDATE SET
                    actions_json = EXCLUDED.actions_json,
                    approval_state = EXCLUDED.approval_state,
                    approved_by = EXCLUDED.approved_by,
                    approval_rationale = EXCLUDED.approval_rationale,
                    saga_state_json = EXCLUDED.saga_state_json,
                    updated_at = NOW()
                """,
                (
                    plan["id"],
                    plan["incident_id"],
                    plan["ladder_level"],
                    json.dumps(plan.get("actions", []), default=str),
                    plan.get("idempotency_class", "idempotent"),
                    plan.get("reversibility", "reversible"),
                    json.dumps(plan.get("blast_radius", {}), default=str),
                    json.dumps(plan.get("safety_chain", []), default=str),
                    json.dumps(plan.get("impact_estimate", {}), default=str),
                    bool(plan.get("requires_approval", True)),
                    plan.get("approval_state", "PENDING"),
                    plan.get("approved_by"),
                    plan.get("approval_rationale"),
                    json.dumps(plan, default=str),
                ),
            )
            conn.commit()

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT saga_state_json FROM remediation_plans WHERE id = %s", (plan_id,))
            row = cur.fetchone()
        return dict(row["saga_state_json"]) if row and row["saga_state_json"] else None

    def list_plans_for_incident(self, incident_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT saga_state_json FROM remediation_plans WHERE incident_id = %s ORDER BY created_at ASC", (incident_id,))
            return [dict(r["saga_state_json"]) for r in cur.fetchall() if r["saga_state_json"]]

    def get_runtime_controls(self) -> dict[str, Any] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT kill_switch, default_autonomy, active_adapters FROM runtime_controls WHERE id = 1")
            row = cur.fetchone()
        if not row:
            return None
        return {
            "kill_switch": bool(row["kill_switch"]),
            "default_autonomy": str(row["default_autonomy"]),
            "active_adapters": dict(row["active_adapters"] or {}),
        }

    def save_runtime_controls(
        self,
        kill_switch: bool,
        default_autonomy: str,
        active_adapters: dict[str, str],
        updated_by: str = "system",
    ) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO runtime_controls (id, kill_switch, default_autonomy, per_action_json, active_adapters, updated_by)
                VALUES (1, %s, %s, '{}'::jsonb, %s::jsonb, %s)
                ON CONFLICT (id) DO UPDATE SET
                    kill_switch = EXCLUDED.kill_switch,
                    default_autonomy = EXCLUDED.default_autonomy,
                    active_adapters = EXCLUDED.active_adapters,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """,
                (bool(kill_switch), str(default_autonomy), json.dumps(active_adapters), updated_by),
            )
            conn.commit()

    def enqueue_outbox(self, aggregate_id: str, topic: str, payload: dict[str, Any]) -> dict[str, Any]:
        msg_id = f"OUT-{uuid.uuid4().hex[:12]}"
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO outbox_messages (message_id, aggregate_id, topic, payload_json)
                VALUES (%s, %s, %s, %s::jsonb)
                RETURNING id, message_id, aggregate_id, topic, payload_json, status, attempts, created_at
                """,
                (msg_id, aggregate_id, topic, json.dumps(payload, default=str)),
            )
            row = dict(cur.fetchone() or {})
            conn.commit()
        return row

    def claim_outbox_batch(self, worker_id: str, limit: int = 5) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH picked AS (
                    SELECT id FROM outbox_messages
                    WHERE status = 'PENDING' OR (status = 'IN_FLIGHT' AND locked_until < NOW())
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT %s
                )
                UPDATE outbox_messages o
                SET status = 'IN_FLIGHT',
                    locked_by = %s,
                    locked_until = NOW() + INTERVAL '30 seconds',
                    attempts = o.attempts + 1
                FROM picked
                WHERE o.id = picked.id
                RETURNING o.id, o.message_id, o.aggregate_id, o.topic, o.payload_json, o.status, o.attempts
                """,
                (limit, worker_id),
            )
            rows = [dict(r) for r in cur.fetchall()]
            conn.commit()
        return rows

    def complete_outbox_message(self, message_id: str) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE outbox_messages SET status = 'DONE', completed_at = NOW() WHERE message_id = %s",
                (message_id,),
            )
            conn.commit()

    def fail_outbox_message(self, message_id: str, error: str) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE outbox_messages
                SET last_error = %s,
                    status = CASE WHEN attempts >= max_attempts THEN 'DEAD_LETTER' ELSE 'PENDING' END,
                    locked_by = NULL,
                    locked_until = NULL
                WHERE message_id = %s
                """,
                (error, message_id),
            )
            conn.commit()

    def record_worker_heartbeat(self, worker_id: str, status: str = "healthy") -> dict[str, Any]:
        stats = self.queue_stats()
        now = datetime.now(UTC)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO worker_heartbeats (worker_id, last_beat_at, queue_depth, oldest_age_sec, status)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (worker_id) DO UPDATE SET
                    last_beat_at = EXCLUDED.last_beat_at,
                    queue_depth = EXCLUDED.queue_depth,
                    oldest_age_sec = EXCLUDED.oldest_age_sec,
                    status = EXCLUDED.status
                """,
                (worker_id, now, stats["pending_count"], stats["oldest_age_sec"], status),
            )
            conn.commit()
        return {
            "worker_id": worker_id,
            "last_beat_at": now.isoformat(),
            "queue_depth": stats["pending_count"],
            "oldest_age_sec": stats["oldest_age_sec"],
            "status": status,
        }

    def list_worker_heartbeats(self) -> list[dict[str, Any]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT worker_id, last_beat_at, queue_depth, oldest_age_sec, status FROM worker_heartbeats")
            rows = cur.fetchall()
        return [
            {
                "worker_id": r["worker_id"],
                "last_beat_at": r["last_beat_at"].isoformat(),
                "queue_depth": r["queue_depth"],
                "oldest_age_sec": r["oldest_age_sec"],
                "status": r["status"],
            }
            for r in rows
        ]

    def queue_stats(self) -> dict[str, Any]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status IN ('PENDING', 'IN_FLIGHT')) AS pending_count,
                    COUNT(*) FILTER (WHERE status = 'DONE') AS done_count,
                    COUNT(*) FILTER (WHERE status = 'DEAD_LETTER') AS dead_letter_count,
                    COALESCE(EXTRACT(EPOCH FROM (NOW() - MIN(created_at) FILTER (WHERE status IN ('PENDING', 'IN_FLIGHT')))), 0.0) AS oldest_age_sec
                FROM outbox_messages
                """
            )
            row = dict(cur.fetchone() or {})
        return {
            "pending_count": int(row.get("pending_count", 0)),
            "done_count": int(row.get("done_count", 0)),
            "dead_letter_count": int(row.get("dead_letter_count", 0)),
            "oldest_age_sec": float(row.get("oldest_age_sec", 0.0)),
        }

    def __getattr__(self, name: str) -> Any:
        if name == "events":
            return self.list_events()
        if name == "corrections":
            return self.list_all_corrections()
        if name == "trajectories":
            return {}
        raise AttributeError(name)


def create_audit_store(database_url: str | None = None, root_dir: Path | None = None) -> Any:
    """Factory choosing PostgresAuditStore when DATABASE_URL is configured, else InMemoryAuditStore."""
    from adapters.persistence.in_memory_store import InMemoryAuditStore

    if database_url and database_url.startswith("postgres"):
        return PostgresAuditStore(database_url, root_dir=root_dir)
    return InMemoryAuditStore()
