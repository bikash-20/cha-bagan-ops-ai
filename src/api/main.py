"""FastAPI driving adapter exposing R1-R17 REST endpoints & exact §12 validation order."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import asdict
from typing import Any, Literal

from fastapi import FastAPI, Header, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from adapters.telemetry.live_otel import probe_otel_stack
from api.auth import (
    SEEDED_PERSONAS,
    Principal,
    decode_jwt,
    issue_jwt,
    require_roles,
)
from api.container import CHALLENGE_SERVICES, PlatformContainer
from domain_core.errors import DomainError, RecordNotFoundError
from domain_core.slo import export_openslo_yaml, export_prometheus_rules_yaml

INSTANCE_ID = os.getenv("INSTANCE_ID", "api-local")


class DemoSwitchRequest(BaseModel):
    persona_id: str = Field(min_length=1)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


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


class DemoChangeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["git", "gitops", "k8s_audit", "feature_flag"] = "git"
    object_kind: str = Field(min_length=1, max_length=80)
    object_name: str = Field(min_length=1, max_length=160)
    field_path: str = Field(min_length=1, max_length=200)
    previous_value: str | None = Field(default=None, max_length=200)
    current_value: str | None = Field(default=None, max_length=200)


class DemoTelemetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_id: str = Field(min_length=1, max_length=80)
    window_minutes: int = Field(default=5, ge=1, le=60)
    request_count: int = Field(default=100, ge=1, le=2000)
    error_count: int = Field(default=8, ge=0, le=2000)
    p99_latency_ms: int = Field(default=850, ge=1, le=60000)
    response_flag: Literal["UO", "UH", "URX", "RL"] | None = None
    error_message: str | None = Field(default=None, max_length=500)
    trace_id: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{32}$")
    change_event: DemoChangeInput | None = None

    @model_validator(mode="after")
    def validate_error_count(self) -> DemoTelemetryRequest:
        if self.error_count > self.request_count:
            raise ValueError("error_count cannot exceed request_count")
        return self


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


class AttributionRequest(BaseModel):
    decision: str = Field(default="confirm")
    abstention_correct: bool | None = None
    object_kind: str = Field(default="DestinationRule", min_length=1)
    object_name: str = Field(min_length=1)
    field: str = Field(min_length=1)
    previous_value: str | None = None
    current_value: str | None = None
    change_event: str = Field(min_length=1)
    ruled_out: list[str] = Field(default_factory=list)
    rationale: str = ""


class PatchIncidentRequest(BaseModel):
    severity: str | None = None
    severity_reason: str | None = None
    status: str | None = None
    reason: str | None = None


class CreatePlanRequest(BaseModel):
    execution_mode: str | None = None


class ApprovalRequest(BaseModel):
    plan_id: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    edited_actions: list[dict[str, Any]] | None = None
    rationale: str = ""


class ExecuteActionRequest(BaseModel):
    plan_id: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    target: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    dry_run: bool = False


class VerifyRequest(BaseModel):
    cause_removed: bool
    symptom_resolved: bool


class FailurePredictionRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    p99_latency_ms: float = Field(ge=0, le=60000)
    p99_delta_5m: float = Field(ge=-60000, le=60000)
    error_rate_pct: float = Field(ge=0, le=100)
    error_delta_5m: float = Field(ge=-100, le=100)
    cpu_pct: float = Field(ge=0, le=100)
    cpu_delta_5m: float = Field(ge=-100, le=100)
    memory_pct: float = Field(ge=0, le=100)
    memory_delta_5m: float = Field(ge=-100, le=100)
    traffic_growth_pct: float = Field(ge=-100, le=1000)
    retry_rate_pct: float = Field(ge=0, le=100)


class CloseIncidentRequest(BaseModel):
    summary: str = Field(default="Verified recovery closure", min_length=1)


class KillSwitchRequest(BaseModel):
    enabled: bool


class AdapterSwapRequest(BaseModel):
    metrics: str | None = None
    logs: str | None = None
    traces: str | None = None
    remediation: str | None = None
    reasoning: str | None = None


class AnalyzeIncidentRequest(BaseModel):
    mode: str | None = None
    fault_id: str | None = None


def create_app(container: PlatformContainer | None = None) -> FastAPI:
    ctr = container or PlatformContainer.from_root()
    app = FastAPI(title="CHA-BAGAN OPS AI", version="0.4.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def meta_otel_middleware(request: Request, call_next: Any) -> Any:
        requested_id = request.headers.get("x-request-id")
        try:
            request_id = str(uuid.UUID(requested_id)) if requested_id else uuid.uuid4().hex
        except ValueError:
            request_id = uuid.uuid4().hex
        request.state.request_id = request_id
        t0 = time.perf_counter()
        response = await call_next(request)
        ms = (time.perf_counter() - t0) * 1000.0
        ctr.meta_telemetry.record_request(request.method, request.url.path, response.status_code, ms)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_hint,
            content={"error": exc.code, "message": exc.message, "detail": exc.detail},
        )

    def _auth_principal(authorization: str | None) -> Principal:
        return decode_jwt(authorization)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "instance_id": INSTANCE_ID}

    @app.get("/metrics", response_class=PlainTextResponse)
    def prometheus_metrics() -> PlainTextResponse:
        return PlainTextResponse(
            ctr.export_prometheus_metrics().decode("utf-8"),
            media_type="text/plain; version=0.0.4",
        )

    @app.get("/ready")
    def ready() -> dict[str, Any]:
        ctr._sync_runtime_controls()
        probes = probe_otel_stack(ctr.prom_url, ctr.loki_url, ctr.tempo_url, ctr.otel_url)
        degraded = [k for k, v in probes.items() if not v.get("reachable")]
        return {
            "status": "ready" if not degraded else "degraded",
            "instance_id": INSTANCE_ID,
            "active_adapters": ctr.active_adapters,
            "kill_switch": ctr.kill_switch,
            "degraded_dependencies": degraded,
            "probes": probes,
        }

    # --- Auth & Personas ---
    @app.get("/api/v1/auth/personas")
    def list_personas() -> dict[str, Any]:
        all_p = [asdict(p) | {"persona_id": pid} for pid, p in SEEDED_PERSONAS.items()]
        quick = [p for p in all_p if p["quick_toggle"]]
        return {"quick_toggle": quick, "all_personas": all_p}

    @app.post("/api/v1/auth/demo-switch")
    def demo_switch(req: DemoSwitchRequest) -> dict[str, Any]:
        if req.persona_id not in SEEDED_PERSONAS:
            raise RecordNotFoundError("persona", req.persona_id)
        p = SEEDED_PERSONAS[req.persona_id]
        token, exp = issue_jwt(p)
        return {"access_token": token, "token_type": "bearer", "expires_at_utc": exp, "user": asdict(p)}

    @app.post("/api/v1/auth/login")
    def login(req: LoginRequest) -> dict[str, Any]:
        match = next((p for p in SEEDED_PERSONAS.values() if p.email == req.email), None)
        if not match or req.password != "kolapata-demo":
            raise DomainError("INVALID_CREDENTIALS", "Invalid email or password", "Use demo-switch or password 'kolapata-demo'", 401)
        token, exp = issue_jwt(match)
        return {"access_token": token, "token_type": "bearer", "expires_at_utc": exp, "user": asdict(match)}

    @app.get("/api/v1/auth/me")
    def auth_me(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return asdict(_auth_principal(authorization))

    # --- Services, Datasets & SLOs ---
    @app.get("/api/v1/services")
    def list_services() -> dict[str, Any]:
        return {"services": CHALLENGE_SERVICES}

    @app.get("/api/v1/datasets")
    def list_datasets() -> dict[str, Any]:
        items = []
        for meta in ctr.fixture_repo._datasets.values():
            origin = meta["origin"]
            items.append(
                {
                    "dataset_id": meta["dataset_id"],
                    "title": meta["title"],
                    "scenario_code": meta.get("scenario_code"),
                    "source_kind": meta.get("source_kind"),
                    "origin": origin.value if hasattr(origin, "value") else str(origin),
                    "origin_badge": meta.get("origin_badge", "SIMULATED"),
                    "service_id": meta.get("service_id"),
                    "merchant_id": meta.get("merchant_id"),
                    "transactions": meta.get("transactions"),
                }
            )
        return {"datasets": list(reversed(items))}

    @app.post("/api/v1/demo/ingest")
    def submit_demo_telemetry(
        req: DemoTelemetryRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL",), "submit_demo_telemetry")
        return ctr.ingest_demo_telemetry(
            req.model_dump(),
            request_id=request.state.request_id,
            principal=principal,
        )

    @app.get("/api/v1/demo/runs")
    def list_demo_runs(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "ENGINEERING_MANAGER"), "view_demo_runs")
        return {"runs": ctr.list_demo_runs()}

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
                services_out[sid] = {"config": asdict(slo), "budget_remaining_ratio": ctr.service_budgets.get(sid, 1.0)}
        return {"services": services_out}

    @app.patch("/api/v1/slo/{service_id}")
    def patch_slo(service_id: str, req: PatchSLORequest) -> dict[str, Any]:
        if service_id not in ctr.slo_configs:
            raise RecordNotFoundError("slo_config", service_id)
        updated = ctr.update_slo(service_id, req.model_dump(exclude_none=True))
        return {"service_id": service_id, "config": asdict(updated)}

    @app.get("/api/v1/slo/{service_id}/export", response_class=PlainTextResponse)
    def export_slo(service_id: str, format: str = Query(default="openslo")) -> str:
        if service_id not in ctr.slo_configs:
            raise RecordNotFoundError("slo_config", service_id)
        slo = ctr.slo_configs[service_id]
        return export_prometheus_rules_yaml(slo) if format == "prometheus" else export_openslo_yaml(slo)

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
                {"id": m.id, "name": m.name, "type": m.metric_type, "labels": m.labels, "value_scalar": m.value_scalar, "points_count": len(m.series_points), "origin_badge": m.origin.ui_badge}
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

    @app.get("/api/v1/revisions")
    def list_revisions(dataset_id: str = Query(min_length=1), source: str | None = Query(default=None)) -> dict[str, Any]:
        if ctr.fixture_repo.get_dataset_meta(dataset_id) is None:
            raise RecordNotFoundError("dataset", dataset_id)
        sources = (source,) if source else ("git", "gitops", "k8s_audit", "feature_flag")
        return {"revisions": [asdict(c) for c in ctr.fixture_repo.list_changes(dataset_id, sources)]}

    @app.get("/api/v1/history/{entity_id}")
    def get_history(entity_id: str) -> dict[str, Any]:
        evs = ctr.audit_store.list_events(entity_id)
        if not evs and ctr.audit_store.get_incident(entity_id) is None and ctr.audit_store.get_plan(entity_id) is None:
            raise RecordNotFoundError("entity", entity_id)
        return {"entity_id": entity_id, "events": evs}

    @app.get("/api/v1/admin/telemetry")
    def admin_telemetry() -> dict[str, Any]:
        return ctr.admin_telemetry()

    @app.get("/api/v1/ml/status")
    def ml_status() -> dict[str, Any]:
        return ctr.ml_models.status()

    @app.post("/api/v1/ml/failure-prediction")
    def predict_failure(req: FailurePredictionRequest) -> dict[str, Any]:
        return ctr.ml_models.predict_failure(req.model_dump())

    @app.get("/api/v1/calibration")
    def calibration() -> dict[str, Any]:
        return ctr.calibration_summary()

    @app.get("/api/v1/incidents/{incident_id}/pir")
    def get_pir(incident_id: str, format: str = Query(default="json")) -> Any:
        bundle = ctr.pir_for_incident(incident_id)
        if format == "markdown":
            return PlainTextResponse(bundle["markdown"], media_type="text/markdown; charset=utf-8")
        return bundle

    @app.get("/api/v1/incidents/{incident_id}/timeline-series")
    def get_incident_timeline_series(incident_id: str) -> dict[str, Any]:
        return ctr.incident_timeline_series(incident_id)

    @app.get("/api/v1/events/stream")
    async def stream_platform_events(request: Request, once: bool = Query(default=False)) -> StreamingResponse:
        async def _event_gen() -> Any:
            last_sig = ""
            ticks = 0
            while True:
                if await request.is_disconnected():
                    break
                ctr._sync_runtime_controls()
                incs = ctr.audit_store.list_incidents()
                evs = ctr.audit_store.list_events()
                latest_ev_id = evs[-1]["event_id"] if evs else "none"
                latest_inc_upd = incs[-1]["updated_at"] if incs else "none"
                sig = f"{len(incs)}:{len(evs)}:{latest_ev_id}:{latest_inc_upd}:{ctr.kill_switch}"
                if sig != last_sig or once:
                    last_sig = sig
                    payload = json.dumps(
                        {
                            "incident_count": len(incs),
                            "event_count": len(evs),
                            "latest_event_id": latest_ev_id,
                            "kill_switch": ctr.kill_switch,
                            "instance_id": INSTANCE_ID,
                        }
                    )
                    yield f"event: platform_sync\ndata: {payload}\n\n"
                    if once:
                        break
                else:
                    ticks += 1
                    if ticks % 5 == 0:
                        yield ": keepalive\n\n"
                await asyncio.sleep(1.5)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # --- Incident Lifecycle (§11 + Exact §12 Validation Order) ---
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

    @app.post("/api/v1/incidents/{incident_id}/analyze")
    def analyze_incident(
        incident_id: str,
        req: AnalyzeIncidentRequest | None = None,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "analyze_incident")
        body = req or AnalyzeIncidentRequest()
        return ctr.analyze_incident(incident_id, principal=principal, mode_override=body.mode, fault_id=body.fault_id)

    @app.post("/api/v1/incidents/{incident_id}/attribution")
    def confirm_attribution(
        incident_id: str,
        req: AttributionRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "SERVICE_OWNER", "PLATFORM_ADMIN"), "confirm_attribution")
        return ctr.confirm_attribution(incident_id, req.model_dump(), principal)

    @app.patch("/api/v1/incidents/{incident_id}")
    def patch_incident(
        incident_id: str,
        req: PatchIncidentRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "patch_incident")
        return ctr.patch_incident(incident_id, req.model_dump(exclude_none=True), principal)

    @app.get("/api/v1/incidents/{incident_id}/plans")
    def list_incident_plans(incident_id: str) -> dict[str, Any]:
        ctr._get_incident_or_404(incident_id)
        return {"incident_id": incident_id, "plans": ctr.audit_store.list_plans_for_incident(incident_id)}

    @app.post("/api/v1/incidents/{incident_id}/plans")
    def create_plan(
        incident_id: str,
        req: CreatePlanRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "create_plan")
        return ctr.create_plan(incident_id, req.model_dump(exclude_none=True), principal)

    @app.post("/api/v1/incidents/{incident_id}/approvals")
    def approve_plan(
        incident_id: str,
        req: ApprovalRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "approve_plan")
        return ctr.approve_plan(incident_id, req.model_dump(), principal)

    @app.post("/api/v1/incidents/{incident_id}/actions")
    def execute_action(
        incident_id: str,
        req: ExecuteActionRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        # §12 Step 1: Field presence & type already validated by Pydantic (422)
        # §12 Step 2: Identifier resolution (404, no coercion)
        ctr._get_incident_or_404(incident_id)
        ctr._get_plan_or_404(incident_id, req.plan_id)

        # §12 Step 3: Idempotency check BEFORE authorization & state preconditions
        existing = ctr.audit_store.get_idempotency(req.idempotency_key)
        if existing is not None:
            if existing.get("incident_id") != incident_id:
                raise DomainError(
                    "IDEMPOTENCY_KEY_CONFLICT",
                    f"Idempotency key '{req.idempotency_key}' is already bound to incident '{existing.get('incident_id')}'",
                    "Use a distinct idempotency_key per action.",
                    status_hint=409,
                )
            existing["replay_count"] = int(existing.get("replay_count", 0)) + 1
            ctr.audit_store.save_idempotency(existing)
            ctr._append_event(
                req.action_id,
                incident_id,
                "action_replayed",
                "idempotency-guard",
                f"Duplicate idempotency_key '{req.idempotency_key}' suppressed; original outcome returned",
            )
            return {**existing["response_json"], "replayed": True}

        # §12 Step 4: Authorisation & RBAC
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "execute_action")

        # §12 Step 5: State preconditions & Safety Chain + Saga execution
        _, body = ctr.execute_action_step_4_5(incident_id, req.model_dump(), principal)
        return body

    @app.post("/api/v1/incidents/{incident_id}/verification")
    def verify_incident(
        incident_id: str,
        req: VerifyRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "verify_recovery")
        return ctr.verify_incident(incident_id, req.model_dump(), principal)

    @app.post("/api/v1/incidents/{incident_id}/closure")
    def close_incident(
        incident_id: str,
        req: CloseIncidentRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("SRE_ONCALL", "PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "close_incident")
        return ctr.close_incident(incident_id, req.model_dump(), principal)

    # --- Controls ---
    @app.post("/api/v1/controls/kill-switch")
    def toggle_kill_switch(
        req: KillSwitchRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "toggle_kill_switch")
        return ctr.toggle_kill_switch(req.enabled, principal)

    @app.get("/api/v1/controls/reasoning-status")
    def reasoning_status() -> dict[str, Any]:
        return ctr.reasoning_status()

    @app.patch("/api/v1/controls/adapters")
    def swap_adapters(
        req: AdapterSwapRequest,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        principal = _auth_principal(authorization)
        require_roles(principal, ("PLATFORM_ENGINEER", "PLATFORM_ADMIN"), "swap_adapters")
        return {"active_adapters": ctr.swap_adapters(req.model_dump(exclude_none=True), principal)}

    return app


app = create_app()
