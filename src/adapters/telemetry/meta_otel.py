"""R13 Meta-OTel & Prometheus Self-Observability Collector for API and Worker."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import CollectorRegistry, Counter, Gauge, generate_latest


class PlatformTelemetryTracker:
    """Tracks per-route latency/counts and exposes Prometheus metrics + non-blocking OTel spans."""

    def __init__(self, service_name: str = "cha-bagan-ops-api") -> None:
        self._lock = threading.Lock()
        self._routes: dict[str, list[float]] = {}
        self._status_counts: dict[int, int] = {}
        self.started_at = time.time()

        self.registry = CollectorRegistry()
        self.req_counter = Counter(
            "cha_bagan_http_requests_total",
            "Total HTTP requests served by CHA-BAGAN OPS AI",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.inc_gauge = Gauge(
            "cha_bagan_active_incidents",
            "Active non-resolved incidents",
            registry=self.registry,
        )
        self.alert_gauge = Gauge(
            "cha_bagan_firing_alerts",
            "Firing 14B platform alerts",
            registry=self.registry,
        )
        self.queue_gauge = Gauge(
            "cha_bagan_outbox_queue_depth",
            "Pending outbox messages",
            registry=self.registry,
        )

        if isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider):
            provider = TracerProvider(resource=Resource.create({"service.name": os.getenv("INSTANCE_ID", service_name)}))
            trace.set_tracer_provider(provider)
        self.tracer = trace.get_tracer(service_name)

    def record_request(self, method: str, route: str, status_code: int, duration_ms: float) -> None:
        key = f"{method} {route}"
        with self._lock:
            buf = self._routes.setdefault(key, [])
            buf.append(duration_ms)
            if len(buf) > 200:
                del buf[: len(buf) - 200]
            self._status_counts[status_code] = self._status_counts.get(status_code, 0) + 1
        self.req_counter.labels(method=method, route=route, status=str(status_code)).inc()

    def endpoint_stats(self) -> list[dict[str, Any]]:
        with self._lock:
            out: list[dict[str, Any]] = []
            for route, samples in sorted(self._routes.items()):
                ordered = sorted(samples)
                p95_idx = min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))
                out.append(
                    {
                        "endpoint": route,
                        "count": len(samples),
                        "latest_ms": round(samples[-1], 2),
                        "avg_ms": round(sum(samples) / len(samples), 2),
                        "p95_ms": round(ordered[p95_idx], 2),
                    }
                )
            return out

    def status_summary(self) -> dict[str, int]:
        with self._lock:
            return {
                "total": sum(self._status_counts.values()),
                "errors_4xx": sum(v for k, v in self._status_counts.items() if 400 <= k < 500),
                "errors_5xx": sum(v for k, v in self._status_counts.items() if k >= 500),
            }

    def export_prometheus(
        self,
        active_incidents: int,
        firing_alerts: int,
        queue_depth: int,
    ) -> bytes:
        self.inc_gauge.set(active_incidents)
        self.alert_gauge.set(firing_alerts)
        self.queue_gauge.set(queue_depth)
        return generate_latest(self.registry)
