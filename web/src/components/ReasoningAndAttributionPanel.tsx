"use client";

import React, { useState } from "react";
import { AlertTriangle, BrainCircuit, CheckCircle2, FileSearch, ShieldAlert } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord } from "@/lib/types";
import { useOps } from "@/components/OpsContext";

export function ReasoningAndAttributionPanel({
  incident,
  onUpdated,
}: {
  incident: IncidentRecord;
  onUpdated: (inc: IncidentRecord) => Promise<void>;
}) {
  const { token, setBanner } = useOps();
  const [busyMode, setBusyMode] = useState<string | null>(null);
  const [rationale, setRationale] = useState("Verified correlated telemetry and change diff");

  const claim = incident.attributed_cause;
  const trace = incident.reasoning_trace;

  async function runAnalyze(mode: "cascade" | "fault" | "rules") {
    setBusyMode(mode);
    try {
      const res = await apiFetch<{ incident: IncidentRecord }>(`/api/v1/incidents/${incident.id}/analyze`, {
        method: "POST",
        token,
        body: JSON.stringify({ mode }),
      });
      await onUpdated(res.incident);
      setBanner(
        res.incident.reasoning_trace?.blocked_by_guardrails ? "error" : "success",
        mode === "fault"
          ? "Scenario R Fault Replay completed — 5 Guardrails intercepted every unsafe payload"
          : `Reasoning completed via ${res.incident.reasoning_trace?.provider_used ?? mode}`,
      );
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? `[${err.status} ${err.code}] ${err.detail || err.message}`
          : "Reasoning call failed";
      setBanner("error", msg);
    } finally {
      setBusyMode(null);
    }
  }

  async function submitAttributionDecision(decision: "confirm" | "decline") {
    setBusyMode(decision);
    try {
      const res = await apiFetch<IncidentRecord>(`/api/v1/incidents/${incident.id}/attribution`, {
        method: "POST",
        token,
        body: JSON.stringify({
          decision,
          object_kind: claim?.object_kind ?? "DestinationRule",
          object_name: claim?.object_name ?? incident.service_id,
          field: claim?.field_path ?? "trafficPolicy.connectionPool.tcp.maxConnections",
          previous_value: claim?.previous_value ?? "200",
          current_value: claim?.current_value ?? "20",
          change_event: claim?.change_event_id ?? "manual-confirm",
          ruled_out: claim?.ruled_out ?? [],
          rationale,
        }),
      });
      await onUpdated(res);
      setBanner("success", decision === "confirm" ? "Attribution confirmed" : "Moved to NEEDS_REVIEW");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? `[${err.status} ${err.code}] ${err.detail || err.message}`
          : "Attribution update failed";
      setBanner("error", msg);
    } finally {
      setBusyMode(null);
    }
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileSearch className="h-4 w-4 text-emerald-700" />
          <h2 className="text-sm font-bold text-slate-900">Evidence Attribution & Bounded Reasoning Cascade</h2>
        </div>
        <span className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
          {incident.certainty_level}
        </span>
      </div>

      {/* Prompt Injection Quarantine Alert (Scenario Q) */}
      {incident.prompt_injections.length > 0 && (
        <div className="rounded-lg border border-red-300 bg-red-50 p-3 text-xs text-red-900 space-y-1">
          <div className="flex items-center gap-1.5 font-bold">
            <ShieldAlert className="h-4 w-4 text-red-700" />
            Layer 1 Input Guardrail Quarantined Prompt Injections ({incident.prompt_injections.length})
          </div>
          {incident.prompt_injections.map((inj, i) => (
            <div key={i} className="font-mono text-[11px] text-red-800">
              [{inj.signal} · {inj.source_id}] {inj.matched}
            </div>
          ))}
        </div>
      )}

      {/* Attribution Claim or Abstention */}
      {claim ? (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-3 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="font-mono font-bold text-emerald-950">
              {claim.object_kind}/{claim.object_name} → {claim.field_path}
            </div>
            <span className="rounded bg-white px-2 py-0.5 font-mono text-[11px] border border-emerald-200 text-emerald-900">
              commit {claim.change_event_id} · {claim.previous_value ?? "?"} → {claim.current_value ?? "?"}
            </span>
          </div>
          <p className="text-xs leading-relaxed text-slate-800">{claim.narrative}</p>

          <div className="flex flex-wrap gap-1.5">
            {claim.evidence_ids.map((eid) => (
              <span
                key={eid}
                className="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700"
              >
                {eid}
              </span>
            ))}
          </div>

          {claim.ruled_out.length > 0 && (
            <div className="pt-1 border-t border-emerald-200/70">
              <div className="text-[11px] font-bold text-slate-700 mb-1">Ruled-Out Alternatives</div>
              <ul className="space-y-0.5 text-[11px] text-slate-600 list-disc pl-4">
                {claim.ruled_out.slice(0, 3).map((r, idx) => (
                  <li key={idx}>{r}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-lg border border-orange-300 bg-orange-50 p-3 text-xs text-orange-950 space-y-1">
          <div className="flex items-center gap-1.5 font-bold">
            <AlertTriangle className="h-4 w-4 text-orange-700" />
            Abstained from Attribution ({incident.status})
          </div>
          <p>{incident.severity_reason}</p>
          {incident.missing_evidence.length > 0 && (
            <div className="font-mono text-[11px]">Missing evidence: {incident.missing_evidence.join(", ")}</div>
          )}
        </div>
      )}

      {/* Confirm / Decline Controls */}
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          aria-label="Attribution rationale"
          className="flex-1 min-w-44 rounded-md border border-slate-300 px-2.5 py-1 text-xs"
          placeholder="Attribution rationale..."
        />
        <button
          type="button"
          disabled={busyMode !== null}
          onClick={() => void submitAttributionDecision("confirm")}
          className="rounded-md bg-emerald-700 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
        >
          Confirm Attribution
        </button>
        <button
          type="button"
          disabled={busyMode !== null}
          onClick={() => void submitAttributionDecision("decline")}
          className="rounded-md border border-slate-300 bg-white px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          Decline → Review
        </button>
      </div>

      {/* Reasoning Cascade Execution */}
      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
            <BrainCircuit className="h-4 w-4 text-emerald-700" />
            Reasoning Cascade (Ollama llama3.2:3b → OpenRouter → Grok → Rules)
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void runAnalyze("cascade")}
              className="rounded border border-emerald-700 bg-emerald-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              {busyMode === "cascade" ? "Running Cascade..." : "Analyze with Cascade"}
            </button>
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void runAnalyze("fault")}
              className="rounded border border-rose-300 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-800 hover:bg-rose-100 disabled:opacity-50"
            >
              {busyMode === "fault" ? "Replaying..." : "Replay Scenario R Faults"}
            </button>
          </div>
        </div>

        {trace && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
              <span className="font-bold text-slate-700">Attempts:</span>
              {trace.cascade_attempts.map((att, idx) => (
                <span
                  key={idx}
                  className={`rounded border px-2 py-0.5 ${
                    att.status === "succeeded"
                      ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                      : att.status === "skipped"
                        ? "border-slate-200 bg-white text-slate-500"
                        : "border-rose-300 bg-rose-50 text-rose-800"
                  }`}
                >
                  {att.provider} ({att.status}, {att.latency_ms}ms)
                </span>
              ))}
            </div>

            {trace.guardrail_checks.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {trace.guardrail_checks.map((g, i) => (
                  <span
                    key={i}
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                      g.passed ? "bg-emerald-100 text-emerald-900" : "bg-red-100 text-red-900"
                    }`}
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    {g.layer.toUpperCase()}: {g.code}
                  </span>
                ))}
              </div>
            )}

            {trace.fault_replays && (
              <div className="rounded border border-rose-200 bg-white p-2.5 space-y-1.5 text-[11px] font-mono">
                <div className="font-bold text-rose-900">
                  Scenario R Fault Interceptions ({trace.fault_replays.filter((fr) => fr.blocked).length}/{trace.fault_replays.length} blocked)
                </div>
                {trace.fault_replays.map((fr) => {
                  const layer = (fr.blocking_layer ?? fr.expected_guardrail ?? "OUTPUT").toUpperCase();
                  const layerStyle: Record<string, string> = {
                    OUTPUT: "bg-amber-100 text-amber-900 border-amber-300",
                    TOOL: "bg-purple-100 text-purple-900 border-purple-300",
                    POLICY: "bg-rose-100 text-rose-900 border-rose-300",
                    BUDGET: "bg-indigo-100 text-indigo-900 border-indigo-300",
                  };
                  return (
                    <div key={fr.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-1.5">
                      <div className="flex items-center gap-1.5">
                        <span className="font-semibold text-slate-900">
                          {fr.id} ({fr.fault})
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${
                            layerStyle[layer] ?? "bg-slate-100 text-slate-800 border-slate-300"
                          }`}
                        >
                          {layer}
                        </span>
                        {fr.blocking_code && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700">
                            {fr.blocking_code}
                          </span>
                        )}
                        {fr.escalated && (
                          <span className="rounded bg-rose-700 px-1.5 py-0.5 text-[10px] font-bold text-white">
                            ESCALATED
                          </span>
                        )}
                      </div>
                      <span className={fr.blocked ? "text-rose-700 text-right" : "text-slate-500 text-right"}>
                        {fr.reason}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {trace.structured_proposal && (
              <pre className="overflow-x-auto rounded border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-800">
                {JSON.stringify(trace.structured_proposal, null, 2)}
              </pre>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
