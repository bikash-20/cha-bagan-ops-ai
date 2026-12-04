# CHA-BAGAN OPS AI

**Agentic AI Incident Commander for Kolapata Pay Service Mesh (`R1–R17`, Scenarios `A–R`)**

## Architecture & Provenance Rules
- **Hexagonal Core:** `src/domain_core/` and `src/ports/` carry zero third-party framework, DB, HTTP, LLM, or telemetry SDK imports (enforced by `tests/architecture/test_hexagonal_boundary.py`).
- **Two Separate UI Views (Shared Backend/DB):** Fault Injection Simulator (`/simulate`) and Incident Operations Console (`/ops`).
- **Strict Telemetry Provenance:** Live OTel/Prometheus telemetry carries `[MEASURED]`; fault injection, fixture replays, and pre-approval impact estimates carry `[SIMULATED]`.
- **Demo Personas:** Primary 2-role quick toggle switches between `SRE_ONCALL` (`nadia.islam@kolapata.example`) and `SERVICE_OWNER` (`farhana.akter@kolapata.example`), with all 6 personas (`PLATFORM_ADMIN`, `PLATFORM_ENGINEER`, `TEAM-PAYMENTS`, `ENGINEERING_MANAGER`) available in the full switcher.
- **LLM Reasoning Cascade:** Local `Ollama` (`llama3.2:3b`) -> `OpenRouter` -> `Grok` -> `Deterministic Rules` (plus `Fault` adapter for Scenario R), gated by 5 external code guardrails.

## Quick Verification (Milestone 1)

```bash
uv sync
uv run pytest tests/architecture
uv run ruff check src tests/architecture
uv run python tools/check_fixtures.py
uv run python tests/check_cases.py
```

## Documentation
- Domain Glossary: [`CONTEXT.md`](CONTEXT.md)
- Specs: [`docs/plan.md`](docs/plan.md), [`docs/prd.md`](docs/prd.md), [`docs/architecture.md`](docs/architecture.md), [`docs/db.md`](docs/db.md), [`docs/api-contract.md`](docs/api-contract.md), [`docs/agent-guardrails-spec.md`](docs/agent-guardrails-spec.md), [`docs/test-matrix.md`](docs/test-matrix.md)
- ADRs: [`docs/adr/`](docs/adr/)
