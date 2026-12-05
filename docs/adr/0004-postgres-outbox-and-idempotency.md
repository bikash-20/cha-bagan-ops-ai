# 0004 — PostgreSQL Transactional Outbox and Pre-State Idempotency for R17 HA

Status: accepted

Requirement R17 runs at least two independent FastAPI instances (`:8001`, `:8002`) behind an nginx load balancer (`:8080`) alongside a separate background worker container, and chaos testing kills an API instance or the worker mid-incident. While `.env.example` sketches SQLite, multi-process concurrent writes across three containers risk `SQLITE_BUSY` lock errors and lack row-level work leasing; we selected **PostgreSQL 16** with an ACID **Transactional Outbox** (`SELECT ... FOR UPDATE SKIP LOCKED`) and an `idempotency_records` check executed *before* Section 9 state preconditions (`§12`).

## Considered Options
- **SQLite with WAL mode across Docker volumes:** Rejected for the live HA stack due to cross-container file-locking risks during mid-incident worker/API kill tests. The current unit/API test adapter is in-memory, not SQLite.
- **Redis/Celery separate message broker:** Rejected because non-transactional dual-writes between DB state and broker queue can lose or duplicate actions if a crash occurs between commits. Redis is now used only as an optional prediction cache; see [ADR 0006](0006-experimental-ml-and-shared-prediction-cache.md).

## Consequences
- Every incident transition, `incident_events` append, `idempotency_records` write, and `outbox_messages` enqueue happens atomically in one PostgreSQL transaction.
- Replaying an `idempotency_key` after the incident has already progressed to `VERIFYING` or `RESOLVED` returns the cached `200` outcome with `action_replayed` logged rather than falsely failing with a `409` transition error.
