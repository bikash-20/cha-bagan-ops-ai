"""Live OTel / Prometheus / Loki / Tempo adapters with CircuitBreaker, bounded query budget, and [MEASURED] tagging."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from adapters.resilience import CircuitBreaker, QueryBudgetTracker
from adapters.telemetry.acl import (
    parse_loki_streams,
    parse_otlp_payload,
    parse_prometheus_matrix,
)
from domain_core.models import LogLine, MetricSeries, RequestObservation, TraceSpan


class PrometheusMetricsAdapter:
    """Live MetricsQuery adapter over Prometheus HTTP API (/api/v1/query_range)."""

    def __init__(
        self,
        base_url: str,
        client: httpx.Client | None = None,
        breaker: CircuitBreaker | None = None,
        budget: QueryBudgetTracker | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=5.0)
        self.breaker = breaker or CircuitBreaker("prometheus")
        self.budget = budget or QueryBudgetTracker()
        self.degraded_reason: str | None = None

    def list_requests(self, dataset_id: str, service_id: str) -> list[RequestObservation]:
        return []

    def list_metrics(self, dataset_id: str, service_id: str | None = None) -> list[MetricSeries]:
        if self.breaker.is_open:
            self.degraded_reason = f"Prometheus breaker open: {self.breaker.last_error}"
            return []
        if not self.budget.try_consume(1):
            self.degraded_reason = "Prometheus query budget exhausted"
            return []

        end = datetime.now(UTC)
        start = end - timedelta(hours=1)
        expr = '{__name__=~"istio_requests_total|envoy_cluster_.*|payments_requests_total"}'
        try:
            resp = self._client.get(
                f"{self._base}/api/v1/query_range",
                params={
                    "query": expr,
                    "start": str(int(start.timestamp())),
                    "end": str(int(end.timestamp())),
                    "step": "60s",
                },
            )
            resp.raise_for_status()
            self.breaker.record_success()
            self.degraded_reason = None
            return parse_prometheus_matrix(resp.json(), start, end)
        except Exception as exc:  # noqa: BLE001
            self.breaker.record_failure(str(exc))
            self.degraded_reason = f"Prometheus unavailable: {exc}"
            return []


class LokiLogAdapter:
    """Live LogQuery adapter over Loki HTTP API (/loki/api/v1/query_range)."""

    def __init__(
        self,
        base_url: str,
        client: httpx.Client | None = None,
        breaker: CircuitBreaker | None = None,
        budget: QueryBudgetTracker | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=5.0)
        self.breaker = breaker or CircuitBreaker("loki")
        self.budget = budget or QueryBudgetTracker()
        self.degraded_reason: str | None = None

    def list_logs(
        self, dataset_id: str, service_id: str | None = None, trace_id: str | None = None
    ) -> list[LogLine]:
        if self.breaker.is_open or not self.budget.try_consume(1):
            self.degraded_reason = "Loki breaker open or budget exhausted"
            return []

        end = datetime.now(UTC)
        start = end - timedelta(hours=1)
        logql = f'{{service_name="{service_id}"}}' if service_id else '{service_name=~".+"}'
        if trace_id:
            logql = f'{logql} |= `{trace_id}`'
        try:
            resp = self._client.get(
                f"{self._base}/loki/api/v1/query_range",
                params={
                    "query": logql,
                    "start": str(int(start.timestamp() * 1e9)),
                    "end": str(int(end.timestamp() * 1e9)),
                    "limit": "200",
                },
            )
            resp.raise_for_status()
            self.breaker.record_success()
            self.degraded_reason = None
            return parse_loki_streams(resp.json())
        except Exception as exc:  # noqa: BLE001
            self.breaker.record_failure(str(exc))
            self.degraded_reason = f"Loki unavailable: {exc}"
            return []


class TempoTraceAdapter:
    """Live TraceQuery adapter over Tempo HTTP API (/api/search, /api/traces/{id})."""

    def __init__(
        self,
        base_url: str,
        client: httpx.Client | None = None,
        breaker: CircuitBreaker | None = None,
        budget: QueryBudgetTracker | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=5.0)
        self.breaker = breaker or CircuitBreaker("tempo")
        self.budget = budget or QueryBudgetTracker()
        self.degraded_reason: str | None = None

    def list_spans(
        self, dataset_id: str, service_id: str | None = None, trace_id: str | None = None
    ) -> list[TraceSpan]:
        if self.breaker.is_open or not self.budget.try_consume(1):
            self.degraded_reason = "Tempo breaker open or budget exhausted"
            return []

        try:
            trace_ids: list[str] = [trace_id] if trace_id else []
            if not trace_ids:
                search_resp = self._client.get(
                    f"{self._base}/api/search",
                    params={"limit": "20"},
                )
                search_resp.raise_for_status()
                trace_ids = [t["traceID"] for t in search_resp.json().get("traces", []) if t.get("traceID")]

            all_spans: list[TraceSpan] = []
            for tid in trace_ids[:10]:
                if not self.budget.try_consume(1):
                    break
                tr_resp = self._client.get(f"{self._base}/api/traces/{tid}")
                tr_resp.raise_for_status()
                _, spans = parse_otlp_payload(tr_resp.json(), {})
                all_spans.extend(sp for _, sp in spans)

            self.breaker.record_success()
            self.degraded_reason = None
            if service_id:
                return [s for s in all_spans if s.service_id == service_id or s.trace_id in {x.trace_id for x in all_spans if x.service_id == service_id}]
            return all_spans
        except Exception as exc:  # noqa: BLE001
            self.breaker.record_failure(str(exc))
            self.degraded_reason = f"Tempo unavailable: {exc}"
            return []


_OTEL_PROBE_LOCK = threading.Lock()
_OTEL_PROBE_CACHE: dict[tuple[str, str, str, str], tuple[float, dict[str, Any]]] = {}


def probe_otel_stack(
    prom_url: str,
    loki_url: str,
    tempo_url: str,
    collector_health_url: str = "http://localhost:4318",
    ttl_seconds: float = 5.0,
) -> dict[str, Any]:
    """Non-blocking TTL-cached readiness probe for live stack services (R7, R13)."""
    cache_key = (prom_url, loki_url, tempo_url, collector_health_url)
    now = time.monotonic()
    with _OTEL_PROBE_LOCK:
        cached = _OTEL_PROBE_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < ttl_seconds:
            return cached[1]

    statuses: dict[str, dict[str, Any]] = {}
    with httpx.Client(timeout=0.5) as client:
        for name, url in (
            ("prometheus", f"{prom_url.rstrip('/')}/-/ready"),
            ("loki", f"{loki_url.rstrip('/')}/ready"),
            ("tempo", f"{tempo_url.rstrip('/')}/ready"),
            ("otel_collector", collector_health_url.rstrip("/")),
        ):
            try:
                r = client.get(url)
                statuses[name] = {"reachable": r.status_code < 500, "status_code": r.status_code}
            except Exception as exc:  # noqa: BLE001
                statuses[name] = {"reachable": False, "error": str(exc)}

    with _OTEL_PROBE_LOCK:
        _OTEL_PROBE_CACHE[cache_key] = (time.monotonic(), statuses)
    return statuses
