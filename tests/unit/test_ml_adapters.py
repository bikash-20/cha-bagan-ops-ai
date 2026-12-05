from __future__ import annotations

import time
from pathlib import Path
from typing import Any, cast

from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from adapters.ml.cache import RedisPredictionCache, prediction_cache_key
from adapters.ml.service import MLModelService
from adapters.ml.training import generate_root_cause_rows


class _MemoryRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.expirations: dict[str, float] = {}
        self.get_count = 0
        self.set_count = 0

    def get(self, key: str) -> str | None:
        self.get_count += 1
        if time.monotonic() >= self.expirations.get(key, float("inf")):
            self.values.pop(key, None)
        return self.values.get(key)

    def setex(self, key: str, ttl_seconds: int, value: str) -> None:
        self.set_count += 1
        self.values[key] = value
        self.ttls[key] = ttl_seconds
        self.expirations[key] = time.monotonic() + ttl_seconds


class _UnavailableRedis:
    def get(self, key: str) -> None:
        raise RedisConnectionError("offline")

    def setex(self, key: str, ttl_seconds: int, value: str) -> None:
        raise RedisConnectionError("offline")


def _service(cache: Any | None = None) -> MLModelService:
    project_root = Path(__file__).resolve().parents[2]
    return MLModelService(project_root / "models", cache=cache)


def test_synthetic_root_cause_groups_have_one_label_and_are_reproducible() -> None:
    first = generate_root_cause_rows(incident_groups=20, seed=7)
    second = generate_root_cause_rows(incident_groups=20, seed=7)

    assert first == second
    assert len(first) == 100
    for group_index in range(20):
        group = [row for row in first if row["incident_group"] == f"SIM-INC-{group_index:05d}"]
        assert sum(int(row["label"]) for row in group) == 1
        assert {row["data_origin"] for row in group} == {"SIMULATED"}


def test_root_cause_advisory_only_reorders_supplied_evidence_candidates() -> None:
    service = _service()
    candidates = [
        {
            "change_id": "change-a",
            "source": "gitops",
            "object_label": "DestinationRule/ledger-service",
            "field_path": "connectionPool.maxConnections",
            "previous_value": "200",
            "current_value": "20",
            "score": 90,
            "supporting_signals": ["metric-1", "trace-1"],
            "contradicting_signals": [],
        },
        {
            "change_id": "change-b",
            "source": "git",
            "object_label": "VirtualService/ledger-service",
            "field_path": "retries.attempts",
            "previous_value": "1",
            "current_value": "3",
            "score": 35,
            "supporting_signals": ["log-1"],
            "contradicting_signals": ["trace-2"],
        },
    ]

    result = service.rank_root_causes(candidates, ["upstream_pool_or_queue_overflow"])

    assert result["status"] == "ranked"
    assert result["advisory_only"] is True
    assert result["training_data_origin"] == "SIMULATED"
    assert {candidate["candidate_id"] for candidate in result["ranked_candidates"]} == {
        "change-a",
        "change-b",
    }
    assert all(0 <= candidate["model_probability"] <= 1 for candidate in result["ranked_candidates"])
    assert service.rank_root_causes([], [])["status"] == "no_evidence_backed_candidates"


def test_failure_prediction_returns_bounded_advisory_and_uses_cache() -> None:
    redis_client = _MemoryRedis()
    cache = RedisPredictionCache("redis://unused", client=cast(Redis, redis_client))
    service = _service(cache=cache)
    observation = {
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

    first = service.predict_failure(observation)
    second = service.predict_failure(observation)

    assert first == second
    assert first["status"] == "predicted"
    assert first["advisory_only"] is True
    assert first["training_data_origin"] == "SIMULATED"
    assert first["horizon_minutes"] == 15
    assert 0 <= first["probability"] <= 1
    assert len(redis_client.values) == 1
    assert next(iter(redis_client.ttls.values())) == 60
    assert redis_client.get_count == 2
    assert redis_client.set_count == 1

    cache_key = next(iter(redis_client.values))
    redis_client.expirations[cache_key] = time.monotonic() - 1
    expired = service.predict_failure(observation)
    assert expired == first
    assert redis_client.get_count == 3
    assert redis_client.set_count == 2


def test_redis_failure_falls_back_to_uncached_inference() -> None:
    cache = RedisPredictionCache("redis://unused", client=cast(Redis, _UnavailableRedis()))
    service = _service(cache=cache)

    result = service.predict_failure(
        {
            "p99_latency_ms": 100,
            "p99_delta_5m": 0,
            "error_rate_pct": 0,
            "error_delta_5m": 0,
            "cpu_pct": 10,
            "cpu_delta_5m": 0,
            "memory_pct": 20,
            "memory_delta_5m": 0,
            "traffic_growth_pct": 0,
            "retry_rate_pct": 0,
        }
    )

    assert result["status"] == "predicted"
    assert cache.status()["errors"] == 2


def test_cache_key_is_stable_and_model_versioned() -> None:
    payload = {"cpu_pct": 54.0, "latency": 250}

    assert prediction_cache_key("failure", "v1", payload) == prediction_cache_key(
        "failure", "v1", {"latency": 250, "cpu_pct": 54.0}
    )
    assert prediction_cache_key("failure", "v1", payload) != prediction_cache_key(
        "failure", "v2", payload
    )
