"""FastAPI driving adapter exposing Observe + Correlate + Fault Simulation endpoints (R1, R7, R8, R9, R17)."""

from __future__ import annotations

import os
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from adapters.telemetry.live_otel import probe_otel_stack
from api.container import CHALLENGE_SERVICES, PlatformContainer
from domain_core.errors import DomainError, RecordNotFoundError
from domain_core.slo import export_openslo_yaml, export_prometheus_rules_yaml

INSTANCE_ID = os.getenv("INSTANCE_ID", "api-local")


class LoadDatasetRequest(BaseModel):
    scenario: str = Field(default="A", min_length=1)
    reading_mode: str = Field(default="corrected")
    variant: str | None = None
    dataset_id: str | None = None


class FaultInjectRequest(BaseModel):
    service_id: str = Field(default="payments-api", min_length=1)
    fault_type: str = Field(default="100_percent_failure", min_length=1)
    merchant_id: str | None = None
    duration_minutes: int = Field(default=5, ge=1, le=60)
    rps: int = Field(default=10, ge=1, le=100)


class EvaluateRequest(BaseModel):
    dataset_id: str = Field(min_length=1)
    service_id: str = Field(default="payments-api", min_length=1)
    source: str | None = None


class PatchSLORequest(BaseModel):
    objective: float | None = Field(default=None, gt=0.0, lt=1.0)
    window_days: int | None = Field(default=None, ge=1, le=90)
    budgeting_method: str | None = None
    lookback_mode: str | None = None
    exclusions: dict[str, bool] | None = None


class AdapterSwapRequest(BaseModel):
    metrics: str | None = None
    logs: str | None = None
    traces: str | None = None


