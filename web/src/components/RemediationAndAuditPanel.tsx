"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Check,
  GitPullRequest,
  History,
  Play,
  Repeat,
  Shield,
  ShieldBan,
  Wrench,
} from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { AuditEvent, IncidentRecord, PlanRecord } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { useOps } from "@/components/OpsContext";

function formatBstTime(iso: string): string {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const bst = new Date(dt.getTime() + 6 * 3600 * 1000);
  return `${bst.toISOString().slice(11, 19)} UTC+6`;
}

export function RemediationAndAuditPanel({
  incident,
  onUpdated,
}: {
  incident: IncidentRecord;
  onUpdated: (inc: IncidentRecord) => Promise<void>;
}) {
  const { token, activeAdapters, refreshAll, setBanner } = useOps();
  const [execMode, setExecMode] = useState<string>(
    activeAdapters.remediation === "git_pr" ? "git_pr" : "git_pr",
  );
  const [plan, setPlan] = useState<PlanRecord | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState(`rem-${incident.id.toLowerCase()}-1`);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [dryRun, setDryRun] = useState(false);
  const [lastSaga, setLastSaga] = useState<Record<string, unknown> | null>(null);
  const [lastReplayFlag, setLastReplayFlag] = useState<boolean | null>(null);
  const [causeRemoved, setCauseRemoved] = useState(true);
  const [symptomResolved, setSymptomResolved] = useState(true);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [pirPreview, setPirPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadHistoryAndPlans = useCallback(async () => {
    try {
      const [hRes, pRes] = await Promise.all([
        apiFetch<{ events: AuditEvent[] }>(`/api/v1/history/${incident.id}`, { silentAuth: true }),
        apiFetch<{ plans: PlanRecord[] }>(`/api/v1/incidents/${incident.id}/plans`, { silentAuth: true }),
      ]);
      setEvents(hRes.events);
      if (pRes.plans.length > 0) {
        const latest = pRes.plans[pRes.plans.length - 1];
        setPlan(latest);
        setExecMode(latest.execution_mode);
      }
    } catch {
      // Ignore if not yet created
    }
  }, [incident.id]);

  useEffect(() => {
    let active = true;
    async function hydrate() {
      try {
        const [hRes, pRes] = await Promise.all([
          apiFetch<{ events: AuditEvent[] }>(`/api/v1/history/${incident.id}`, { silentAuth: true }),
          apiFetch<{ plans: PlanRecord[] }>(`/api/v1/incidents/${incident.id}/plans`, { silentAuth: true }),
        ]);
        if (!active) return;
        setEvents(hRes.events);
        if (pRes.plans.length > 0) {
          const latest = pRes.plans[pRes.plans.length - 1];
          setPlan(latest);
          setExecMode(latest.execution_mode);
        }
      } catch {
        // Ignore transient errors
      }
    }
    void hydrate();
    return () => {
      active = false;
    };
  }, [incident.id, incident.latest_plan_id]);

  async function swapRemediationAdapter(nextMode: "simulated" | "git_pr") {
    setBusy(true);
    try {
      await apiFetch("/api/v1/controls/adapters", {
        method: "PATCH",
        token,
        body: JSON.stringify({ remediation: nextMode }),
      });
      setExecMode(nextMode);
      await refreshAll();
      setBanner("info", `Switched active Remediation adapter → ${nextMode}`);
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Adapter swap failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function proposePlan() {
    setBusy(true);
    try {
      const res = await apiFetch<{ incident: IncidentRecord; plan: PlanRecord }>(
        `/api/v1/incidents/${incident.id}/plans`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ execution_mode: execMode }),
        },
      );
      setPlan(res.plan);
      await onUpdated(res.incident);
      await loadHistoryAndPlans();
      setBanner(
        "info",
        `Plan ${res.plan.id} created (${res.plan.execution_mode}) — approval: ${res.plan.approval_state}`,
      );
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Plan creation failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function decidePlan(decision: "approve" | "reject" | "escalate") {
    if (!plan) return;
    setBusy(true);
    try {
      const res = await apiFetch<{ incident: IncidentRecord; plan: PlanRecord; duplicate_approval?: boolean }>(
        `/api/v1/incidents/${incident.id}/approvals`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            plan_id: plan.id,
            decision,
            rationale: `Human decision (${decision}) from Operations Dashboard`,
          }),
        },
      );
      setPlan(res.plan);
      await onUpdated(res.incident);
      await loadHistoryAndPlans();
      setBanner(
        "success",
        res.duplicate_approval
          ? "Duplicate approval suppressed safely (original approver preserved)"
          : `Plan ${plan.id} → ${res.plan.approval_state}`,
      );
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Approval failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function executeAction(overrideDryRun?: boolean) {
    const activePlanId = plan?.id ?? incident.latest_plan_id;
    if (!activePlanId) {
      setBanner("error", "Create a remediation plan first before executing an action.");
      return;
    }
    if (!idempotencyKey.trim()) {
      setKeyError("Non-empty idempotency_key is required (§12 Safety Contract).");
      return;
    }
    setKeyError(null);
    setBusy(true);
    const useDryRun = overrideDryRun ?? dryRun;
    try {
      const modeToUse = plan?.execution_mode ?? execMode;
      const actionName =
        modeToUse === "git_pr"
          ? "open_revert_pr"
          : String((plan?.chosen_action?.action as string) ?? "roll_back");
      const targetName =
        String((plan?.chosen_action?.target as string) ?? "") ||
        (incident.attributed_cause
          ? `${incident.attributed_cause.object_kind}/${incident.attributed_cause.object_name}`
          : `Service/${incident.service_id}`);

      const res = await apiFetch<{
        replayed: boolean;
        dry_run?: boolean;
        incident: IncidentRecord;
        saga: Record<string, unknown>;
      }>(`/api/v1/incidents/${incident.id}/actions`, {
        method: "POST",
        token,
        body: JSON.stringify({
          plan_id: activePlanId,
          action_id: `ACT-${incident.id}`,
          action: actionName,
          target: targetName,
          idempotency_key: idempotencyKey.trim(),
          dry_run: useDryRun,
        }),
      });
      setLastReplayFlag(res.replayed);
      setLastSaga(res.saga);
      await onUpdated(res.incident);
      await loadHistoryAndPlans();
      setBanner(
        res.saga?.succeeded === false ? "error" : "success",
        res.replayed
          ? `Idempotent Replay Suppressed Duplicate Execution (key: ${idempotencyKey.trim()})`
          : res.dry_run
            ? `[DRY-RUN] Validated ${actionName} without mutating incident state`
            : `Action executed — incident is now ${res.incident.status}`,
      );
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Execution refused";
      await loadHistoryAndPlans();
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function togglePirPreview() {
    if (pirPreview !== null) {
      setPirPreview(null);
      return;
    }
    setBusy(true);
    try {
      const res = await apiFetch<{ markdown: string }>(`/api/v1/incidents/${incident.id}/pir?format=json`);
      setPirPreview(res.markdown);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Failed to load PIR";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function verifyRecovery() {
    setBusy(true);
    try {
      const res = await apiFetch<{ verified: boolean; note: string; incident: IncidentRecord }>(
        `/api/v1/incidents/${incident.id}/verification`,
        {
          method: "POST",
          token,
          body: JSON.stringify({ cause_removed: causeRemoved, symptom_resolved: symptomResolved }),
        },
      );
      await onUpdated(res.incident);
      await loadHistoryAndPlans();
      setBanner(res.verified ? "success" : "info", res.note);
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Verification failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function closeIncident() {
    setBusy(true);
    try {
      const res = await apiFetch<{ incident: IncidentRecord }>(`/api/v1/incidents/${incident.id}/closure`, {
        method: "POST",
        token,
        body: JSON.stringify({ summary: "Closed after human review and verified SLO recovery" }),
      });
      await onUpdated(res.incident);
      await loadHistoryAndPlans();
      setBanner("success", `Incident ${incident.id} closed (RESOLVED)`);
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Closure failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function reopenIncident() {
    setBusy(true);
    try {
      const res = await apiFetch<IncidentRecord>(`/api/v1/incidents/${incident.id}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({ status: "ATTRIBUTING", reason: "Reopened for further investigation" }),
      });
      await onUpdated(res);
      await loadHistoryAndPlans();
      setBanner("info", `Incident ${incident.id} reopened to ATTRIBUTING (prior closure preserved)`);
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Reopen failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  const preservedEmergencies = Array.isArray(plan?.patch_plan?.preserved_emergency_records)
    ? (plan.patch_plan.preserved_emergency_records as string[])
    : [];

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
              Repair plan &amp; approval
            </h2>
          </div>

          <div className="flex items-center gap-1.5 text-[11px]">
            <span className="font-mono text-slate-500 dark:text-slate-400">
              Active Adapter: {activeAdapters.remediation ?? "simulated"}
            </span>
            <button
              type="button"
              onClick={() => void swapRemediationAdapter("simulated")}
              className={`rounded border px-2 py-0.5 font-mono ${
                activeAdapters.remediation === "simulated"
                  ? "border-emerald-600 bg-emerald-600 text-white font-bold"
                  : "border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300"
              }`}
            >
              simulated
            </button>
            <button
              type="button"
              onClick={() => void swapRemediationAdapter("git_pr")}
              className={`rounded border px-2 py-0.5 font-mono ${
                activeAdapters.remediation === "git_pr"
                  ? "border-emerald-600 bg-emerald-600 text-white font-bold"
                  : "border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300"
              }`}
            >
              git_pr
            </button>
          </div>
        </div>

        {/* Propose Plan Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Execution Mode"
            value={execMode}
            onChange={(e) => setExecMode(e.target.value)}
            className="min-w-0 max-w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-xs font-mono text-slate-900 dark:text-slate-100"
          >
            <option value="git_pr">git_pr (GitOps Pull Request Saga)</option>
            <option value="simulated">simulated (Sandbox Cluster Adapter)</option>
            <option value="out_of_band">out_of_band (Test Controller Contention 409)</option>
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={() => void proposePlan()}
            className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
            Propose Remediation Plan
          </button>
        </div>

        {plan && (
          <div className="space-y-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="font-mono font-bold text-slate-900 dark:text-slate-100">
                {plan.id} · {plan.ladder_level} ({plan.execution_mode}) · {plan.idempotency_class} / {plan.reversibility}
              </div>
              <span className="rounded bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-800 dark:text-slate-200">
                Approval: {plan.approval_state}
                {plan.approved_by ? ` (${plan.approved_by})` : ""}
              </span>
            </div>

            {/* Field-Level Patch Diff Preview */}
            {Boolean(plan.patch_plan?.field) && (
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] text-slate-200 space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-400">
                  <span>
                    Strategy: <strong className="text-emerald-400">{String(plan.patch_plan.strategy ?? "patch")}</strong>{" "}
                    · Path: {String(plan.patch_plan.path ?? "manifest.yaml")}
                  </span>
                  {preservedEmergencies.length > 0 && (
                    <span className="rounded bg-emerald-600/25 border border-emerald-500/40 px-1.5 py-0.5 text-emerald-300 font-bold">
                      Preserves Sibling Emergency: {preservedEmergencies.join(", ")}
                    </span>
                  )}
                </div>
                <div className="text-rose-400">
                  - {String(plan.patch_plan.field)}: {String(plan.patch_plan.from_value ?? "?")}
                </div>
                <div className="text-emerald-400">
                  + {String(plan.patch_plan.field)}: {String(plan.patch_plan.to_value ?? "?")}
                </div>
              </div>
            )}

            {plan.blocking_guard && (
              <div className="rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 p-2.5 text-xs text-amber-950 dark:text-amber-200 flex items-center gap-2">
                <ShieldBan className="h-4 w-4 text-amber-700 dark:text-amber-400 shrink-0" aria-hidden="true" />
                <span>
                  <strong>Safety Chain Hold [{plan.blocking_guard}]:</strong> {plan.blocking_reason}
                </span>
              </div>
            )}

            {/* 8 Safety Guard Checks */}
            <div className="flex flex-wrap gap-1.5">
              {plan.safety_chain.map((g) => (
                <span
                  key={g.guard_name}
                  title={g.reason}
                  className={`rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                    g.passed
                      ? "border-emerald-500/30 bg-emerald-500/15 text-emerald-800 dark:text-emerald-300"
                      : "border-rose-500/40 bg-rose-500/15 text-rose-800 dark:text-rose-300"
                  }`}
                >
                  {g.passed ? "PASS" : "HOLD"} · {g.guard_name}
                </span>
              ))}
            </div>

            {/* Ordered Recovery Ladder Strip */}
            {plan.actions && plan.actions.length > 0 && (
              <div className="flex flex-wrap items-center gap-1 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                <span className="font-bold uppercase mr-1">Recovery Ladder:</span>
                {plan.actions.map((act, idx) => {
                  const lvl = String(act.ladder_level ?? "");
                  const active = lvl === plan.ladder_level;
                  return (
                    <span
                      key={idx}
                      className={`rounded px-1.5 py-0.5 ${
                        active
                          ? "bg-emerald-600 text-white font-bold"
                          : "bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-400"
                      }`}
                    >
                      {idx + 1}.{lvl}
                    </span>
                  );
                })}
              </div>
            )}

            {/* Lightweight [SIMULATED ESTIMATE] Impact Estimator */}
            <div className="rounded-lg border border-dashed border-amber-400/70 dark:border-amber-700/70 bg-white dark:bg-slate-900 p-3 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold text-slate-800 dark:text-slate-200">
                  Pre-Approval Remediation Impact Forecast
                </span>
                <ProvenanceBadge origin={plan.impact_estimate.origin_badge} size="xs" isEstimate />
              </div>
              <div className="grid grid-cols-3 gap-2 font-mono text-xs">
                <div>
                  <span className="text-[10px] text-slate-500 dark:text-slate-400 block">Recoverable Tx / 5m</span>
                  <strong className="text-emerald-700 dark:text-emerald-400">
                    +{plan.impact_estimate.estimated_recoverable_transactions.toLocaleString()}
                  </strong>
                </div>
                <div>
                  <span className="text-[10px] text-slate-500 dark:text-slate-400 block">P99 Latency Delta</span>
                  <strong className="text-slate-900 dark:text-slate-100">
                    {plan.impact_estimate.expected_latency_delta_ms} ms
                  </strong>
                </div>
                <div>
                  <span className="text-[10px] text-slate-500 dark:text-slate-400 block">Est. Error Rate Cut</span>
                  <strong className="text-slate-900 dark:text-slate-100">
                    {plan.impact_estimate.expected_error_budget_recovery_pct}%
                  </strong>
                </div>
              </div>
              <div className="text-[10px] text-amber-800 dark:text-amber-300">
                Simulated estimate only — strictly separated from [MEASURED] telemetry.
              </div>
            </div>

            {/* Approval Buttons */}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void decidePlan("approve")}
                className="flex items-center gap-1 rounded bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                Approve Plan
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void decidePlan("reject")}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
              >
                Reject
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void decidePlan("escalate")}
                className="rounded border border-rose-300 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/60 px-3 py-1.5 text-xs font-semibold text-rose-800 dark:text-rose-200 hover:bg-rose-100 dark:hover:bg-rose-900/60 disabled:opacity-50"
              >
                Escalate
              </button>
            </div>
          </div>
        )}

        {/* Execute & Idempotency Replay Controls */}
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
              Idempotent Saga Execution (§12 Step 1–5 Validation Order)
            </span>
            {dryRun && (
              <span className="rounded bg-sky-500/15 border border-sky-500/40 px-2 py-0.5 font-mono text-[10px] font-bold text-sky-700 dark:text-sky-300">
                DRY-RUN PREVIEW MODE (NON-MUTATING)
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={idempotencyKey}
              onChange={(e) => {
                setIdempotencyKey(e.target.value);
                if (keyError) setKeyError(null);
              }}
              aria-label="Idempotency Key"
              className="flex-1 min-w-44 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-900 dark:text-slate-100"
            />
            <label className="flex items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
              <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
              dry_run
            </label>
            <button
              type="button"
              disabled={busy}
              onClick={() => void executeAction()}
              className="flex items-center gap-1 rounded bg-slate-900 dark:bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 dark:hover:bg-emerald-500 disabled:opacity-50"
            >
              <Play className="h-3 w-3" aria-hidden="true" />
              {dryRun ? "Preview Dry-Run" : "Execute Action"}
            </button>
            {lastSaga && !Boolean(lastSaga.dry_run) && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void executeAction(false)}
                title="Re-send identical idempotency_key to verify §12 Step 3 duplicate suppression"
                className="flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5 font-mono text-[11px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <Repeat className="h-3 w-3" aria-hidden="true" />
                Test Idempotent Replay
              </button>
            )}
          </div>
          {keyError && (
            <div role="alert" className="text-xs font-medium text-rose-600 dark:text-rose-400">
              {keyError}
            </div>
          )}
          {lastSaga && (
            <div
              role="status"
              className={`space-y-3 rounded-xl border p-4 ${
                lastSaga.succeeded === false
                  ? "border-rose-300 bg-rose-50 text-rose-950 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-100"
                  : "border-emerald-300 bg-emerald-50 text-emerald-950 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-100"
              }`}
            >
              <div className="flex items-start gap-3">
                <GitPullRequest className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
                <div>
                  <div className="text-base font-bold">
                    {lastSaga.dry_run
                      ? "Preview complete"
                      : lastReplayFlag
                        ? "Duplicate request safely ignored"
                        : lastSaga.succeeded === false
                          ? "Repair action did not complete"
                          : "Repair action completed"}
                  </div>
                  <p className="mt-1 text-sm leading-6">
                    {lastSaga.dry_run
                      ? "No changes were made. Review the proposed action before running it."
                      : lastReplayFlag
                        ? "This request matched an earlier action, so it was not run twice."
                        : lastSaga.succeeded === false
                          ? "The system stopped before confirming a successful repair. Check the technical details."
                          : `The action response was received. Current incident status: ${incident.status.replaceAll("_", " ").toLowerCase()}.`}
                  </p>
                </div>
              </div>
              <details className="rounded-lg border border-current/20 bg-white/70 px-4 py-3 text-sm dark:bg-slate-950/40">
                <summary className="cursor-pointer font-semibold">View technical response details</summary>
                <pre className="mt-3 max-h-80 overflow-auto whitespace-pre-wrap break-words border-t border-current/20 pt-3 font-mono text-sm leading-6">
                  {JSON.stringify(lastSaga, null, 2)}
                </pre>
              </details>
            </div>
          )}
        </div>

        {/* Split Recovery Verification & Closure */}
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-3 space-y-2.5">
          <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
            Split Recovery Verification (R12) &amp; Explicit Human Closure Gate (R6)
          </div>
          <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700 dark:text-slate-300">
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" checked={causeRemoved} onChange={(e) => setCauseRemoved(e.target.checked)} />
              Cause Removed (commit/config reverted)
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" checked={symptomResolved} onChange={(e) => setSymptomResolved(e.target.checked)} />
              Symptom Resolved (user-visible SLI normal — uncheck to test Scenario M retry storm)
            </label>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void verifyRecovery()}
              className="rounded bg-teal-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-500 disabled:opacity-50"
            >
              Verify Recovery
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void closeIncident()}
              className="rounded border border-emerald-600 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-semibold text-emerald-800 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/50 disabled:opacity-50"
            >
              Close Incident (Human Gate)
            </button>
            {incident.status === "RESOLVED" && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void reopenIncident()}
                className="rounded border border-amber-400 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 px-3 py-1.5 text-xs font-semibold text-amber-900 dark:text-amber-200 hover:bg-amber-100"
              >
                Reopen Incident
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Auditable Event Timeline */}
      <section id="section-audit" className="scroll-mt-20 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
            <History className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            Immutable Event-Sourced Audit Timeline ({events.length})
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void togglePirPreview()}
              className="rounded border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2.5 py-1 font-mono text-[11px] font-semibold text-slate-800 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {pirPreview !== null ? "Hide PIR" : "Preview PIR"}
            </button>
            <a
              href={`/api/v1/incidents/${incident.id}/pir?format=markdown`}
              download={`${incident.id}-pir.md`}
              className="rounded border border-emerald-600 bg-emerald-50 dark:bg-emerald-950/60 px-2.5 py-1 font-mono text-[11px] font-semibold text-emerald-900 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/60"
            >
              Download PIR (.md)
            </a>
          </div>
        </div>
        {pirPreview !== null && (
          <pre className="max-h-64 overflow-y-auto rounded-lg border border-emerald-300 dark:border-emerald-800 bg-slate-950 p-3 font-mono text-[11px] text-emerald-100 whitespace-pre-wrap">
            {pirPreview}
          </pre>
        )}
        <div className="max-h-64 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 text-xs">
          {events.map((ev) => (
            <div key={ev.event_id} className="py-2 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1 wrap-anywhere">
                <span className="font-mono text-[11px] font-bold text-emerald-800 dark:text-emerald-400">
                  {ev.event_type}
                </span>
                <span className="ml-2 text-slate-700 dark:text-slate-300">{ev.note}</span>
              </div>
              <div className="shrink-0 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                {ev.actor} · {formatBstTime(ev.timestamp)}
              </div>
            </div>
          ))}
          {events.length === 0 && (
            <div className="text-slate-500 py-2">No audit events recorded yet.</div>
          )}
        </div>
      </section>
    </div>
  );
}
