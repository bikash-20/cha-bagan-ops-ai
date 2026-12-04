"use client";

import React, { useEffect, useState } from "react";
import { Check, GitPullRequest, History, Play, Shield, ShieldBan, Wrench } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { AuditEvent, IncidentRecord, PlanRecord } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { useOps } from "@/components/OpsContext";

export function RemediationAndAuditPanel({
  incident,
  onUpdated,
}: {
  incident: IncidentRecord;
  onUpdated: (inc: IncidentRecord) => Promise<void>;
}) {
  const { token, activeAdapters, refreshAll, setBanner } = useOps();
  const [execMode, setExecMode] = useState<string>("git_pr");
  const [plan, setPlan] = useState<PlanRecord | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState(`rem-${incident.id.toLowerCase()}-1`);
  const [dryRun, setDryRun] = useState(false);
  const [lastSaga, setLastSaga] = useState<Record<string, unknown> | null>(null);
  const [lastReplayFlag, setLastReplayFlag] = useState<boolean | null>(null);
  const [causeRemoved, setCauseRemoved] = useState(true);
  const [symptomResolved, setSymptomResolved] = useState(true);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [pirPreview, setPirPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadHistory = React.useCallback(async () => {
    try {
      const h = await apiFetch<{ events: AuditEvent[] }>(`/api/v1/history/${incident.id}`);
      setEvents(h.events);
    } catch {
      // Ignore if not yet present
    }
  }, [incident.id]);

  useEffect(() => {
    let active = true;
    async function fetchInitial() {
      try {
        const h = await apiFetch<{ events: AuditEvent[] }>(`/api/v1/history/${incident.id}`);
        if (active) setEvents(h.events);
      } catch {
        // Ignore if not yet present
      }
    }
    void fetchInitial();
    return () => {
      active = false;
    };
  }, [incident.id]);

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
      setBanner("info", `Switched active Remediation adapter -> ${nextMode}`);
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Adapter swap failed";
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
      await loadHistory();
      setBanner("info", `Plan ${res.plan.id} created (${res.plan.execution_mode}) — approval: ${res.plan.approval_state}`);
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Plan creation failed";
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
      await loadHistory();
      setBanner(
        "success",
        res.duplicate_approval ? "Duplicate approval suppressed safely" : `Plan ${plan.id} -> ${res.plan.approval_state}`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Approval failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  async function executeAction() {
    const activePlanId = plan?.id ?? incident.latest_plan_id;
    if (!activePlanId) {
      setBanner("error", "Create a remediation plan first before executing an action.");
      return;
    }
    setBusy(true);
    try {
      const actionName =
        execMode === "git_pr"
          ? "open_revert_pr"
          : String((plan?.chosen_action?.action as string) ?? "roll_back");
      const targetName =
        String((plan?.chosen_action?.target as string) ?? "") ||
        (incident.attributed_cause
          ? `${incident.attributed_cause.object_kind}/${incident.attributed_cause.object_name}`
          : `Service/${incident.service_id}`);

      const res = await apiFetch<{ replayed: boolean; incident: IncidentRecord; saga: Record<string, unknown> }>(
        `/api/v1/incidents/${incident.id}/actions`,
        {
          method: "POST",
          token,
          body: JSON.stringify({
            plan_id: activePlanId,
            action_id: `ACT-${incident.id}`,
            action: actionName,
            target: targetName,
            idempotency_key: idempotencyKey,
            dry_run: dryRun,
          }),
        },
      );
      setLastReplayFlag(res.replayed);
      setLastSaga(res.saga);
      await onUpdated(res.incident);
      await loadHistory();
      setBanner(
        res.saga?.succeeded === false ? "error" : "success",
        res.replayed
          ? `Idempotent Replay Returned Existing Outcome (key: ${idempotencyKey})`
          : `Action executed — incident is now ${res.incident.status}`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Execution refused";
      await loadHistory();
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
      await loadHistory();
      setBanner(res.verified ? "success" : "info", res.note);
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Verification failed";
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
      await loadHistory();
      setBanner("success", `Incident ${incident.id} closed (RESOLVED)`);
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Closure failed";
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
      await loadHistory();
      setBanner("info", `Incident ${incident.id} reopened to ATTRIBUTING`);
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Reopen failed";
      setBanner("error", msg);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-emerald-700" />
            <h2 className="text-sm font-bold text-slate-900">Safety Chain, Approval & GitOps Saga</h2>
          </div>

          <div className="flex items-center gap-1.5 text-[11px]">
            <span className="font-mono text-slate-500">Adapter: {activeAdapters.remediation ?? "simulated"}</span>
            <button
              type="button"
              onClick={() => void swapRemediationAdapter("simulated")}
              className={`rounded border px-2 py-0.5 font-mono ${
                activeAdapters.remediation === "simulated" ? "border-emerald-700 bg-emerald-50 text-emerald-900 font-bold" : "border-slate-300"
              }`}
            >
              simulated
            </button>
            <button
              type="button"
              onClick={() => void swapRemediationAdapter("git_pr")}
              className={`rounded border px-2 py-0.5 font-mono ${
                activeAdapters.remediation === "git_pr" ? "border-emerald-700 bg-emerald-50 text-emerald-900 font-bold" : "border-slate-300"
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
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-mono"
          >
            <option value="git_pr">git_pr (GitOps PR Saga)</option>
            <option value="simulated">simulated (Cluster Adapter)</option>
            <option value="out_of_band">out_of_band (Test Controller Contention)</option>
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={() => void proposePlan()}
            className="flex items-center gap-1.5 rounded-md bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
          >
            <Wrench className="h-3.5 w-3.5" />
            Propose Remediation Plan
          </button>
        </div>

        {plan && (
          <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="font-mono font-bold text-slate-900">
                {plan.id} · {plan.ladder_level} ({plan.execution_mode})
              </div>
              <span className="rounded bg-white border border-slate-300 px-2 py-0.5 font-mono text-[11px] font-semibold">
                Approval: {plan.approval_state}
              </span>
            </div>

            {plan.blocking_guard && (
              <div className="rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-950 flex items-center gap-1.5">
                <ShieldBan className="h-4 w-4 text-amber-700 shrink-0" />
                <span>
                  <strong>{plan.blocking_guard}:</strong> {plan.blocking_reason}
                </span>
              </div>
            )}

            {/* 8 Safety Guard Checks */}
            <div className="flex flex-wrap gap-1.5">
              {plan.safety_chain.map((g) => (
                <span
                  key={g.guard_name}
                  title={g.reason}
                  className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                    g.passed ? "bg-emerald-100 text-emerald-900" : "bg-rose-100 text-rose-900"
                  }`}
                >
                  {g.passed ? "PASS" : "HOLD"} · {g.guard_name}
                </span>
              ))}
            </div>

            {/* Lightweight [SIMULATED] Impact Estimator */}
            <div className="rounded-lg border border-amber-200 bg-white p-2.5 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold text-slate-800">Pre-Approval Impact Simulator Estimate</span>
                <ProvenanceBadge origin={plan.impact_estimate.origin_badge} size="xs" />
              </div>
              <div className="grid grid-cols-3 gap-2 font-mono text-xs">
                <div>
                  <span className="text-[10px] text-slate-500 block">Recoverable Tx/5m</span>
                  <strong className="text-emerald-800">{plan.impact_estimate.estimated_recoverable_transactions}</strong>
                </div>
                <div>
                  <span className="text-[10px] text-slate-500 block">Latency Delta</span>
                  <strong>{plan.impact_estimate.expected_latency_delta_ms} ms</strong>
                </div>
                <div>
                  <span className="text-[10px] text-slate-500 block">Est. Budget Saved</span>
                  <strong>{plan.impact_estimate.expected_error_budget_recovery_pct}%</strong>
                </div>
              </div>
              <div className="text-[10px] text-amber-900">
                Simulated estimate only — distinct from measured telemetry and not a guaranteed outcome.
              </div>
            </div>

            {/* Approval Buttons */}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void decidePlan("approve")}
                className="flex items-center gap-1 rounded bg-emerald-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" />
                Approve
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void decidePlan("reject")}
                className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
              >
                Reject
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void decidePlan("escalate")}
                className="rounded border border-rose-300 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 disabled:opacity-50"
              >
                Escalate
              </button>
            </div>
          </div>
        )}

        {/* Execute & Idempotency Replay Controls */}
        <div className="rounded-lg border border-slate-200 p-3 space-y-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={idempotencyKey}
              onChange={(e) => setIdempotencyKey(e.target.value)}
              aria-label="Idempotency Key"
              className="flex-1 min-w-40 rounded border border-slate-300 px-2.5 py-1 font-mono text-xs"
            />
            <label className="flex items-center gap-1 text-xs text-slate-700">
              <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
              dry_run
            </label>
            <button
              type="button"
              disabled={busy}
              onClick={() => void executeAction()}
              className="flex items-center gap-1 rounded bg-slate-900 px-3 py-1 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Play className="h-3 w-3" />
              Execute Action
            </button>
          </div>
          {lastSaga && (
            <div className="rounded border border-slate-200 bg-slate-50 p-2 font-mono text-[11px] space-y-1">
              <div className="flex items-center gap-1.5 font-bold">
                <GitPullRequest className="h-3.5 w-3.5 text-emerald-700" />
                Saga result · replayed={String(lastReplayFlag)}
              </div>
              <pre className="overflow-x-auto text-[10px] text-slate-700">{JSON.stringify(lastSaga, null, 2)}</pre>
            </div>
          )}
        </div>

        {/* Split Recovery Verification & Closure */}
        <div className="rounded-lg border border-slate-200 p-3 space-y-2.5">
          <div className="text-xs font-bold text-slate-800">Recovery Verification & Explicit Human Closure</div>
          <div className="flex flex-wrap items-center gap-4 text-xs">
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={causeRemoved} onChange={(e) => setCauseRemoved(e.target.checked)} />
              Cause Removed (commit/config reverted)
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={symptomResolved} onChange={(e) => setSymptomResolved(e.target.checked)} />
              Symptom Resolved (user-visible SLI normal)
            </label>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void verifyRecovery()}
              className="rounded border border-teal-700 bg-teal-700 px-3 py-1 text-xs font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
            >
              Verify Recovery
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void closeIncident()}
              className="rounded border border-emerald-700 bg-white px-3 py-1 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50"
            >
              Close Incident (Human Gate)
            </button>
            {incident.status === "RESOLVED" && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void reopenIncident()}
                className="rounded border border-amber-400 bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900 hover:bg-amber-100"
              >
                Reopen
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Auditable Event Timeline */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <History className="h-4 w-4 text-emerald-700" />
            Immutable Audit Timeline ({events.length})
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void togglePirPreview()}
              className="rounded border border-slate-300 bg-slate-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-slate-800 hover:bg-slate-100"
            >
              {pirPreview !== null ? "Hide PIR" : "Preview PIR"}
            </button>
            <a
              href={`/api/v1/incidents/${incident.id}/pir?format=markdown`}
              download={`${incident.id}-pir.md`}
              className="rounded border border-emerald-700 bg-emerald-50 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-900 hover:bg-emerald-100"
            >
              Download PIR (.md)
            </a>
            <span className="font-mono text-[11px] text-slate-500">Event-Sourced Log</span>
          </div>
        </div>
        {pirPreview !== null && (
          <pre className="max-h-60 overflow-y-auto rounded-lg border border-emerald-200 bg-slate-50 p-3 font-mono text-[11px] text-slate-800 whitespace-pre-wrap">
            {pirPreview}
          </pre>
        )}
        <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 text-xs">
          {events.map((ev) => (
            <div key={ev.event_id} className="py-2 flex items-start justify-between gap-3">
              <div>
                <span className="font-mono text-[11px] font-bold text-emerald-900">{ev.event_type}</span>
                <span className="ml-2 text-slate-600">{ev.note}</span>
              </div>
              <div className="shrink-0 font-mono text-[10px] text-slate-500">{ev.actor}</div>
            </div>
          ))}
          {events.length === 0 && <div className="text-slate-500 py-2">No audit events recorded yet.</div>}
        </div>
      </section>
    </div>
  );
}
