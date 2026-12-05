# Plain-language operator copy

Use this language model in operator-facing incident surfaces:

- "What is happening" — customer-visible impact and affected service.
- "What we think is responsible" — the corroborated configuration change or "not enough evidence".
- "Recommended next step" — review evidence, approve safely, execute a reviewable repair, verify recovery, or close.
- Avoid exposing raw terms such as `SLO`, `SLI`, `SSE`, `RBAC`, `CQRS`, `outbox`, or `GitOps` unless a short explanation follows them.
- Keep technical identifiers available for operators, but never make them the primary explanation.
- Always label estimates as simulated and live observations as measured.
