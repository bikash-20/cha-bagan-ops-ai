from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.container import PlatformContainer
from api.main import create_app


def test_ml_status_and_failure_prediction_api(tmp_path: Path) -> None:
    project_root = Path(__file__).resolve().parents[2]
    container = PlatformContainer.from_root(project_root, git_repo_dir=tmp_path / "gitops-repo")
    client = TestClient(create_app(container))

    status = client.get("/api/v1/ml/status")
    assert status.status_code == 200
    assert status.json()["training_data_origin"] == "SIMULATED"
    assert status.json()["production_validated"] is False
    assert status.json()["root_cause"]["candidate_rows"] == 4000
    assert status.json()["failure_prediction"]["window_rows"] == 10560

    valid_inputs = {
        "p99_latency_ms": 850,
        "p99_delta_5m": 120,
        "error_rate_pct": 1.2,
        "error_delta_5m": 0.3,
        "cpu_pct": 74,
        "cpu_delta_5m": 8,
        "memory_pct": 72,
        "memory_delta_5m": 2.2,
        "traffic_growth_pct": 18,
        "retry_rate_pct": 2.5,
    }
    prediction = client.post("/api/v1/ml/failure-prediction", json=valid_inputs)
    assert prediction.status_code == 200
    assert prediction.json()["status"] == "predicted"
    assert prediction.json()["advisory_only"] is True
    assert 0 <= prediction.json()["probability"] <= 1

    invalid = client.post(
        "/api/v1/ml/failure-prediction",
        json={**valid_inputs, "cpu_pct": 101},
    )
    assert invalid.status_code == 422
