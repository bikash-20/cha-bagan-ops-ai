# API Contract

This is a route-level guide to the current FastAPI implementation. The running
`/openapi.json` is authoritative for exact request and response schemas.

## Base URLs and trust notes

| Runtime | API base URL |
|---|---|
| Native API | `http://localhost:8001/api/v1` |
| Docker load balancer | `http://localhost:8080/api/v1` |
| Web console | The Next.js app rewrites `/api/v1/*` to the configured backend |

This is a local demonstration application, not a production authentication boundary.
Several read, fixture-load, and evaluation routes are intentionally public. Only
routes listed with a role requirement enforce that role at the API boundary. Do not
expose the demo deployment to an untrusted network.

Demo JWTs are signed bearer tokens. Obtain one from
`POST /api/v1/auth/demo-switch`; the seeded personas demonstrate role behavior and
are not a production identity provider. Timestamps are represented in UTC; the UI
displays them in `Asia/Dhaka` (UTC+6).

## Runtime and identity

| Method | Path | Access | Behavior |
|---|---|---|---|
| `GET` | `/health` | Public | API process liveness and instance ID. |
| `GET` | `/ready` | Public | Reports active adapters and configured telemetry probes; it does not probe PostgreSQL, the worker, or LLM reachability. |
| `GET` | `/metrics` | Public | Prometheus exposition for platform request telemetry. |
| `GET` | `/api/v1/auth/personas` | Public | Lists quick-toggle and seeded demo personas. |
| `POST` | `/api/v1/auth/demo-switch` | Public | Issues a short-lived JWT for a seeded `persona_id`. |
| `POST` | `/api/v1/auth/login` | Public | Demo email/password login. |
| `GET` | `/api/v1/auth/me` | JWT | Returns the principal represented by the bearer token. |

nginx exposes `/healthz` for its own liveness. Use `/ready` to inspect the API's
telemetry probe results.

## Data, telemetry, and evaluation

| Method | Path | Access | Behavior |
|---|---|---|---|
| `GET` | `/api/v1/services` | Public | Lists the challenge services and their ownership/dependency metadata. |
| `GET` | `/api/v1/datasets` | Public | Lists fixture and simulated datasets known to the current process. |
| `POST` | `/api/v1/datasets/load` | Public | Loads a fixture using `scenario`, `reading_mode`, optional `variant`, and optional `dataset_id`. |
| `POST` | `/api/v1/simulate/fault` | Public | Generates simulated telemetry for a supported service and evaluates it. |
| `POST` | `/api/v1/incidents/evaluate` | Public | Evaluates `dataset_id` and `service_id`, with optional `source`; returns the incident, evidence/correlation results, structured trace, and a separate root-cause ML advisory when available. |
| `GET` | `/api/v1/slo` | Public | Returns configured SLOs and budgets; with `dataset_id`, computes the selected dataset's SLI. `source=live` selects live telemetry adapters. |
| `PATCH` | `/api/v1/slo/{service_id}` | Public in demo | Updates supported SLO configuration fields and recomputes from stored telemetry on subsequent reads. |
| `GET` | `/api/v1/slo/{service_id}/export` | Public | Returns OpenSLO YAML by default or Prometheus rule YAML with `format=prometheus`. |
| `GET` | `/api/v1/observations` | Public | Requires `dataset_id`; supports `service_id`, `source`, `limit`, and `offset`. Returns request/metric/log/span data and query strings. |
| `GET` | `/api/v1/revisions` | Public | Requires `dataset_id`; optional `source` filters the available change records. |
| `GET` | `/api/v1/history/{entity_id}` | Public | Returns stored audit events associated with an incident, plan, or action. |

Fixture load and incident evaluation are unauthenticated in this demo deployment.
They do not require a bearer token. Dataset provenance is returned so fixture,
simulated, and measured sources can be distinguished.

## Operator / Observer demo

| Method | Path | Access | Behavior |
|---|---|---|---|
| `POST` | `/api/v1/demo/ingest` | `SRE_ONCALL` | Accepts bounded synthetic telemetry and an optional change event, creates a simulated dataset, evaluates it, and returns request/dataset IDs plus the result. Severity is derived by the backend; the request schema has no severity field. |
| `GET` | `/api/v1/demo/runs` | `SRE_ONCALL`, `ENGINEERING_MANAGER` | Lists completed demo runs. The manager persona is read-only. |

The request validates `error_count <= request_count`, bounded count/window/latency
values, supported response flags, and a 32-character hexadecimal trace ID if
provided. The UI flow is documented in [`USER_GUIDE.md`](../USER_GUIDE.md).

