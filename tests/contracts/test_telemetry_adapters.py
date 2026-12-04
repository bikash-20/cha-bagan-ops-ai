"""Contract tests for Fixture and Live OTel/Prometheus/Loki/Tempo adapters (R7, R9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from adapters.resilience import CircuitBreaker, QueryBudgetTracker
from adapters.telemetry.fixture_adapter import FixtureTelemetryRepository
from adapters.telemetry.live_otel import (
    LokiLogAdapter,
    PrometheusMetricsAdapter,
    TempoTraceAdapter,
)
from domain_core.models import TelemetryOrigin
from domain_core.observe_correlate import run_observe_and_correlate
from domain_core.slo import SLOConfig

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = ROOT / "fixtures"


def _sample_slo() -> SLOConfig:
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "slo.yaml").read_text(encoding="utf-8"))
    return SLOConfig.from_config_dict("payments-api", cfg)


def test_fixture_adapter_loads_part1_corrected_advanced_and_deduplicates() -> None:
    repo = FixtureTelemetryRepository(fixtures_dir=FIXTURES)
    ds = repo.load_scenario("A", reading_mode="corrected")
    assert ds["origin"] == TelemetryOrigin.FIXTURE
    assert ds["origin_badge"] == "SIMULATED"
    assert len(repo.list_requests(ds["dataset_id"], "payments-api")) == 30000

    # Re-loading same dataset deduplicates by obs_key without doubling counts
    repo.load_scenario("A", reading_mode="corrected", dataset_id=ds["dataset_id"])
    assert len(repo.list_requests(ds["dataset_id"], "payments-api")) == 30000

    # End-to-end Observe + Correlate on Fixture A
    res_a = run_observe_and_correlate(
        dataset_id=ds["dataset_id"],
        service_id="payments-api",
        slo=_sample_slo(),
        context=ds["context"],
        metrics_port=repo,
        log_port=repo,
        trace_port=repo,
        origin=ds["origin"],
    )
    assert res_a.incident_recommended is True
    assert res_a.recommended_severity == "SEV-1"
    assert "upstream_pool_or_queue_overflow" in res_a.correlation.detected_failure_modes


def test_fault_injection_preserves_simulated_origin_separate_from_measured() -> None:
    repo = FixtureTelemetryRepository(fixtures_dir=FIXTURES)
    sim = repo.inject_fault(
        service_id="payments-api",
        fault_type="100_percent_failure",
        merchant_id="M-1007",
        duration_minutes=5,
        rps=10,
    )
    assert sim["origin"] == TelemetryOrigin.SIMULATED
    assert sim["origin_badge"] == "SIMULATED"
    assert sim["transactions"]["failed"] == 3000
    res = run_observe_and_correlate(
        dataset_id=sim["dataset_id"],
        service_id="payments-api",
        slo=_sample_slo(),
        context=sim["context"],
        metrics_port=repo,
        log_port=repo,
        trace_port=repo,
        origin=TelemetryOrigin.SIMULATED,
    )
    assert res.origin == TelemetryOrigin.SIMULATED
    assert res.origin_badge == "SIMULATED"
    assert res.incident_recommended is True
    assert res.sli_requests is not None
    assert res.sli_requests.user_visible_error_rate == 1.0


def test_live_prometheus_loki_tempo_adapters_normalize_and_tag_measured() -> None:
    now_ts = int(datetime(2026, 12, 4, 12, 0, tzinfo=UTC).timestamp())

    def prom_handler(request: httpx.Request) -> httpx.Response:
        if "/api/v1/query_range" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "resultType": "matrix",
                        "result": [
                            {
                                "metric": {
                                    "__name__": "istio_requests_total",
                                    "reporter": "source",
                                    "source_workload": "payments-api",
                                    "destination_service": "ledger-service",
                                    "response_code": "503",
                                    "response_flags": "UO",
                                },
                                "values": [[now_ts - 60, "100"], [now_ts, "520"]],
                            },
                            {
                                "metric": {
                                    "__name__": "istio_requests_total",
                                    "reporter": "destination",
                                    "destination_service": "payments-api",
                                    "response_code": "200",
                                    "response_flags": "-",
                                },
                                "values": [[now_ts - 60, "5900"], [now_ts, "11480"]],
                            },
                        ],
                    },
                },
            )
        return httpx.Response(200, json={"status": "success"})

    def loki_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "streams",
                    "result": [
                        {
                            "stream": {"service_name": "payments-api", "severity_text": "WARN"},
                            "values": [
                                [
                                    str(now_ts * 10**9),
                                    json.dumps(
                                        {
                                            "body": "upstream connect error or disconnect/reset before headers. reset reason: overflow",
                                            "traceid": "abcd1234",
                                            "attributes": {"Service_Name": "payments-api"},
                                        }
                                    ),
                                ]
                            ],
                        }
                    ],
                },
            },
        )

    def tempo_handler(request: httpx.Request) -> httpx.Response:
        if "/api/search" in str(request.url):
            return httpx.Response(200, json={"traces": [{"traceID": "abcd1234"}]})
        return httpx.Response(
            200,
            json={
                "batches": [
                    {
                        "resource": {
                            "attributes": [{"key": "service.name", "value": {"stringValue": "payments-api"}}]
                        },
                        "scopeSpans": [
                            {
                                "spans": [
                                    {
                                        "traceId": "abcd1234",
                                        "spanId": "span-cli-1",
                                        "parentSpanId": "",
                                        "kind": 3,
                                        "startTimeUnixNano": str(now_ts * 10**9),
                                        "endTimeUnixNano": str((now_ts * 10**9) + 30_000_000),
                                        "status": {"code": 2},
                                        "attributes": [
                                            {"key": "http.status_code", "value": {"intValue": "503"}},
                                            {"key": "server.address", "value": {"stringValue": "ledger-service"}},
                                            {"key": "response_flags", "value": {"stringValue": "UO"}},
                                        ],
                                    }
                                ]
                            }
                        ],
                    }
                ]
            },
        )

    prom = PrometheusMetricsAdapter(
        base_url="http://prom.local",
        client=httpx.Client(transport=httpx.MockTransport(prom_handler)),
        breaker=CircuitBreaker("prometheus"),
        budget=QueryBudgetTracker(max_queries=20),
    )
    loki = LokiLogAdapter(
        base_url="http://loki.local",
        client=httpx.Client(transport=httpx.MockTransport(loki_handler)),
        breaker=CircuitBreaker("loki"),
        budget=QueryBudgetTracker(max_queries=20),
    )
    tempo = TempoTraceAdapter(
        base_url="http://tempo.local",
        client=httpx.Client(transport=httpx.MockTransport(tempo_handler)),
        breaker=CircuitBreaker("tempo"),
        budget=QueryBudgetTracker(max_queries=20),
    )

    metrics = prom.list_metrics("live-otlp", "payments-api")
    logs = loki.list_logs("live-otlp", "payments-api")
    spans = tempo.list_spans("live-otlp", "payments-api")

    assert len(metrics) == 2
    assert metrics[0].origin == TelemetryOrigin.MEASURED
    assert metrics[0].origin.ui_badge == "MEASURED"
    assert logs[0].service_id == "payments-api"
    # ACL normalized legacy http.status_code -> http.response.status_code
    assert spans[0].attributes["http.response.status_code"] == 503


def test_live_adapter_circuit_breaker_handles_collector_or_backend_outage() -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    breaker = CircuitBreaker("prometheus", failure_threshold=2, cooldown_seconds=30.0)
    prom = PrometheusMetricsAdapter(
        base_url="http://prom.local",
        client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
        breaker=breaker,
        budget=QueryBudgetTracker(max_queries=10),
    )
    assert prom.list_metrics("live-otlp", "payments-api") == []
    assert prom.list_metrics("live-otlp", "payments-api") == []
    assert breaker.is_open is True
    assert prom.degraded_reason is not None


def test_acl_normalizes_live_tempo_batches_string_kinds_and_status() -> None:
    from adapters.telemetry.acl import parse_otlp_payload

    payload = {
        "batches": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "payments-api"}}]},
                "instrumentationLibrarySpans": [
                    {
                        "spans": [
                            {
                                "traceId": "deadbeef01",
                                "spanId": "span01",
                                "kind": "SPAN_KIND_CLIENT",
                                "startTimeUnixNano": "1733300000000000000",
                                "endTimeUnixNano": "1733300000025000000",
                                "status": {"code": "STATUS_CODE_ERROR"},
                                "attributes": [{"key": "http.status_code", "value": {"intValue": "503"}}],
                            }
                        ]
                    }
                ],
            }
        ]
    }
    _, spans = parse_otlp_payload(payload, {})
    assert len(spans) == 1
    assert spans[0][1].span_kind == "CLIENT"
    assert spans[0][1].status_code == "ERROR"
    assert spans[0][1].attributes["http.response.status_code"] == 503
