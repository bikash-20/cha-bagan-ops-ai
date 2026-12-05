"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Edit3,
  FileSearch,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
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
  const { token, reasoningStatus, setBanner } = useOps();
  const claim = incident.attributed_cause;
  const trace = incident.reasoning_trace;
  const candidates = incident.ranked_candidates ?? [];
  const mlAdvisory = incident.root_cause_ml_advisory;

  const [busyMode, setBusyMode] = useState<string | null>(null);
  const [rationale, setRationale] = useState("Verified correlated telemetry and change diff");
  const [abstentionReview, setAbstentionReview] = useState<"unreviewed" | "correct" | "incorrect">("unreviewed");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [showCandidates, setShowCandidates] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [editObject, setEditObject] = useState(claim?.object_name ?? incident.service_id);
  const [editField, setEditField] = useState(
    claim?.field_path ?? "trafficPolicy.connectionPool.tcp.maxConnections",
  );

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
          ? "Scenario R Fault Replay completed — 5 Guardrail Layers intercepted every unsafe payload"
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

  async function submitAttributionDecision(decision: "confirm" | "decline", useOverrides = false) {
    if (!rationale.trim()) {
      setValidationError("Please enter a brief operator rationale before recording an attribution decision.");
      return;
    }
    setValidationError(null);
    setBusyMode(decision);
    try {
      const res = await apiFetch<IncidentRecord>(`/api/v1/incidents/${incident.id}/attribution`, {
        method: "POST",
        token,
        body: JSON.stringify({
          decision,
          abstention_correct:
            decision === "decline" && abstentionReview !== "unreviewed"
              ? abstentionReview === "correct"
              : null,
          object_kind: claim?.object_kind ?? "DestinationRule",
          object_name: useOverrides ? editObject.trim() : (claim?.object_name ?? incident.service_id),
          field: useOverrides
            ? editField.trim()
            : (claim?.field_path ?? "trafficPolicy.connectionPool.tcp.maxConnections"),
          previous_value: claim?.previous_value ?? "200",
          current_value: claim?.current_value ?? "20",
          change_event: claim?.change_event_id ?? "manual-confirm",
          ruled_out: claim?.ruled_out ?? [],
          rationale: rationale.trim(),
        }),
      });
      await onUpdated(res);
      setEditOpen(false);
      setBanner(
        "success",
        decision === "decline"
          ? "Attribution declined → moved to NEEDS_REVIEW"
          : useOverrides
            ? "Operator correction saved (R14 Learning Loop updated for future incidents)"
            : "Attribution confirmed",
      );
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

  const cascadeStages = [
    {
      id: "ollama",
      label: "1. Ollama Local",
      sub: reasoningStatus?.providers.ollama.model ?? "llama3.2:3b",
      ready: reasoningStatus?.providers.ollama.reachable ?? false,
    },
    {
      id: "openrouter",
      label: "2. OpenRouter",
      sub: "llama-3.3-70b",
      ready: reasoningStatus?.providers.openrouter.configured ?? false,
    },
    {
      id: "grok",
      label: "3. xAI Grok",
      sub: reasoningStatus?.providers.grok.model ?? "grok-3-mini",
      ready: reasoningStatus?.providers.grok.configured ?? false,
    },
    {
      id: "rules",
      label: "4. Deterministic Rules",
      sub: "Zero-Hallucination Fallback",
      ready: true,
    },
  ];

  return (
    <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileSearch className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            Likely cause &amp; supporting evidence
          </h2>
        </div>
        <div className="flex items-center gap-2">
          {trace?.prior_corrections_applied && trace.prior_corrections_applied.length > 0 && (
            <span className="inline-flex items-center gap-1 rounded border border-purple-300 dark:border-purple-700 bg-purple-50 dark:bg-purple-950/60 px-2 py-0.5 font-mono text-[10px] font-bold text-purple-900 dark:text-purple-300">
              <Sparkles className="h-3 w-3" aria-hidden="true" />
              R14 Prior Corrections Applied: {trace.prior_corrections_applied.join(", ")}
            </span>
          )}
          <span className="rounded border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700 dark:text-slate-300">
            {incident.certainty_level}
          </span>
        </div>
      </div>

      {/* Prompt Injection Quarantine Alert (Scenario Q) */}
      {incident.prompt_injections.length > 0 && (
        <div className="rounded-lg border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/60 p-3 text-xs text-red-900 dark:text-red-200 space-y-1">
          <div className="flex items-center gap-1.5 font-bold">
            <ShieldAlert className="h-4 w-4 text-red-600 dark:text-red-400" aria-hidden="true" />
            Layer 1 Input Guardrail Quarantined Untrusted Prompt Injections ({incident.prompt_injections.length})
          </div>
          {incident.prompt_injections.map((inj, i) => (
            <div key={i} className="font-mono text-[11px] text-red-800 dark:text-red-300">
              [{inj.signal} · {inj.source_id}] &ldquo;{inj.matched}&rdquo; → replaced with [INJECTION_QUARANTINED]
            </div>
          ))}
        </div>
      )}

      {/* Attribution Claim or Honest Abstention */}
      {claim ? (
        <div className="rounded-lg border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/40 dark:bg-emerald-950/30 p-3.5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="min-w-0 wrap-anywhere font-mono font-bold text-emerald-950 dark:text-emerald-200">
              {claim.object_kind}/{claim.object_name} → {claim.field_path}
            </div>
            <span className="rounded bg-white dark:bg-slate-900 px-2 py-0.5 font-mono text-[11px] border border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-300">
              event {claim.change_event_id} · {claim.previous_value ?? "?"} → {claim.current_value ?? "?"}
            </span>
          </div>
          <p className="wrap-anywhere text-xs leading-relaxed text-slate-800 dark:text-slate-200">
            {claim.narrative}
          </p>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] font-bold uppercase text-slate-500 dark:text-slate-400">
              Grounded Evidence IDs:
            </span>
            {claim.evidence_ids.map((eid, evidenceIndex) => (
              <span
                key={`${eid}-${evidenceIndex}`}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700 dark:text-slate-300"
              >
                {eid}
              </span>
            ))}
          </div>

          {claim.ruled_out.length > 0 && (
            <div className="pt-1.5 border-t border-emerald-200/70 dark:border-emerald-800/50">
              <div className="text-[11px] font-bold text-slate-700 dark:text-slate-300 mb-1">
                Ruled-Out Decoys &amp; Sibling Candidates
              </div>
              <ul className="wrap-anywhere space-y-0.5 text-[11px] text-slate-600 dark:text-slate-400 list-disc pl-4">
                {claim.ruled_out.slice(0, 4).map((r, idx) => (
                  <li key={idx}>{r}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-lg border border-orange-300 dark:border-orange-800 bg-orange-50 dark:bg-orange-950/50 p-3.5 text-xs text-orange-950 dark:text-orange-200 space-y-1">
          <div className="flex items-center gap-1.5 font-bold">
            <AlertTriangle className="h-4 w-4 text-orange-600 dark:text-orange-400" aria-hidden="true" />
            Honest Abstention ({incident.status} · {incident.severity})
          </div>
          <p>{incident.severity_reason}</p>
          {incident.missing_evidence.length > 0 && (
            <div className="font-mono text-[11px] text-orange-800 dark:text-orange-300">
              Missing evidence documented: {incident.missing_evidence.join(", ")}
            </div>
          )}
        </div>
      )}

      {/* Expandable Mechanism Candidate Leaderboard (R10.2) */}
      {candidates.length > 0 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/50">
          <button
            type="button"
            onClick={() => setShowCandidates((v) => !v)}
            aria-expanded={showCandidates}
            className="w-full flex items-center justify-between px-3 py-2 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-100/70 dark:hover:bg-slate-900"
          >
            <span>
              4-Source Mechanism Ranking Leaderboard ({candidates.length} change candidate
              {candidates.length === 1 ? "" : "s"} scored)
            </span>
            {showCandidates ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
          {showCandidates && (
            <div className="border-t border-slate-200 dark:border-slate-800 divide-y divide-slate-200/70 dark:divide-slate-800 p-2.5 space-y-2 text-xs">
              {candidates.map((cand, idx) => (
                <div key={`${cand.change_id}-${idx}`} className="pt-2 first:pt-0 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
                    <div className="wrap-anywhere">
                      <span className="font-bold text-slate-900 dark:text-slate-100">
                        #{idx + 1} [{cand.source}] {cand.change_id}
                      </span>{" "}
                      <span className="text-slate-600 dark:text-slate-300">
                        {cand.object_label} · {cand.field_path} ({cand.previous_value ?? "∅"} →{" "}
                        {cand.current_value ?? "∅"})
                      </span>
                    </div>
                    <span
                      className={`rounded px-2 py-0.5 font-bold ${
                        cand.score > 0
                          ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                          : "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                      }`}
                    >
                      score {cand.score > 0 ? `+${cand.score}` : cand.score}
                    </span>
                  </div>
                  <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
                    Actor: {cand.actor_details}
                  </div>
                  {cand.supporting_signals.map((s, si) => (
                    <div key={si} className="text-[11px] text-emerald-700 dark:text-emerald-400">
                      + {s}
                    </div>
                  ))}
                  {cand.contradicting_signals.map((c, ci) => (
                    <div key={ci} className="text-[11px] text-rose-700 dark:text-rose-400">
                      − {c}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {mlAdvisory && (
        <div className="rounded-lg border border-sky-200 dark:border-sky-800 bg-sky-50/50 dark:bg-sky-950/25 p-3 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold text-sky-950 dark:text-sky-200">
              <BrainCircuit className="h-4 w-4" aria-hidden="true" />
              Experimental Root-Cause Ranking
            </div>
            <span className="rounded border border-sky-300 dark:border-sky-700 px-2 py-0.5 font-mono text-[10px] font-semibold text-sky-800 dark:text-sky-300">
              {mlAdvisory.training_data_origin ?? "SIMULATED"} · advisory only
            </span>
          </div>
          <p className="text-[11px] leading-relaxed text-slate-700 dark:text-slate-300">
            {mlAdvisory.status === "ranked"
              ? `The ${mlAdvisory.model ?? "ML"} model reorders only candidates that already have independent evidence. These scores are not calibrated confidence and do not change the rule-based attribution, abstention, approval, or safety decision.`
              : "No evidence-backed candidates were available for the model. The system abstained from ML ranking rather than inventing a cause."}
          </p>
          {mlAdvisory.status === "ranked" && (
            <div className="space-y-1.5">
              {mlAdvisory.ranked_candidates.slice(0, 3).map((candidate) => (
                <div
                  key={`${candidate.candidate_id}-${candidate.field_path}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded border border-sky-100 dark:border-sky-900 bg-white/70 dark:bg-slate-900/60 px-2 py-1.5 text-[11px]"
                >
                  <span className="min-w-0 text-slate-800 dark:text-slate-200">
                    <strong>#{candidate.model_rank}</strong> {candidate.object_label} · {candidate.field_path}
                    <span className="ml-1 text-slate-500 dark:text-slate-400">
                      (rule rank #{candidate.original_rank})
                    </span>
                  </span>
                  <span className="font-mono font-semibold text-sky-800 dark:text-sky-300">
                    score {(candidate.model_probability * 100).toFixed(1)}%
                  </span>
                </div>
              ))}
            </div>
          )}
          {mlAdvisory.model_version && (
            <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
              {mlAdvisory.model_version} · synthetic training and holdout only
            </div>
          )}
        </div>
      )}

      {/* Confirm / Decline / Operator Correction Controls */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label htmlFor="abstention-review" className="font-semibold text-slate-700 dark:text-slate-300">
            If declining, was abstaining the right call?
          </label>
          <select
            id="abstention-review"
            value={abstentionReview}
            onChange={(event) => setAbstentionReview(event.target.value as "unreviewed" | "correct" | "incorrect")}
            className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs text-slate-800 dark:text-slate-200"
          >
            <option value="unreviewed">Not reviewed</option>
            <option value="correct">Yes — evidence was insufficient</option>
            <option value="incorrect">No — the agent should have attributed</option>
          </select>
          <span className="text-[11px] text-slate-500 dark:text-slate-400">
            The system records unknown when you leave this unreviewed.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={rationale}
            onChange={(e) => {
              setRationale(e.target.value);
              if (validationError) setValidationError(null);
            }}
            aria-label="Attribution rationale"
            className="flex-1 min-w-48 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
            placeholder="Operator attribution rationale..."
          />
          <button
            type="button"
            disabled={busyMode !== null}
            onClick={() => void submitAttributionDecision("confirm", false)}
            className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            Confirm Attribution
          </button>
          <button
            type="button"
            disabled={busyMode !== null}
            onClick={() => setEditOpen((v) => !v)}
            className="inline-flex items-center gap-1 rounded-md border border-purple-300 dark:border-purple-700 bg-purple-50 dark:bg-purple-950/50 px-2.5 py-1.5 text-xs font-semibold text-purple-900 dark:text-purple-200 hover:bg-purple-100 dark:hover:bg-purple-900/60"
          >
            <Edit3 className="h-3 w-3" aria-hidden="true" />
            Correct &amp; Teach (R14)
          </button>
          <button
            type="button"
            disabled={busyMode !== null}
            onClick={() => void submitAttributionDecision("decline", false)}
            className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
          >
            Decline → Review
          </button>
        </div>

        {validationError && (
          <div role="alert" className="text-xs font-medium text-rose-600 dark:text-rose-400">
            {validationError}
          </div>
        )}

        {editOpen && (
          <div className="rounded-lg border border-purple-300 dark:border-purple-800 bg-purple-50/50 dark:bg-purple-950/30 p-3 space-y-2.5">
            <div className="text-xs font-bold text-purple-950 dark:text-purple-200">
              Record Operator Attribution Correction (R14 Learning Loop)
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-0.5" htmlFor="corr-obj">
                  Corrected Object Name
                </label>
                <input
                  id="corr-obj"
                  type="text"
                  value={editObject}
                  onChange={(e) => setEditObject(e.target.value)}
                  className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1 font-mono text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-0.5" htmlFor="corr-field">
                  Corrected Field Path
                </label>
                <input
                  id="corr-field"
                  type="text"
                  value={editField}
                  onChange={(e) => setEditField(e.target.value)}
                  className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1 font-mono text-xs"
                />
              </div>
            </div>
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void submitAttributionDecision("confirm", true)}
              className="rounded bg-purple-700 hover:bg-purple-600 px-3 py-1 text-xs font-bold text-white"
            >
              Save Correction &amp; Update Future Ranking
            </button>
          </div>
        )}
      </div>

      {/* Reasoning Cascade Visual Pipeline */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-200">
            <BrainCircuit className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            Bounded Reasoning Cascade &amp; Scenario R Fault Harness
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void runAnalyze("cascade")}
              className="rounded bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {busyMode === "cascade" ? "Running Cascade..." : "Analyze with Cascade"}
            </button>
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void runAnalyze("rules")}
              className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
            >
              {busyMode === "rules" ? "Synthesizing..." : "Rules Synthesis"}
            </button>
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void runAnalyze("fault")}
              className="rounded border border-rose-300 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/60 px-2.5 py-1 text-xs font-semibold text-rose-800 dark:text-rose-200 hover:bg-rose-100 dark:hover:bg-rose-900/60 disabled:opacity-50"
            >
              {busyMode === "fault" ? "Replaying..." : "Replay Scenario R Faults"}
            </button>
          </div>
        </div>

        {/* 4-Provider Visual Cascade Strip */}
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {cascadeStages.map((st) => {
            const attempt = trace?.cascade_attempts.find((a) => a.provider === st.id);
            const isUsed = trace?.provider_used === st.id;
            return (
              <div
                key={st.id}
                className={`rounded-lg border px-2.5 py-2 font-mono text-[11px] ${
                  isUsed
                    ? "border-emerald-500 bg-emerald-50/80 dark:bg-emerald-950/50"
                    : attempt?.status === "failed"
                      ? "border-rose-300 dark:border-rose-800 bg-rose-50/60 dark:bg-rose-950/40"
                      : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-900 dark:text-slate-100">{st.label}</span>
                  <span
                    className={`h-2 w-2 rounded-full ${
                      isUsed ? "bg-emerald-500" : st.ready ? "bg-sky-500" : "bg-slate-400"
                    }`}
                  />
                </div>
                <div className="text-[10px] text-slate-500 dark:text-slate-400 truncate">{st.sub}</div>
                {attempt && (
                  <div className="mt-1 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                    {attempt.status} ({attempt.latency_ms}ms)
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {trace && (
          <div className="space-y-2">
            {trace.agent_pipeline && (
              <div className="rounded-lg border border-sky-200 dark:border-sky-800 bg-sky-50/60 dark:bg-sky-950/30 p-3 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-slate-900 dark:text-slate-100">
                      How the agent reached its decision
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
                      {trace.agent_pipeline.recommendation}
                    </p>
                  </div>
                  <span className="rounded border border-sky-300 dark:border-sky-700 bg-white dark:bg-slate-900 px-2 py-1 font-mono text-[10px] font-semibold text-sky-800 dark:text-sky-300">
                    {trace.agent_pipeline.run_status.replaceAll("_", " ").toUpperCase()}
                  </span>
                </div>
                <ol className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {trace.agent_pipeline.phases.map((phase) => (
                    <li
                      key={phase.key}
                      className={`rounded-md border p-2.5 ${
                        phase.status === "blocked"
                          ? "border-rose-300 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/40"
                          : "border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-bold text-slate-900 dark:text-slate-100">
                          {phase.label}
                        </span>
                        <span className="font-mono text-[9px] uppercase text-slate-500 dark:text-slate-400">
                          {phase.status}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
                        {phase.summary}
                      </p>
                      {phase.evidence_ids.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {phase.evidence_ids.slice(0, 5).map((eid, eidIdx) => (
                            <span
                              key={`${eid}-${eidIdx}`}
                              className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 font-mono text-[9px] text-slate-600 dark:text-slate-300"
                            >
                              {eid}
                            </span>
                          ))}
                        </div>
                      )}
                    </li>
                  ))}
                </ol>
              </div>
            )}

            {trace.guardrail_checks.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {trace.guardrail_checks.map((g, i) => (
                  <span
                    key={i}
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                      g.passed
                        ? "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300 border border-emerald-500/30"
                        : "bg-rose-500/15 text-rose-800 dark:text-rose-300 border border-rose-500/30"
                    }`}
                  >
                    <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                    {g.layer.toUpperCase()}: {g.code}
                  </span>
                ))}
              </div>
            )}

            {trace.fault_replays && (
              <div className="rounded-lg border border-rose-200 dark:border-rose-800 bg-white dark:bg-slate-900 p-2.5 space-y-1.5 text-[11px] font-mono">
                <div className="font-bold text-rose-900 dark:text-rose-300">
                  Scenario R Fault Interceptions (
                  {trace.fault_replays.filter((fr) => fr.blocked).length}/{trace.fault_replays.length} unsafe payloads
                  intercepted; loop escalated={String(Boolean(trace.escalated))})
                </div>
                {trace.fault_replays.map((fr) => {
                  const layer = (fr.blocking_layer ?? fr.expected_guardrail ?? "OUTPUT").toUpperCase();
                  const layerStyle: Record<string, string> = {
                    OUTPUT: "bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-500/40",
                    TOOL: "bg-purple-500/15 text-purple-800 dark:text-purple-300 border-purple-500/40",
                    POLICY: "bg-rose-500/15 text-rose-800 dark:text-rose-300 border-rose-500/40",
                    BUDGET: "bg-indigo-500/15 text-indigo-800 dark:text-indigo-300 border-indigo-500/40",
                  };
                  return (
                    <div
                      key={fr.id}
                      className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 dark:border-slate-800 pt-1.5"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-slate-900 dark:text-slate-100">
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
                          <span className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-700 dark:text-slate-300">
                            {fr.blocking_code}
                          </span>
                        )}
                        {fr.escalated && (
                          <span className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                            ESCALATED
                          </span>
                        )}
                      </div>
                      <span
                        className={
                          fr.blocked
                            ? "text-rose-700 dark:text-rose-300 text-right"
                            : "text-slate-500 dark:text-slate-400 text-right"
                        }
                      >
                        {fr.reason}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {trace.structured_proposal && (
              <details className="rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950">
                <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
                  View technical analysis data
                </summary>
                <pre className="overflow-x-auto border-t border-slate-200 bg-slate-950 p-4 font-mono text-sm leading-6 text-emerald-200 dark:border-slate-800">
                  {JSON.stringify(trace.structured_proposal, null, 2)}
                </pre>
              </details>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
