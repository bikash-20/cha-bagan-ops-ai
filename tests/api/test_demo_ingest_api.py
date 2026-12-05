from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.container import PlatformContainer
from api.main import create_app


def _client(tmp_path: Path) -> TestClient:
    root = Path(__file__).resolve().parent.parent.parent
    container = PlatformContainer.from_root(root, git_repo_dir=tmp_path / "gitops-repo")
    return TestClient(create_app(container))


def _token(client: TestClient, persona_id: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/demo-switch", json={"persona_id": persona_id})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _payload(**overrides: object) -> dict[str, object]:
    return {
        "service_id": "payments-api",
        "window_minutes": 5,
        "request_count": 100,
        "error_count": 8,
        "p99_latency_ms": 850,
        "response_flag": "UO",
        "error_message": "upstream connection pool overflow",
        "trace_id": "0123456789abcdef0123456789abcdef",
        "change_event": {
            "source": "git",
            "object_kind": "DestinationRule",
            "object_name": "ledger-service",
            "field_path": "trafficPolicy.connectionPool.tcp.maxConnections",
            "previous_value": "200",
            "current_value": "20",
        },
        **overrides,
    }


def test_demo_ingest_is_operator_only_and_rejects_client_severity(tmp_path: Path) -> None:
    client = _client(tmp_path)
    operator = _token(client, "sre-oncall")
    observer = _token(client, "eng-manager")

    assert client.post("/api/v1/demo/ingest", json=_payload()).status_code == 401
    assert client.post("/api/v1/demo/ingest", headers=observer, json=_payload()).status_code == 403
    assert (
        client.post(
            "/api/v1/demo/ingest",
            headers=operator,
            json=_payload(severity="SEV-1"),
        ).status_code
        == 422
    )
    assert client.get("/api/v1/demo/runs", headers=observer).json()["runs"] == []


def test_demo_ingest_computes_severity_and_links_request_id_to_audit_history(tmp_path: Path) -> None:
    client = _client(tmp_path)
    operator = _token(client, "sre-oncall")
    observer = _token(client, "eng-manager")
    request_id = "11111111-2222-4333-8444-555555555555"

    response = client.post(
        "/api/v1/demo/ingest",
        headers={**operator, "X-Request-ID": request_id},
        json=_payload(),
    )
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == request_id
    submitted = response.json()
    assert submitted["request_id"] == request_id
    assert submitted["incident"]["origin_badge"] == "SIMULATED"
    assert submitted["incident"]["severity"] == "SEV-1"
    assert submitted["incident"]["incident_recommended"] is True
    ml_advisory = submitted["incident"]["root_cause_ml_advisory"]
    assert ml_advisory["status"] == "ranked"
    assert ml_advisory["advisory_only"] is True
    assert ml_advisory["training_data_origin"] == "SIMULATED"
    assert submitted["sli_requests"]["raw_total"] == 100
    assert submitted["sli_requests"]["raw_errors"] == 8

    history = client.get("/api/v1/demo/runs", headers=operator)
    assert history.status_code == 200
    run = history.json()["runs"][0]
    assert run["request_id"] == request_id
    assert run["incident"]["id"] == submitted["incident"]["id"]
    event_types = {event["event_type"] for event in run["events"]}
    assert {"incident_detected", "cause_attributed", "demo_run_completed"} <= event_types
    observer_run = client.get("/api/v1/demo/runs", headers=observer).json()["runs"][0]
    assert observer_run["request_id"] == request_id


def test_demo_severity_changes_with_observed_inputs(tmp_path: Path) -> None:
    client = _client(tmp_path)
    operator = _token(client, "sre-oncall")

    healthy = client.post(
        "/api/v1/demo/ingest",
        headers=operator,
        json=_payload(
            error_count=0,
            p99_latency_ms=100,
            response_flag=None,
            error_message=None,
            change_event=None,
            trace_id=None,
        ),
    )
    latency = client.post(
        "/api/v1/demo/ingest",
        headers=operator,
        json=_payload(
            error_count=0,
            p99_latency_ms=900,
            response_flag=None,
            error_message=None,
            change_event=None,
            trace_id=None,
        ),
    )
    errors = client.post(
        "/api/v1/demo/ingest",
        headers=operator,
        json=_payload(
            error_count=12,
            p99_latency_ms=100,
            response_flag=None,
            error_message=None,
            change_event=None,
            trace_id=None,
        ),
    )

    assert healthy.status_code == latency.status_code == errors.status_code == 200
    assert healthy.json()["incident"]["severity"] == "SEV-3"
    assert healthy.json()["incident"]["incident_recommended"] is False
    assert latency.json()["incident"]["severity"] == "SEV-2"
    assert latency.json()["incident"]["incident_recommended"] is True
    assert errors.json()["incident"]["severity"] == "SEV-1"
    assert errors.json()["incident"]["incident_recommended"] is True


def test_demo_input_bounds_and_unknown_service_are_reported(tmp_path: Path) -> None:
    client = _client(tmp_path)
    operator = _token(client, "sre-oncall")

    invalid_counts = client.post(
        "/api/v1/demo/ingest",
        headers=operator,
        json=_payload(request_count=3, error_count=4),
    )
    unknown_service = client.post(
        "/api/v1/demo/ingest",
        headers=operator,
        json=_payload(service_id="unknown-service"),
    )

    assert invalid_counts.status_code == 422
    assert unknown_service.status_code == 404
    assert unknown_service.json()["error"] == "RECORD_NOT_FOUND"


def test_response_flag_without_log_text_is_still_available_to_correlation(tmp_path: Path) -> None:
    client = _client(tmp_path)
    operator = _token(client, "sre-oncall")

    response = client.post(
        "/api/v1/demo/ingest",
        headers=operator,
        json=_payload(
            error_count=0,
            p99_latency_ms=100,
            response_flag="UO",
            error_message=None,
            change_event=None,
            trace_id=None,
        ),
    )

    assert response.status_code == 200
    assert response.json()["correlation"]["response_flag_counts"] == {"UO": 1}
