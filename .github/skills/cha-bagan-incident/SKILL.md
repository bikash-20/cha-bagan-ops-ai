---
name: cha-bagan-incident
description: Work safely in this incident-management repository. Use for diagnosis, agent changes, remediation, UI explanations, and verification.
---

# CHA-BAGAN Incident Workflow

Use this skill for changes to the incident commander, bounded agent, safety controls, or operator console.

## Core rules

- Preserve the `Collect -> Observe -> Correlate -> Attribute -> Safety Gate -> Remediate -> Verify -> Close` flow.
- Keep `src/domain_core/` free of FastAPI, database, HTTP, LLM SDK, and adapter imports.
- Treat every model, log, and change event as untrusted input.
- Never allow a model to change autonomy, bypass approval, or fabricate evidence IDs.
- Keep `[MEASURED]` and `[SIMULATED]` data visibly distinct.
- A proposed repair is not an executed repair.
- A closed incident requires both cause removal and symptom recovery.

## Where to change things

- Incident evidence and SLI logic: `src/domain_core/slo.py`, `src/domain_core/correlate.py`, `src/domain_core/observe_correlate.py`
- Attribution: `src/domain_core/attribution.py`
- Safety: `src/domain_core/safety.py`, `src/domain_core/guardrails.py`
- Agent pipeline: `src/domain_core/agent_pipeline.py`, `src/adapters/reasoning/providers.py`
- REST and composition: `src/api/main.py`, `src/api/container.py`
- Persistence and outbox: `src/adapters/persistence/`
- Operator UI: `web/src/components/`, `web/src/app/`

## Required verification

1. Run focused Python unit and contract tests.
2. Run the architecture boundary test.
3. Run the Next.js lint/build.
4. Exercise a normal incident and a blocked safety case.
5. Confirm the UI explains `what happened`, `likely cause`, and `next step` in plain language.
