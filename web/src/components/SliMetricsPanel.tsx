"use client";

import React, { useState } from "react";
import { Activity, Gauge, RefreshCw, SlidersHorizontal } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord, SLISummary } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";
import { useOps } from "@/components/OpsContext";

export function SliMetricsPanel({
  incident,
  onReloadIncident,
}: {
  incident: IncidentRecord;
  onReloadIncident: () => Promise<void>;
}) {
  const { setBanner } = useOps();
  const [objective, setObjective] = useState<number>(incident.sli_summary.objective || 0.999);
  const [lookbackMode, setLookbackMode] = useState<string>(
    incident.sli_summary.lookback_mode || "clean_prior_history",
  );
  const [canaryExcluded, setCanaryExcluded] = useState(true);
  const [limiterExcluded, setLimiterExcluded] = useState(true);
  const [retriesExcluded, setRetriesExcluded] = useState(true);
  const [liveSli, setLiveSli] = useState<SLISummary | null>(null);
  const [recomputing, setRecomputing] = useState(false);

  const sli = liveSli ?? incident.sli_summary;
  const shownBurn = sli.burn_rate_5m_single;
  const shownTier = sli.active_tier;
  const shortFiredTier = sli.tier_evaluations?.find((t) => t.short_burn >= t.threshold) ?? null;
  const remainingPct = Math.max(
    0,
    liveSli ? (1.0 - liveSli.budget_consumed_ratio) * 100 : incident.error_budget_remaining * 100,
  );
  const internalPct = Math.min(100, sli.internal_error_rate * 100);
  const uvPct = Math.min(100, sli.user_visible_error_rate * 100);

  async function recomputeSlo(
    nextObjective: number,
    nextLookback: string,
    cEx: boolean,
    lEx: boolean,
    rEx: boolean,
  ) {
    setRecomputing(true);
    try {
      await apiFetch(`/api/v1/slo/${incident.service_id}`, {
        method: "PATCH",
        body: JSON.stringify({
          objective: nextObjective,
          lookback_mode: nextLookback,
          exclusions: {
            "canary-route": cEx,
            "mesh-local-rate-limit": lEx,
            "retried-attempt": rEx,
          },
        }),
      });
      const sloData = await apiFetch<{
        services: Record<string, { sli_requests?: SLISummary; sli_metrics: SLISummary }>;
      }>(`/api/v1/slo?dataset_id=${encodeURIComponent(incident.dataset_id)}`);
      const svcSlo = sloData.services[incident.service_id];
      const activeSli = svcSlo?.sli_requests ?? svcSlo?.sli_metrics ?? null;
      if (activeSli) {
        setLiveSli(activeSli);
      }
      await onReloadIncident();
      setBanner(
        "info",
        `Recomputed SLO (${(nextObjective * 100).toFixed(1)}%, ${nextLookback}) without re-ingesting telemetry.`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "SLO recompute failed";
      setBanner("error", msg);
    } finally {
      setRecomputing(false);
    }
  }

  const tx = incident.transactions;

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Gauge className="h-4 w-4 text-emerald-700" />
          <h2 className="text-sm font-bold text-slate-900">SLO Burn &amp; User-Visible vs Internal Telemetry</h2>
        </div>
        <ProvenanceBadge origin={incident.origin_badge} />
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="text-[11px] font-medium text-slate-500">User-Visible Error</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-slate-900">
            {(sli.user_visible_error_rate * 100).toFixed(2)}%
          </div>
          <div className="font-mono text-[10px] text-slate-500">
            {sli.user_visible_errors}/{sli.user_visible_total} reqs
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="text-[11px] font-medium text-slate-500">Internal Error Rate</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-slate-700">
            {(sli.internal_error_rate * 100).toFixed(2)}%
          </div>
          <div className="font-mono text-[10px] text-slate-500">
            Amplification {sli.amplification_factor.toFixed(2)}x
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="text-[11px] font-medium text-slate-500">Burn Rate / Tier</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-rose-700">
            {shownBurn.toFixed(1)}x
          </div>
          <div className="font-mono text-[10px] text-slate-600">
            {shownTier
              ? `Tier ${shownTier} Triggered (Dual-Window)`
              : shortFiredTier
                ? `Tier ${shortFiredTier.tier} (Short) · 1h clean`
                : "No paging tier"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="text-[11px] font-medium text-slate-500">P99 Latency &amp; Budget</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-slate-900">
            {sli.p99_latency_ms.toFixed(0)} ms
          </div>
          <div className="font-mono text-[10px] font-semibold text-emerald-700">
            {remainingPct.toFixed(2)}% remaining
          </div>
        </div>
      </div>

      {/* Visual Error Comparison Bars */}
      <div className="space-y-2 rounded-lg border border-slate-100 bg-slate-50/70 p-3">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-slate-700">Dashboard Raw / Internal Error Rate</span>
          <span className="font-mono font-semibold tabular-nums">{internalPct.toFixed(2)}%</span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full bg-amber-500 transition-all" style={{ width: `${Math.max(2, internalPct)}%` }} />
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-slate-700">True User-Visible Error Rate (After Exclusions)</span>
          <span className="font-mono font-semibold tabular-nums text-emerald-800">{uvPct.toFixed(2)}%</span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full bg-emerald-600 transition-all" style={{ width: `${Math.max(2, uvPct)}%` }} />
        </div>
        {(Number(sli.canary_total ?? 0) > 0 || Number(sli.shed_total ?? 0) > 0 || sli.exclusions_applied) && (
          <div className="pt-1.5 border-t border-slate-200 flex flex-wrap gap-1.5 font-mono text-[10px]">
            {Number(sli.canary_total ?? 0) > 0 && (
              <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-amber-950">
                Canary Health: {(Number(sli.canary_error_rate ?? 0) * 100).toFixed(1)}% err ({sli.canary_total} reqs)
              </span>
            )}
            {Number(sli.shed_total ?? 0) > 0 && (
              <span className="rounded border border-sky-300 bg-sky-50 px-2 py-0.5 text-sky-900">
                Shed Rate (RL/429): {(Number(sli.shed_rate ?? 0) * 100).toFixed(1)}% ({sli.shed_total} reqs)
              </span>
            )}
            {Object.values(sli.exclusions_applied ?? {}).map(
              (ex) =>
                ex.removed_count > 0 && (
                  <span key={ex.rule_id} className="rounded border border-slate-300 bg-white px-2 py-0.5 text-slate-700">
                    {ex.rule_id}: -{ex.removed_count} (what-if burn {ex.burn_rate_without_rule.toFixed(1)}x)
                  </span>
                ),
            )}
          </div>
        )}
      </div>

      {/* Live Transaction Tracking */}
      {tx && (
        <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-3 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-xs font-bold text-amber-950">
              <Activity className="h-3.5 w-3.5" />
              Live Transaction Tracker
            </div>
            <ProvenanceBadge origin={incident.origin_badge} size="xs" />
          </div>
          <div className="grid grid-cols-4 gap-2 text-center font-mono">
            <div className="rounded bg-white p-2 border border-amber-200">
              <div className="text-[10px] text-slate-500">PENDING</div>
              <div className="text-sm font-bold text-slate-800">{tx.pending}</div>
            </div>
            <div className="rounded bg-white p-2 border border-amber-200">
              <div className="text-[10px] text-amber-700">STUCK</div>
              <div className="text-sm font-bold text-amber-800">{tx.stuck}</div>
            </div>
            <div className="rounded bg-white p-2 border border-red-200">
              <div className="text-[10px] text-red-700">FAILED</div>
              <div className="text-sm font-bold text-red-700">{tx.failed}</div>
            </div>
            <div className="rounded bg-white p-2 border border-emerald-200">
              <div className="text-[10px] text-emerald-700">RECOVERED</div>
              <div className="text-sm font-bold text-emerald-700">{tx.recovered}</div>
            </div>
          </div>
        </div>
      )}

      {/* Interactive Live SLO Objective, Lookback (Errata #5) & Exclusions Recompute */}
      <div className="rounded-lg border border-slate-200 p-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
            <SlidersHorizontal className="h-3.5 w-3.5 text-slate-600" />
            Live SLO Recompute (No Re-Ingest)
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {[0.999, 0.99].map((obj) => (
              <button
                key={obj}
                type="button"
                disabled={recomputing}
                onClick={() => {
                  setObjective(obj);
                  void recomputeSlo(obj, lookbackMode, canaryExcluded, limiterExcluded, retriesExcluded);
                }}
                className={`rounded border px-2 py-0.5 font-mono text-[11px] font-semibold ${
                  objective === obj
                    ? "border-emerald-700 bg-emerald-700 text-white"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                SLO {(obj * 100).toFixed(1)}%
              </button>
            ))}
            <select
              aria-label="Lookback Assumption"
              value={lookbackMode}
              disabled={recomputing}
              onChange={(e) => {
                const nextLb = e.target.value;
                setLookbackMode(nextLb);
                void recomputeSlo(objective, nextLb, canaryExcluded, limiterExcluded, retriesExcluded);
              }}
              className="rounded border border-slate-300 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-700"
            >
              <option value="clean_prior_history">clean_prior_history (Errata #5)</option>
              <option value="steady_state_projection">steady_state_projection (142x)</option>
            </select>
            <button
              type="button"
              disabled={recomputing}
              onClick={() => void recomputeSlo(objective, lookbackMode, canaryExcluded, limiterExcluded, retriesExcluded)}
              className="flex items-center gap-1 rounded border border-slate-300 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
            >
              <RefreshCw className={`h-3 w-3 ${recomputing ? "animate-spin" : ""}`} />
              Recompute
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-3 text-[11px] text-slate-700">
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={canaryExcluded}
              onChange={(e) => {
                const v = e.target.checked;
                setCanaryExcluded(v);
                void recomputeSlo(objective, lookbackMode, v, limiterExcluded, retriesExcluded);
              }}
            />
            Exclude canary-route
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={limiterExcluded}
              onChange={(e) => {
                const v = e.target.checked;
                setLimiterExcluded(v);
                void recomputeSlo(objective, lookbackMode, canaryExcluded, v, retriesExcluded);
              }}
            />
            Exclude mesh-local-rate-limit
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={retriesExcluded}
              onChange={(e) => {
                const v = e.target.checked;
                setRetriesExcluded(v);
                void recomputeSlo(objective, lookbackMode, canaryExcluded, limiterExcluded, v);
              }}
            />
            Deduplicate retries
          </label>
        </div>
      </div>
    </section>
  );
}
