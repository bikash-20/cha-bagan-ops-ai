"use client";

import React, { useState } from "react";
import { AlertCircle, Check, Copy, GitCommit, Layers, Loader2, Terminal } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord, ObservationBundle, RevisionRecord } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";

export function EvidenceExplorerPanel({ incident }: { incident: IncidentRecord }) {
  const [tab, setTab] = useState<"correlated" | "revisions" | "raw">("correlated");
  const [obs, setObs] = useState<ObservationBundle | null>(null);
  const [revisions, setRevisions] = useState<RevisionRecord[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const corr = incident.correlation;

  async function ensureLoaded(nextTab: "correlated" | "revisions" | "raw") {
    setTab(nextTab);
    setLoadError(null);
    if (nextTab === "revisions" && revisions === null) {
      setLoading(true);
      try {
        const res = await apiFetch<{ revisions: RevisionRecord[] }>(
          `/api/v1/revisions?dataset_id=${encodeURIComponent(incident.dataset_id)}`,
        );
        setRevisions(res.revisions);
      } catch (err) {
        setLoadError(err instanceof ApiError ? err.message : "Failed to load change revisions");
      } finally {
        setLoading(false);
      }
    } else if (nextTab === "raw" && obs === null) {
      setLoading(true);
      try {
        const res = await apiFetch<ObservationBundle>(
          `/api/v1/observations?dataset_id=${encodeURIComponent(incident.dataset_id)}&service_id=${encodeURIComponent(incident.service_id)}&limit=40`,
        );
        setObs(res);
      } catch (err) {
        setLoadError(err instanceof ApiError ? err.message : "Failed to load raw telemetry observations");
      } finally {
        setLoading(false);
      }
    }
  }

  function copyQuery(key: string, text: string) {
    void navigator.clipboard?.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1500);
  }

  const pipelineFaults = corr.pipeline_faults_detected ?? [];
  const orphanSpans = corr.orphan_client_spans ?? [];
  const queries = corr.queries_executed ?? obs?.queries_executed ?? {};

  return (
    <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            Multi-Signal Telemetry Correlation &amp; 4-Source Change Workbench
          </h2>
        </div>

        <div className="flex items-center gap-1 rounded-lg bg-slate-100 dark:bg-slate-950 p-1 border border-slate-200 dark:border-slate-800">
          {(
            [
              { id: "correlated", label: `Evidence (${corr.evidence_items.length})` },
              { id: "revisions", label: "4-Source Revisions" },
              { id: "raw", label: "Trace Spans & Logs" },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => void ensureLoaded(t.id)}
              className={`rounded px-2.5 py-1 text-xs font-semibold transition-colors ${
                tab === t.id
                  ? "bg-white dark:bg-emerald-600 text-emerald-800 dark:text-white shadow-xs"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* Signal & Pipeline Diagnostics Strip */}
      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
        <span className="rounded border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-0.5 text-slate-700 dark:text-slate-300">
          Joined Traces: <strong>{corr.joined_traces ?? 0}</strong>
        </span>
        {orphanSpans.length > 0 && (
          <span className="rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/50 px-2 py-0.5 text-amber-900 dark:text-amber-300">
            Orphan CLIENT Spans: <strong>{orphanSpans.length}</strong> (Caller Sidecar Rejection Proof)
          </span>
        )}
        {Object.entries(corr.response_flag_counts).map(([flag, cnt]) => (
          <span
            key={flag}
            className="rounded border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/50 px-2 py-0.5 text-rose-800 dark:text-rose-300 font-semibold"
          >
            Flag {flag}: {cnt}
          </span>
        ))}
        {Object.entries(corr.reporter_breakdown ?? {}).map(([rep, cnt]) => (
          <span
            key={rep}
            className="rounded border border-sky-300 dark:border-sky-800 bg-sky-50 dark:bg-sky-950/50 px-2 py-0.5 text-sky-800 dark:text-sky-300"
          >
            reporter={rep}: {cnt}
          </span>
        ))}
        {pipelineFaults.map((pf) => (
          <span
            key={pf}
            className="rounded border border-purple-300 dark:border-purple-700 bg-purple-50 dark:bg-purple-950/60 px-2 py-0.5 text-purple-900 dark:text-purple-300 font-semibold"
          >
            R7 Pipeline Fault: {pf}
          </span>
        ))}
      </div>

      {loading && (
        <div className="space-y-2 py-4">
          <div className="flex items-center gap-2 text-xs font-mono text-slate-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            Querying driven telemetry ports...
          </div>
          <div className="h-8 rounded bg-slate-100 dark:bg-slate-800 animate-pulse" />
          <div className="h-8 rounded bg-slate-100 dark:bg-slate-800 animate-pulse" />
        </div>
      )}

      {loadError && (
        <div className="rounded-lg border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/50 p-3 text-xs text-rose-900 dark:text-rose-200 flex items-center justify-between">
          <span className="flex items-center gap-1.5">
            <AlertCircle className="h-4 w-4" aria-hidden="true" />
            {loadError}
          </span>
          <button
            type="button"
            onClick={() => void ensureLoaded(tab)}
            className="rounded border border-rose-500 px-2 py-0.5 font-mono text-[11px] font-bold"
          >
            Retry
          </button>
        </div>
      )}

      {!loading && tab === "correlated" && (
        <div className="space-y-3">
          <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 rounded-lg border border-slate-200 dark:border-slate-800">
            {corr.evidence_items.map((ev, idx) => {
              const sig = (ev.signal_type ?? ev.kind ?? "signal").toUpperCase();
              const badgeColor =
                sig === "METRIC"
                  ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30"
                  : sig === "TRACE"
                    ? "bg-purple-500/15 text-purple-700 dark:text-purple-300 border-purple-500/30"
                    : "bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-500/30";
              return (
                <div key={`${ev.id}-${idx}`} className="p-2.5 text-xs flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-0.5 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold ${badgeColor}`}>
                        {sig}
                      </span>
                      <span className="font-mono text-[11px] font-bold text-slate-900 dark:text-slate-100">
                        {ev.id}
                      </span>
                      {ev.trace_id && (
                        <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
                          trace={ev.trace_id}
                        </span>
                      )}
                    </div>
                    <div className="text-slate-700 dark:text-slate-300 break-words">{ev.summary}</div>
                  </div>
                  {ev.query_hint && (
                    <code className="max-w-xs truncate rounded bg-slate-100 dark:bg-slate-950 px-2 py-0.5 font-mono text-[10px] text-slate-600 dark:text-slate-400">
                      {ev.query_hint}
                    </code>
                  )}
                </div>
              );
            })}
            {corr.evidence_items.length === 0 && (
              <div className="p-4 text-center text-xs text-slate-500">
                No concrete error evidence signals recorded ({corr.evidence_gaps.join(", ") || "blind spot"}).
              </div>
            )}
          </div>

          {Object.keys(queries).length > 0 && (
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/70 p-2.5 space-y-1.5">
              <div className="flex items-center gap-1.5 font-mono text-[10px] font-bold uppercase text-slate-500 dark:text-slate-400">
                <Terminal className="h-3 w-3" aria-hidden="true" />
                Executed Driven-Port Telemetry Queries (R9)
              </div>
              {Object.entries(queries).map(([k, q]) => (
                <div key={k} className="flex items-center justify-between gap-2 font-mono text-[11px]">
                  <div className="min-w-0 truncate">
                    <span className="font-bold text-emerald-700 dark:text-emerald-400">{k}:</span>{" "}
                    <span className="text-slate-700 dark:text-slate-300">{q}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => copyQuery(k, q)}
                    aria-label={`Copy ${k} query`}
                    className="shrink-0 inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-800"
                  >
                    {copiedKey === k ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                    {copiedKey === k ? "Copied" : "Copy"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {!loading && tab === "revisions" && revisions && (
        <div className="space-y-2 max-h-64 overflow-y-auto">
          <div className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
            Sources searched: {incident.sources_searched.join(" · ")}
          </div>
          {revisions.map((rev) => (
            <div
              key={`${rev.id}-${rev.commit_sha ?? ""}`}
              className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-2.5 text-xs space-y-1"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]">
                <div className="flex flex-wrap items-center gap-1.5">
                  <GitCommit className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
                  <span className="rounded bg-slate-200 dark:bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold uppercase">
                    {rev.source}
                  </span>
                  <span className="font-bold text-slate-900 dark:text-slate-100">
                    {rev.commit_sha ?? rev.id}
                  </span>
                  {rev.object_name && (
                    <span className="text-emerald-700 dark:text-emerald-400">
                      {rev.object_kind ? `${rev.object_kind}/` : ""}
                      {rev.object_name}
                    </span>
                  )}
                  {(rev.is_emergency || rev.change_record_id) && (
                    <span className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                      {rev.change_record_id ?? "EMERGENCY"}
                    </span>
                  )}
                </div>
                <span className="text-slate-500 dark:text-slate-400">{rev.author ?? "unknown"}</span>
              </div>
              {rev.field_path && (
                <div className="font-mono text-[11px] text-slate-700 dark:text-slate-300">
                  {rev.field_path}: <span className="text-slate-500">{rev.previous_value ?? "∅"}</span> →{" "}
                  <strong className="text-amber-700 dark:text-amber-300">{rev.current_value ?? "∅"}</strong>
                </div>
              )}
              <div className="text-slate-600 dark:text-slate-400">{rev.message}</div>
            </div>
          ))}
          {revisions.length === 0 && (
            <div className="py-6 text-center text-xs text-slate-500">
              No configuration revisions present in this dataset window (runtime or external dependency event).
            </div>
          )}
        </div>
      )}

      {!loading && tab === "raw" && obs && (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs font-mono">
            <span className="text-slate-600 dark:text-slate-400">
              Requests sampled: {obs.requests_total.toLocaleString()} · Spans: {obs.spans.length} · Logs:{" "}
              {obs.logs.length}
            </span>
            <ProvenanceBadge origin={obs.origin_badge} size="xs" />
          </div>

          {obs.spans.length > 0 && (
            <div className="space-y-1.5">
              <div className="font-mono text-[10px] font-bold uppercase text-slate-500">
                Distributed Trace Spans (Waterfall)
              </div>
              <div className="max-h-44 overflow-y-auto space-y-1 rounded-lg border border-slate-200 dark:border-slate-800 p-2 bg-slate-50/60 dark:bg-slate-950/60">
                {obs.spans.slice(0, 15).map((sp) => {
                  const maxDur = Math.max(...obs.spans.map((s) => s.duration_ms), 100);
                  const widthPct = Math.max(4, Math.min(100, (sp.duration_ms / maxDur) * 100));
                  const isErr = sp.status_code === "ERROR";
                  return (
                    <div key={sp.id} className="grid grid-cols-12 items-center gap-2 font-mono text-[11px]">
                      <div className="col-span-5 truncate text-slate-800 dark:text-slate-200">
                        <span className={isErr ? "text-rose-600 dark:text-rose-400 font-bold" : "text-emerald-600 dark:text-emerald-400"}>
                          [{sp.span_kind}]
                        </span>{" "}
                        {sp.service_id} · {sp.id}
                      </div>
                      <div className="col-span-5 h-2 rounded bg-slate-200 dark:bg-slate-800 overflow-hidden">
                        <div
                          className={`h-full rounded ${isErr ? "bg-rose-500" : "bg-emerald-500"}`}
                          style={{ width: `${widthPct}%` }}
                        />
                      </div>
                      <div className="col-span-2 text-right tabular-nums text-slate-600 dark:text-slate-400">
                        {sp.duration_ms.toFixed(0)} ms
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {obs.logs.length > 0 && (
            <div className="space-y-1.5">
              <div className="font-mono text-[10px] font-bold uppercase text-slate-500">
                Correlated Envoy &amp; Service Logs
              </div>
              <div className="max-h-40 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-950 p-2 font-mono text-[11px] text-slate-200">
                {obs.logs.slice(0, 15).map((lg) => (
                  <div key={lg.id} className="py-1 break-words">
                    <span className="text-emerald-400">[{lg.service_id}]</span>{" "}
                    <span className={lg.level === "error" ? "text-rose-400 font-bold" : "text-amber-300"}>
                      {lg.level.toUpperCase()}
                    </span>{" "}
                    {lg.response_flags && lg.response_flags !== "-" && (
                      <span className="rounded bg-rose-900/70 px-1 text-rose-200">flag={lg.response_flags}</span>
                    )}{" "}
                    <span>{lg.message}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
