"use client";

import React, { useState } from "react";
import { AlertTriangle, ArrowDownRight, Check, Compass, Loader2, Play } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord, PlanRecord } from "@/lib/types";
import { useOps } from "@/components/OpsContext";

const STAGES = [
  { key: "collect", step: 1, label: "Gather facts", sub: "System + service data", targetId: "section-sli" },
  { key: "observe", step: 2, label: "Check impact", sub: "Customer-visible health", targetId: "section-sli" },
  { key: "correlate", step: 3, label: "Compare signals", sub: "Logs + metrics + traces", targetId: "section-evidence" },
  { key: "attribute", step: 4, label: "Find likely cause", sub: "Configuration history", targetId: "section-attribution" },
  { key: "decide", step: 5, label: "Safety check", sub: "Human approval gates", targetId: "section-remediation" },
  { key: "remediate", step: 6, label: "Apply repair", sub: "Review before execution", targetId: "section-remediation" },
  { key: "verify", step: 7, label: "Confirm recovery", sub: "Cause + customer health", targetId: "section-remediation" },
  { key: "close", step: 8, label: "Close & report", sub: "Human sign-off", targetId: "section-audit" },
];

function formatBst(iso: string | undefined): string {
  if (!iso) return "—";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const bstMs = dt.getTime() + 6 * 3600 * 1000;
  const bst = new Date(bstMs);
  return `${bst.toISOString().slice(11, 19)} BST`;
}

function resolveStageProgress(inc: IncidentRecord): {
  activeIdx: number;
  attention: boolean;
  guideTitle: string;
  guideDetail: string;
  jumpHref: string;
  jumpLabel: string;
} {
  const s = inc.status;
  if (s === "RESOLVED") {
    return {
      activeIdx: 8,
      attention: false,
      guideTitle: "Incident Resolved & Budget Recorded",
      guideDetail: "Export or preview the Post-Incident Review (PIR) markdown bundle for stakeholders.",
      jumpHref: "#section-audit",
      jumpLabel: "Jump to PIR & Audit Trail",
    };
  }
  if (s === "VERIFYING") {
    if (inc.recovery_verified) {
      return {
        activeIdx: 7,
        attention: false,
        guideTitle: "Recovery Verified — Ready for Human Closure",
        guideDetail: "Both cause removal and user-visible SLI recovery are verified. Click 'Close Incident (Human Gate)'.",
        jumpHref: "#section-remediation",
        jumpLabel: "Close Incident",
      };
    }
    return {
      activeIdx: 6,
      attention: false,
      guideTitle: "Step 7 · Verify Split Recovery (Cause + Symptom)",
      guideDetail: "Confirm both 'Cause Removed' and 'Symptom Resolved' before closing (catches Scenario M retry storms).",
      jumpHref: "#section-remediation",
      jumpLabel: "Verify Recovery",
    };
  }
  if (s === "EXECUTING") {
    return {
      activeIdx: 5,
      attention: false,
      guideTitle: "Step 6 · Plan Approved — Ready to Execute Saga",
      guideDetail: "Run 'Preview Dry-Run' first or click 'Execute Action' with an idempotency_key.",
      jumpHref: "#section-remediation",
      jumpLabel: "Execute Remediation",
    };
  }
  if (s === "AWAITING_APPROVAL" || s === "PLANNING") {
    return {
      activeIdx: 4,
      attention: false,
      guideTitle: "Step 5 · Human Safety Gate Hold",
      guideDetail: "Inspect the 8 Safety Guard checks and [SIMULATED ESTIMATE] impact forecast, then Approve, Reject, or Escalate.",
      jumpHref: "#section-remediation",
      jumpLabel: "Review & Approve Plan",
    };
  }
  if (s === "ESCALATED") {
    return {
      activeIdx: 5,
      attention: true,
      guideTitle: "Escalated Safely Without Looping",
      guideDetail: "Remediation or controller contention blocked execution. Switch adapter to 'git_pr' and propose a GitOps PR Saga.",
      jumpHref: "#section-remediation",
      jumpLabel: "Resolve via GitOps PR",
    };
  }
  if (s === "NEEDS_REVIEW") {
    return {
      activeIdx: 3,
      attention: true,
      guideTitle: "Honest Abstention — Operator Review Required",
      guideDetail: "Telemetry gaps or ambiguous history prevented safe auto-attribution. Inspect evidence gaps or provide an operator correction.",
      jumpHref: "#section-attribution",
      jumpLabel: "Inspect Attribution & Gaps",
    };
  }
  if (s === "ATTRIBUTED") {
    return {
      activeIdx: 4,
      attention: false,
      guideTitle: "Root Cause Attributed — Propose Safe Remediation Plan",
      guideDetail: "Causal object & field diff corroborated across signals. Confirm attribution or propose a GitOps PR plan.",
      jumpHref: "#section-remediation",
      jumpLabel: "Propose Plan",
    };
  }
  return {
    activeIdx: 2,
    attention: false,
    guideTitle: "Non-Paging Anomaly Observed (No Customer Burn)",
    guideDetail: "Canary or mesh rate-limit exclusions kept user-visible SLI within objective — no emergency page needed.",
    jumpHref: "#section-sli",
    jumpLabel: "Inspect SLI Exclusions",
  };
}

