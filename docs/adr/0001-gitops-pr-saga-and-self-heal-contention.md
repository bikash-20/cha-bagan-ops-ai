# 0001 — Avoiding GitOps Controller Contention via Safety Chain and Field-Level PR Saga

Status: accepted

Out-of-band patches applied directly to a cluster conflict with self-healing GitOps controllers (`argocd` reverting in ~30s with growing backoff, or `flux` reconciling silently on a 10-minute `Kustomization` interval), while naive `git revert` commits can accidentally undo unrelated emergency mitigations on the same manifest (`CHG-2207` / `EMERGENCY-1142`). We decided to gate every remediation through an ordered Safety Chain (`human_recency -> emergency_record -> self_heal_ownership -> sync_window -> idempotency -> blast_radius -> autonomy_level -> approval`) and execute GitOps changes as a compensable **Git PR Saga** that applies targeted field-level YAML patches rather than blind full-commit reverts.

## Considered Options
- **Out-of-band cluster `kubectl patch` / Envoy override:** Rejected because self-healing controllers immediately overwrite it (`0.7% <-> 14%` flapping loop) unless an active `deny` sync window explicitly prevents reconciliation (`gitops-sync-window`).
- **Blind `git revert <sha>`:** Rejected because multi-field or sequential commits collide with subsequent `EMERGENCY-` hotfixes (`gitops-revert-conflict`).

## Consequences
- Every Git remediation defaults to `L1 Suggest` (opens a dry-run-checked revert PR with evidence links and waits for human approval + CI + controller sync confirmation).
- On `gitops-sync-window` where a `deny` window blocks self-heal, the `SyncWindowGuard` clears false-positive contention refusals while still tracking window expiration.
- Each Saga step registers an explicit reverse compensation (`close_pr <- reapply_previous_revision <- reenable_autosync`) and separates `cause_removed` from `symptom_resolved` (`R12`) to prevent loops during metastable retry storms.
