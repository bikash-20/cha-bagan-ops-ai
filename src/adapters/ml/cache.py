from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from typing import Any, Protocol

from redis import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


class PredictionCache(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, value: Mapping[str, Any], ttl_seconds: int) -> None: ...

    def status(self) -> dict[str, Any]: ...


class DisabledPredictionCache:
    def get(self, key: str) -> dict[str, Any] | None:
        return None

    def put(self, key: str, value: Mapping[str, Any], ttl_seconds: int) -> None:
        return None

    def status(self) -> dict[str, Any]:
        return {"enabled": False, "backend": "disabled", "errors": 0}


class RedisPredictionCache:
    def __init__(self, url: str, client: Redis | None = None) -> None:
        self._client = client or Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=0.25,
            socket_timeout=0.25,
            health_check_interval=30,
        )
        self._errors = 0

    def get(self, key: str) -> dict[str, Any] | None:
        try:
            serialized = self._client.get(key)
        except RedisError as exc:
            self._record_error("read", exc)
            return None
        if serialized is None:
            return None
        try:
            value = json.loads(serialized)
        except (json.JSONDecodeError, TypeError) as exc:
            self._record_error("decode", exc)
            return None
        if not isinstance(value, dict):
            self._record_error("decode", ValueError("cached prediction must be a JSON object"))
            return None
        return value

    def put(self, key: str, value: Mapping[str, Any], ttl_seconds: int) -> None:
        try:
            self._client.setex(key, ttl_seconds, json.dumps(value, separators=(",", ":"), allow_nan=False))
        except (RedisError, TypeError, ValueError) as exc:
            self._record_error("write", exc)

    def status(self) -> dict[str, Any]:
        return {"enabled": True, "backend": "redis", "errors": self._errors}

    def _record_error(self, operation: str, error: Exception) -> None:
        self._errors += 1
        logger.warning(
            "Prediction cache %s failed; continuing without cached data: %s",
            operation,
            error,
        )


def create_prediction_cache(redis_url: str | None) -> PredictionCache:
    return RedisPredictionCache(redis_url) if redis_url else DisabledPredictionCache()


def prediction_cache_key(namespace: str, version: str, payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"cha-bagan:ml:{namespace}:{version}:{digest}"