export function IncidentLifecycleStepper({
  incident,
  onUpdated,
}: {
  incident: IncidentRecord;
  onUpdated?: (updated: IncidentRecord) => Promise<void>;
}) {
  const { token, setBanner } = useOps();
  const [advancing, setAdvancing] = useState(false);
  const { activeIdx, attention, guideTitle, guideDetail, jumpHref, jumpLabel } =
    resolveStageProgress(incident);

  const quickCtaLabel = (() => {
    const s = incident.status;
    if (s === "ATTRIBUTED") return "1-Click: Propose GitOps PR Plan";
    if (s === "AWAITING_APPROVAL" && incident.latest_plan_id) return "1-Click: Human Approve Plan";
    if (s === "EXECUTING" && incident.latest_plan_id) return "1-Click: Execute PR Saga";
    if (s === "VERIFYING" && !incident.recovery_verified) return "1-Click: Verify Split Recovery";
    if (s === "VERIFYING" && incident.recovery_verified) return "1-Click: Close Incident";
    return null;
  })();

  async function runGuidedL1Step() {
    setAdvancing(true);
    try {
      const s = incident.status;
      if (s === "ATTRIBUTED") {
        const res = await apiFetch<{ incident: IncidentRecord; plan: PlanRecord }>(
          `/api/v1/incidents/${incident.id}/plans`,
          { method: "POST", token, body: JSON.stringify({ execution_mode: "git_pr" }) },
        );
        await onUpdated?.(res.incident);
        setBanner("info", `Guided Step: Proposed ${res.plan.id} (git_pr) → awaiting human approval`);
      } else if (s === "AWAITING_APPROVAL" && incident.latest_plan_id) {
        const res = await apiFetch<{ incident: IncidentRecord }>(
          `/api/v1/incidents/${incident.id}/approvals`,
          {
            method: "POST",
            token,
            body: JSON.stringify({
              plan_id: incident.latest_plan_id,
              decision: "approve",
              rationale: "Approved via Guided L1 Triage Bar",
            }),
          },
        );
        await onUpdated?.(res.incident);
        setBanner("success", `Guided Step: Approved ${incident.latest_plan_id} → ready to execute`);
      } else if (s === "EXECUTING" && incident.latest_plan_id) {
        const targetName = incident.attributed_cause
          ? `${incident.attributed_cause.object_kind}/${incident.attributed_cause.object_name}`
          : `Service/${incident.service_id}`;
        const res = await apiFetch<{ incident: IncidentRecord }>(
          `/api/v1/incidents/${incident.id}/actions`,
          {
            method: "POST",
            token,
            body: JSON.stringify({
              plan_id: incident.latest_plan_id,
              action_id: `ACT-GUIDE-${incident.id}`,
              action: "open_revert_pr",
              target: targetName,
              idempotency_key: `guide-idem-${incident.id.toLowerCase()}`,
              dry_run: false,
            }),
          },
        );
        await onUpdated?.(res.incident);
        setBanner("success", `Guided Step: Executed Saga → incident moved to ${res.incident.status}`);
      } else if (s === "VERIFYING" && !incident.recovery_verified) {
        const res = await apiFetch<{ incident: IncidentRecord; note: string }>(
          `/api/v1/incidents/${incident.id}/verification`,
          {
            method: "POST",
            token,
            body: JSON.stringify({ cause_removed: true, symptom_resolved: true }),
          },
        );
        await onUpdated?.(res.incident);
        setBanner("success", res.note);
      } else if (s === "VERIFYING" && incident.recovery_verified) {
        const res = await apiFetch<{ incident: IncidentRecord }>(
          `/api/v1/incidents/${incident.id}/closure`,
          {
            method: "POST",
            token,
            body: JSON.stringify({ summary: "Closed via Guided L1 Human Gate after verified recovery" }),
          },
        );
        await onUpdated?.(res.incident);
        setBanner("success", `Incident ${incident.id} closed (RESOLVED)`);
      }
    } catch (err) {
      const msg =
        err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Guided step failed";
      setBanner("error", msg);
    } finally {
      setAdvancing(false);
    }
  }

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-3.5 shadow-xs space-y-3">
      {/* Guided Next-Action Operator Callout */}
      <div
        className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border px-3 py-2 text-xs ${
          attention
            ? "border-rose-300 dark:border-rose-700/70 bg-rose-50/80 dark:bg-rose-950/40 text-rose-950 dark:text-rose-100"
            : "border-emerald-300 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/35 text-slate-900 dark:text-slate-100"
        }`}
      >
        <div className="flex items-start gap-2">
          <Compass
            className={`h-4 w-4 shrink-0 mt-0.5 ${
              attention ? "text-rose-600 dark:text-rose-400" : "text-emerald-600 dark:text-emerald-400"
            }`}
            aria-hidden="true"
          />
          <div>
            <span className="font-bold">{guideTitle}:</span>{" "}
            <span className="text-slate-700 dark:text-slate-300">{guideDetail}</span>
          </div>
        </div>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {quickCtaLabel && (
            <button
              type="button"
              disabled={advancing}
              onClick={() => void runGuidedL1Step()}
              className="inline-flex items-center gap-1 rounded-md bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 font-mono text-[11px] font-bold text-white disabled:opacity-50"
            >
              {advancing ? <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" /> : <Play className="h-3 w-3" aria-hidden="true" />}
              {quickCtaLabel}
            </button>
          )}
          <a
            href={jumpHref}
            className="inline-flex items-center gap-1 rounded-md border border-emerald-600/50 bg-white dark:bg-slate-900 px-2.5 py-1 font-mono text-[11px] font-semibold text-emerald-800 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-slate-800"
          >
            {jumpLabel}
            <ArrowDownRight className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono">
        <span className="font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400">
          8-Stage Bounded Incident Lifecycle (Click any stage to jump)
        </span>
        <div className="flex items-center gap-3 text-slate-500 dark:text-slate-400">
          <span>Opened: {formatBst(incident.created_at)}</span>
          <span>Updated: {formatBst(incident.updated_at)}</span>
          {incident.reopened_count > 0 && (
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-700 dark:text-amber-300 font-semibold">
              Reopened {incident.reopened_count}x
            </span>
          )}
        </div>
      </div>

      <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
        {STAGES.map((st, idx) => {
          const isDone = idx < activeIdx;
          const isCurrent = idx === activeIdx;
          const isAlert = isCurrent && attention;
          return (
            <li key={st.key}>
              <a
                href={`#${st.targetId}`}
                className={`block rounded-lg border px-2.5 py-2 transition-colors hover:border-emerald-500/70 ${
                  isDone
                    ? "border-emerald-300 dark:border-emerald-700/60 bg-emerald-50/70 dark:bg-emerald-950/40"
                    : isAlert
                      ? "border-rose-400 dark:border-rose-600 bg-rose-50 dark:bg-rose-950/50"
                      : isCurrent
                        ? "border-sky-400 dark:border-sky-500 bg-sky-50 dark:bg-sky-950/50"
                        : "border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/40 opacity-75"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-mono text-[10px] font-bold text-slate-500 dark:text-slate-400">
                    0{st.step}
                  </span>
                  {isDone ? (
                    <Check className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
                  ) : isAlert ? (
                    <AlertTriangle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" aria-hidden="true" />
                  ) : isCurrent ? (
                    <span className="h-2 w-2 rounded-full bg-sky-500 animate-pulse" aria-hidden="true" />
                  ) : null}
                </div>
                <div className="mt-0.5 text-xs font-bold text-slate-900 dark:text-slate-100 truncate">
                  {st.label}
                </div>
                <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400 truncate">
                  {st.sub}
                </div>
              </a>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
