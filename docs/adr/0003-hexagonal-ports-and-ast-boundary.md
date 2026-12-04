# 0003 — Hexagonal Ports, Adapter Swappability, and AST Boundary Enforcement

Status: accepted

CHA-BAGAN OPS AI must run identically against offline JSON fixtures and live local Docker observability tools (`OTel Collector`, `Prometheus`, `Loki`, `Tempo`), swap adapters live via configuration (`Ollama <-> OpenRouter <-> Grok <-> Rules <-> Fault`), and keep its core SLO/safety/lifecycle logic trivially verifiable. We adopted a strict Hexagonal (Ports and Adapters) architecture where `domain_core` owns all driving/driven `Protocol` seams in `ports/`, imports zero third-party frameworks or I/O libraries, and is guarded by an automated AST import test in CI.

## Considered Options
- **Layered FastAPI-centric architecture (SQLAlchemy models + HTTP calls mixed into service functions):** Rejected because tight coupling makes config-only live adapter swaps fragile and violates Section 19's mandatory boundary test requirement.

## Consequences
- `domain_core` uses pure Python standard library types (`dataclasses`, `enum`, `datetime`, `typing.Protocol`), executing full acceptance suites over Scenarios A–R and all 10 variants in milliseconds without network or DB dependencies.
- All vendor format differences (`http.status_code` vs `http.response.status_code`, `Service_Name` vs `service.name`, provider chat completions JSON) are translated strictly at adapter boundaries (`ACL`) wrapped in circuit breakers.
