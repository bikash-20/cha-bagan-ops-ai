# Test suite

The current tests are grouped by architecture boundary, domain/unit behavior,
adapter contracts, and API behavior:

| Directory | Coverage |
|---|---|
| `architecture/` | Hexagonal dependency boundary |
| `unit/` | SLO, correlation, attribution, lifecycle, safety, agent trace, R14 learning, ML adapters |
| `contracts/` | Reasoning cascade and telemetry adapter contracts |
| `api/` | Demo ingestion, incident lifecycle/RBAC, evidence, calibration/PIR, ML endpoints |

Run all Python tests from the repository root:

```bash
uv run pytest
```

For the full local validation sequence, Docker startup, and a safe frontend-to-
backend demo, see [`../TEST.md`](../TEST.md). The design and expected scenario
behavior are summarized in [`../docs/test-matrix.md`](../docs/test-matrix.md).
