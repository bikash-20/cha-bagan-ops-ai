"""API tests for Vertical Slice 1: Observe + Correlate + Fault Simulation + Live SLO Recompute."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.container import PlatformContainer
from api.main import create_app


def _client() -> TestClient:
    root = Path(__file__).resolve().parent.parent.parent
    container = PlatformContainer.from_root(root)
    return TestClient(create_app(container))


def test_observe_correlate_end_to_end_and_live_slo_recompute() -> None:
    client = _client()

    # 1. Services directory
    svcs = client.get("/api/v1/services")
    assert svcs.status_code == 200
    assert len(svcs.json()["services"]) == 8

    # 2. Load Scenario A (corrected)
    loaded = client.post("/api/v1/datasets/load", json={"scenario": "A", "reading_mode": "corrected"})
    assert loaded.status_code == 200
    ds = loaded.json()
    assert ds["origin_badge"] == "SIMULATED"
    ds_id = ds["dataset_id"]

    # 3. Evaluate Observe + Correlate -> creates evidence-backed incident
    ev = client.post("/api/v1/incidents/evaluate", json={"dataset_id": ds_id, "service_id": "payments-api"})
    assert ev.status_code == 200
    body = ev.json()
    assert body["origin_badge"] == "SIMULATED"
    assert body["incident"]["severity"] == "SEV-1"
    assert "upstream_pool_or_queue_overflow" in body["correlation"]["detected_failure_modes"]
    assert len(body["correlation"]["evidence_items"]) >= 3
    inc_id = body["incident"]["id"]

    # 4. Retrieve incident & observations
    got_inc = client.get(f"/api/v1/incidents/{inc_id}")
    assert got_inc.status_code == 200
    assert got_inc.json()["id"] == inc_id

    obs = client.get(f"/api/v1/observations?dataset_id={ds_id}&limit=10")
    assert obs.status_code == 200
    assert len(obs.json()["requests"]) == 10
    assert obs.json()["queries_executed"]["promql_errors"]

    # 5. Unknown incident returns 404 RECORD_NOT_FOUND without coercion
    missing = client.get("/api/v1/incidents/INC-UNKNOWN-999")
    assert missing.status_code == 404
    assert missing.json()["error"] == "RECORD_NOT_FOUND"

    # 6. Live SLO objective recompute (99.9% -> 99%) updates burn rate without re-ingest
    slo_before = client.get(f"/api/v1/slo?dataset_id={ds_id}").json()["services"]["payments-api"]
    assert round(slo_before["sli_requests"]["burn_rate_5m_single"], 1) == 142.0

    patched = client.patch("/api/v1/slo/payments-api", json={"objective": 0.99, "lookback_mode": "steady_state_projection"})
    assert patched.status_code == 200

    slo_after = client.get(f"/api/v1/slo?dataset_id={ds_id}").json()["services"]["payments-api"]
    assert round(slo_after["sli_requests"]["burn_rate_5m_single"], 1) == 14.2
    assert slo_after["sli_requests"]["tier_evaluations"][0]["triggered"] is False
    assert slo_after["sli_requests"]["active_tier"] == 2

    # 7. OpenSLO & Prometheus export
    exp = client.get("/api/v1/slo/payments-api/export?format=openslo")
    assert exp.status_code == 200
    assert "apiVersion: openslo/v1" in exp.text


def test_fault_injection_endpoint_tags_simulated_and_tracks_transactions() -> None:
    client = _client()
    sim = client.post(
        "/api/v1/simulate/fault",
        json={
            "service_id": "payments-api",
            "fault_type": "tx_failure",
            "merchant_id": "M-1007",
            "duration_minutes": 1,
            "rps": 10,
        },
    )
    assert sim.status_code == 200
    data = sim.json()
    assert data["dataset"]["origin"] == "simulated"
    assert data["dataset"]["origin_badge"] == "SIMULATED"
    assert data["dataset"]["transactions"]["failed"] > 0
    assert data["evaluation"]["incident"]["origin_badge"] == "SIMULATED"
    assert data["evaluation"]["incident"]["severity"] == "SEV-1"