def create_app(container: PlatformContainer | None = None) -> FastAPI:
    ctr = container or PlatformContainer.from_root()
    app = FastAPI(title="CHA-BAGAN OPS AI", version="0.2.0")

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_hint,
            content={"error": exc.code, "message": exc.message, "detail": exc.detail},
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "instance_id": INSTANCE_ID}

    @app.get("/ready")
    def ready() -> dict[str, Any]:
        probes = probe_otel_stack(ctr.prom_url, ctr.loki_url, ctr.tempo_url, ctr.otel_url)
        degraded = [k for k, v in probes.items() if not v.get("reachable")]
        return {
            "status": "ready" if not degraded else "degraded",
            "instance_id": INSTANCE_ID,
            "active_adapters": ctr.active_adapters,
            "degraded_dependencies": degraded,
            "probes": probes,
        }

    @app.get("/api/v1/services")
    def list_services() -> dict[str, Any]:
        return {"services": CHALLENGE_SERVICES}

    @app.post("/api/v1/datasets/load")
    def load_dataset(req: LoadDatasetRequest) -> dict[str, Any]:
        try:
            meta = ctr.fixture_repo.load_scenario(
                scenario=req.scenario,
                reading_mode=req.reading_mode,
                variant=req.variant,
                dataset_id=req.dataset_id,
            )
            return {
                "dataset_id": meta["dataset_id"],
                "title": meta["title"],
                "scenario_code": meta["scenario_code"],
                "origin": meta["origin"].value,
                "origin_badge": meta["origin_badge"],
                "counts": meta["counts"],
            }
        except FileNotFoundError as exc:
            raise RecordNotFoundError("fixture", req.variant or req.scenario) from exc

    @app.post("/api/v1/simulate/fault")
    def inject_fault(req: FaultInjectRequest) -> dict[str, Any]:
        if req.service_id not in {s["id"] for s in CHALLENGE_SERVICES}:
            raise RecordNotFoundError("service", req.service_id)
        sim_meta = ctr.fixture_repo.inject_fault(
            service_id=req.service_id,
            fault_type=req.fault_type,
            merchant_id=req.merchant_id,
            duration_minutes=req.duration_minutes,
            rps=req.rps,
        )
        evaluation = ctr.evaluate_and_record(sim_meta["dataset_id"], req.service_id, source="fixture")
        return {
            "dataset": {
                "dataset_id": sim_meta["dataset_id"],
                "title": sim_meta["title"],
                "origin": sim_meta["origin"].value,
                "origin_badge": sim_meta["origin_badge"],
                "transactions": sim_meta["transactions"],
            },
            "evaluation": evaluation,
        }

    @app.get("/api/v1/slo")
    def get_slo(
        dataset_id: str | None = Query(default=None),
        source: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if dataset_id and source != "live" and ctr.fixture_repo.get_dataset_meta(dataset_id) is None:
            raise RecordNotFoundError("dataset", dataset_id)
        services_out: dict[str, Any] = {}
        for sid, slo in ctr.slo_configs.items():
            if dataset_id:
                services_out[sid] = ctr.compute_slo_for_dataset(dataset_id, sid, source=source)
            else:
                services_out[sid] = {"config": asdict(slo)}
        return {"services": services_out}

    @app.patch("/api/v1/slo/{service_id}")
    def patch_slo(service_id: str, req: PatchSLORequest) -> dict[str, Any]:
        if service_id not in ctr.slo_configs:
            raise RecordNotFoundError("slo_config", service_id)
        patch_dict = req.model_dump(exclude_none=True)
        updated = ctr.update_slo(service_id, patch_dict)
        return {"service_id": service_id, "config": asdict(updated)}

    @app.get("/api/v1/slo/{service_id}/export", response_class=PlainTextResponse)
    def export_slo(service_id: str, format: str = Query(default="openslo")) -> str:
        if service_id not in ctr.slo_configs:
            raise RecordNotFoundError("slo_config", service_id)
        slo = ctr.slo_configs[service_id]
        if format == "prometheus":
            return export_prometheus_rules_yaml(slo)
        return export_openslo_yaml(slo)

    @app.get("/api/v1/observations")
    def list_observations(
        dataset_id: str = Query(min_length=1),
        service_id: str = Query(default="payments-api"),
        source: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        if source != "live" and ctr.fixture_repo.get_dataset_meta(dataset_id) is None:
            raise RecordNotFoundError("dataset", dataset_id)
        m_port, l_port, t_port, origin = ctr._ports_for_source(source)
        meta = ctr.fixture_repo.get_dataset_meta(dataset_id) if source != "live" else None
        resolved_origin = meta["origin"] if meta else origin
        reqs = m_port.list_requests(dataset_id, service_id)
        mets = m_port.list_metrics(dataset_id, service_id)
        logs = l_port.list_logs(dataset_id)
        spans = t_port.list_spans(dataset_id)
        return {
            "dataset_id": dataset_id,
            "origin": resolved_origin.value,
            "origin_badge": resolved_origin.ui_badge,
            "requests_total": len(reqs),
            "requests": [asdict(r) for r in reqs[offset : offset + limit]],
            "metrics": [
                {
                    "id": m.id,
                    "name": m.name,
                    "type": m.metric_type,
                    "labels": m.labels,
                    "value_scalar": m.value_scalar,
                    "points_count": len(m.series_points),
                    "origin_badge": m.origin.ui_badge,
                }
                for m in mets
            ],
            "logs": [asdict(lg) for lg in logs[:limit]],
            "spans": [asdict(sp) for sp in spans[:limit]],
            "queries_executed": {
                "promql_errors": f'sum by (reporter, response_flags, destination_service) (increase(istio_requests_total{{source_workload="{service_id}", response_code=~"5.."}}[30m]))',
                "logql": f'{{service_name="{service_id}"}} |= "overflow" or "503"',
                "traceql": "{status=error}",
            },
        }

    @app.post("/api/v1/incidents/evaluate")
    def evaluate_incident(req: EvaluateRequest) -> dict[str, Any]:
        if req.service_id not in ctr.slo_configs:
            raise RecordNotFoundError("service", req.service_id)
        if req.source != "live" and ctr.fixture_repo.get_dataset_meta(req.dataset_id) is None:
            raise RecordNotFoundError("dataset", req.dataset_id)
        return ctr.evaluate_and_record(req.dataset_id, req.service_id, source=req.source)

    @app.get("/api/v1/incidents")
    def list_incidents() -> dict[str, Any]:
        return {"incidents": ctr.audit_store.list_incidents()}

    @app.get("/api/v1/incidents/{incident_id}")
    def get_incident(incident_id: str) -> dict[str, Any]:
        inc = ctr.audit_store.get_incident(incident_id)
        if inc is None:
            raise RecordNotFoundError("incident", incident_id)
        return inc

    @app.patch("/api/v1/controls/adapters")
    def swap_adapters(req: AdapterSwapRequest) -> dict[str, Any]:
        for k, v in req.model_dump(exclude_none=True).items():
            ctr.active_adapters[k] = v
        return {"active_adapters": ctr.active_adapters}

    return app


app = create_app()

class FaultInjectRequest(BaseModel):
    service_id: str = Field(default="payments-api", min_length=1)
    fault_type: str = Field(default="100_percent_failure", min_length=1)
    merchant_id: str | None = None
    duration_minutes: int = Field(default=5, ge=1, le=60)
    rps: int = Field(default=10, ge=1, le=100)


class EvaluateRequest(BaseModel):
    dataset_id: str = Field(min_length=1)
    service_id: str = Field(default="payments-api", min_length=1)
    source: str | None = None


class PatchSLORequest(BaseModel):
    objective: float | None = Field(default=None, gt=0.0, lt=1.0)
    window_days: int | None = Field(default=None, ge=1, le=90)
    budgeting_method: str | None = None
    lookback_mode: str | None = None
    exclusions: dict[str, bool] | None = None


class AdapterSwapRequest(BaseModel):
    metrics: str | None = None
    logs: str | None = None
    traces: str | None = None


def create_app(container: PlatformContainer | None = None) -> FastAPI:
    ctr = container or PlatformContainer.from_root()
    app = FastAPI(title="CHA-BAGAN OPS AI", version="0.2.0")

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_hint,
            content={"error": exc.code, "message": exc.message, "detail": exc.detail},
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "instance_id": INSTANCE_ID}

    @app.get("/ready")
    def ready() -> dict[str, Any]:
        probes = probe_otel_stack(ctr.prom_url, ctr.loki_url, ctr.tempo_url, ctr.otel_url)
        degraded = [k for k, v in probes.items() if not v.get("reachable")]
        return {
            "status": "ready" if not degraded else "degraded",
            "instance_id": INSTANCE_ID,
            "active_adapters": ctr.active_adapters,
            "degraded_dependencies": degraded,
            "probes": probes,
        }

    @app.get("/api/v1/services")
    def list_services() -> dict[str, Any]:
        return {"services": CHALLENGE_SERVICES}

    @app.post("/api/v1/datasets/load")
    def load_dataset(req: LoadDatasetRequest) -> dict[str, Any]:
        try:
            meta = ctr.fixture_repo.load_scenario(
                scenario=req.scenario,
                reading_mode=req.reading_mode,
                variant=req.variant,
                dataset_id=req.dataset_id,
            )
            return {
                "dataset_id": meta["dataset_id"],
                "title": meta["title"],
                "scenario_code": meta["scenario_code"],
                "origin": meta["origin"].value,
                "origin_badge": meta["origin_badge"],
                "counts": meta["counts"],
            }
        except FileNotFoundError as exc:
            raise RecordNotFoundError("fixture", req.variant or req.scenario) from exc

    @app.post("/api/v1/simulate/fault")
    def inject_fault(req: FaultInjectRequest) -> dict[str, Any]:
        if req.service_id not in {s["id"] for s in CHALLENGE_SERVICES}:
            raise RecordNotFoundError("service", req.service_id)
        sim_meta = ctr.fixture_repo.inject_fault(
            service_id=req.service_id,
            fault_type=req.fault_type,
            merchant_id=req.merchant_id,
            duration_minutes=req.duration_minutes,
            rps=req.rps,
        )
        evaluation = ctr.evaluate_and_record(sim_meta["dataset_id"], req.service_id, source="fixture")
        return {
            "dataset": {
                "dataset_id": sim_meta["dataset_id"],
                "title": sim_meta["title"],
                "origin": sim_meta["origin"].value,
                "origin_badge": sim_meta["origin_badge"],
                "transactions": sim_meta["transactions"],
            },
            "evaluation": evaluation,
        }

    @app.get("/api/v1/slo")
    def get_slo(
        dataset_id: str | None = Query(default=None),
        source: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if dataset_id and source != "live" and ctr.fixture_repo.get_dataset_meta(dataset_id) is None:
            raise RecordNotFoundError("dataset", dataset_id)
        services_out: dict[str, Any] = {}
        for sid, slo in ctr.slo_configs.items():
            if dataset_id:
                services_out[sid] = ctr.compute_slo_for_dataset(dataset_id, sid, source=source)
            else:
                services_out[sid] = {"config": asdict(slo)}
        return {"services": services_out}

    @app.patch("/api/v1/slo/{service_id}")
    def patch_slo(service_id: str, req: PatchSLORequest) -> dict[str, Any]:
        if service_id not in ctr.slo_configs:
            raise RecordNotFoundError("slo_config", service_id)
        patch_dict = req.model_dump(exclude_none=True)
        updated = ctr.update_slo(service_id, patch_dict)
        return {"service_id": service_id, "config": asdict(updated)}

    @app.get("/api/v1/slo/{service_id}/export", response_class=PlainTextResponse)
    def export_slo(service_id: str, format: str = Query(default="openslo")) -> str:
        if service_id not in ctr.slo_configs:
            raise RecordNotFoundError("slo_config", service_id)
        slo = ctr.slo_configs[service_id]
        if format == "prometheus":
            return export_prometheus_rules_yaml(slo)
        return export_openslo_yaml(slo)

    @app.get("/api/v1/observations")
    def list_observations(
        dataset_id: str = Query(min_length=1),
        service_id: str = Query(default="payments-api"),
        source: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        if source != "live" and ctr.fixture_repo.get_dataset_meta(dataset_id) is None:
            raise RecordNotFoundError("dataset", dataset_id)
        m_port, l_port, t_port, origin = ctr._ports_for_source(source)  # noqa: SLF001
        meta = ctr.fixture_repo.get_dataset_meta(dataset_id) if source != "live" else None
        resolved_origin = meta["origin"] if meta else origin
        reqs = m_port.list_requests(dataset_id, service_id)
        mets = m_port.list_metrics(dataset_id, service_id)
        logs = l_port.list_logs(dataset_id)
        spans = t_port.list_spans(dataset_id)
        return {
            "dataset_id": dataset_id,
            "origin": resolved_origin.value,
            "origin_badge": resolved_origin.ui_badge,
            "requests_total": len(reqs),
            "requests": [asdict(r) for r in reqs[offset : offset + limit]],
            "metrics": [
                {
                    "id": m.id,
                    "name": m.name,
                    "type": m.metric_type,
                    "labels": m.labels,
                    "value_scalar": m.value_scalar,
                    "points_count": len(m.series_points),
                    "origin_badge": m.origin.ui_badge,
                }
                for m in mets
            ],
            "logs": [asdict(lg) for lg in logs[:limit]],
            "spans": [asdict(sp) for sp in spans[:limit]],
            "queries_executed": {
                "promql_errors": f'sum by (reporter, response_flags, destination_service) (increase(istio_requests_total{{source_workload="{service_id}", response_code=~"5.."}}[30m]))',
                "logql": f'{{service_name="{service_id}"}} |= "overflow" or "503"',
                "traceql": "{status=error}",
            },
        }

    @app.post("/api/v1/incidents/evaluate")
    def evaluate_incident(req: EvaluateRequest) -> dict[str, Any]:
        if req.service_id not in ctr.slo_configs:
            raise RecordNotFoundError("service", req.service_id)
        if req.source != "live" and ctr.fixture_repo.get_dataset_meta(req.dataset_id) is None:
            raise RecordNotFoundError("dataset", req.dataset_id)
        return ctr.evaluate_and_record(req.dataset_id, req.service_id, source=req.source)

    @app.get("/api/v1/incidents")
    def list_incidents() -> dict[str, Any]:
        return {"incidents": ctr.audit_store.list_incidents()}

    @app.get("/api/v1/incidents/{incident_id}")
    def get_incident(incident_id: str) -> dict[str, Any]:
        inc = ctr.audit_store.get_incident(incident_id)
        if inc is None:
            raise RecordNotFoundError("incident", incident_id)
        return inc

    @app.patch("/api/v1/controls/adapters")
    def swap_adapters(req: AdapterSwapRequest) -> dict[str, Any]:
        for k, v in req.model_dump(exclude_none=True).items():
            ctr.active_adapters[k] = v
        return {"active_adapters": ctr.active_adapters}

    return app


app = create_app()