## Incident lifecycle

| Method | Path | Access | Behavior |
|---|---|---|---|
| `GET` | `/api/v1/incidents` | Public | Lists stored incidents. |
| `GET` | `/api/v1/incidents/{incident_id}` | Public | Returns a stored incident projection. |
| `POST` | `/api/v1/incidents/{incident_id}/analyze` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Runs bounded analysis; optional body fields select a supported mode/fault ID. |
| `POST` | `/api/v1/incidents/{incident_id}/attribution` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `SERVICE_OWNER`, `PLATFORM_ADMIN` | Confirms, declines, or corrects attribution. The application records eligible operator feedback/corrections. |
| `PATCH` | `/api/v1/incidents/{incident_id}` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Applies supported incident state/severity changes. |
| `GET` | `/api/v1/incidents/{incident_id}/plans` | Public | Lists plans associated with the incident. |
| `POST` | `/api/v1/incidents/{incident_id}/plans` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Creates a plan using the requested execution mode and safety rules. |
| `POST` | `/api/v1/incidents/{incident_id}/approvals` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Approves, edits-and-approves, rejects, or escalates a plan. |
| `POST` | `/api/v1/incidents/{incident_id}/actions` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Performs action validation, safety checks, idempotency, and selected-adapter execution. |
| `POST` | `/api/v1/incidents/{incident_id}/verification` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Records whether the cause was removed and whether symptoms recovered. |
| `POST` | `/api/v1/incidents/{incident_id}/closure` | `SRE_ONCALL`, `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Closes an incident only when lifecycle verification allows closure. |
| `GET` | `/api/v1/incidents/{incident_id}/timeline-series` | Public | Returns timeline series for the incident. |
| `GET` | `/api/v1/incidents/{incident_id}/pir` | Public | Returns a JSON PIR by default or Markdown with `format=markdown`. |

The default remediation adapter is `simulated`. The `git_pr` adapter can create or
modify a local Git repository; do not select it unless those side effects are
intended. A proposed repair is not an executed repair, and closure requires both
cause removal and symptom recovery.

## Admin, learning, ML, and controls

| Method | Path | Access | Behavior |
|---|---|---|---|
| `GET` | `/api/v1/admin/telemetry` | Public in demo | Returns platform telemetry, alert, worker/outbox, and security-feed information. |
| `GET` | `/api/v1/calibration` | Public in demo | Returns R14 calibration summaries, feedback, corrections, and PIR information. |
| `GET` | `/api/v1/ml/status` | Public in demo | Returns model provenance, synthetic evaluation metadata, limitations, and cache status. |
| `POST` | `/api/v1/ml/failure-prediction` | Public in demo | Scores bounded operator-supplied metrics for an experimental 15-minute advisory. |
| `POST` | `/api/v1/controls/kill-switch` | `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Enables or disables the global kill switch. |
| `GET` | `/api/v1/controls/reasoning-status` | Public | Reports configured reasoning-provider status. |
| `PATCH` | `/api/v1/controls/adapters` | `PLATFORM_ENGINEER`, `PLATFORM_ADMIN` | Selects supported telemetry, reasoning, and remediation adapters. |
| `GET` | `/api/v1/events/stream` | Public | Server-Sent Events stream; `once=true` returns a finite response for API exploration. |

Root-cause ML is returned as `root_cause_ml_advisory` alongside deterministic
incident analysis. It only reorders candidates already supported by evidence; it
does not add evidence, change authoritative attribution/abstention, or bypass a
safety gate. Failure prediction uses operator-entered metrics, not automatic live
Prometheus collection, and does not trigger remediation. See
[`ml-experiments.md`](ml-experiments.md).

## Action validation and error behavior

The action route applies this order:

1. Validate the request body (FastAPI/Pydantic errors are generally HTTP `422`).
2. Resolve the incident and plan IDs.
3. Check the idempotency key. A repeat for the same incident returns the stored
   outcome with `replayed: true`; reusing the key for another incident is a
   conflict.
4. For a new action, verify the bearer token and required role.
5. Apply lifecycle and safety checks, then execute through the selected adapter.

This exact sequence applies to the action endpoint, not to every mutating route.
Application `DomainError` responses use an `{error, message, detail}` body. FastAPI
request-validation errors use FastAPI's standard validation response.

For detailed workflows and expected UI behavior, see [`TEST.md`](../TEST.md),
[`USER_GUIDE.md`](../USER_GUIDE.md), and the
[Frontend Study Guide](frontend-user-guide.pdf).
