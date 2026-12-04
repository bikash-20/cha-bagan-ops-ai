"use client";

import React, { useState } from "react";
import { Activity, AlertTriangle, Download, FileCode2, Gauge, RefreshCw, SlidersHorizontal } from "lucide-react";
import { apiFetch, apiFetchText, ApiError } from "@/lib/api";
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
  const initEx = incident.sli_summary.exclusions_applied ?? {};
  const is72h = incident.sli_summary.lookback_mode === "rolling_72h";

  const [objective, setObjective] = useState<number>(incident.sli_summary.objective || 0.999);
  const [lookbackMode, setLookbackMode] = useState<string>(
    is72h ? "clean_prior_history" : incident.sli_summary.lookback_mode || "clean_prior_history",
  );
  const [budgetingMethod, setBudgetingMethod] = useState<string>(
    incident.sli_summary.budgeting_method || "occurrences",
  );
  const [canaryExcluded, setCanaryExcluded] = useState<boolean>(initEx["canary-route"]?.enabled ?? true);
  const [limiterExcluded, setLimiterExcluded] = useState<boolean>(
    initEx["mesh-local-rate-limit"]?.enabled ?? true,
  );
  const [retriesExcluded, setRetriesExcluded] = useState<boolean>(initEx["retried-attempt"]?.enabled ?? true);
  const [liveSli, setLiveSli] = useState<SLISummary | null>(null);
  const [recomputing, setRecomputing] = useState(false);
  const [yamlPreview, setYamlPreview] = useState<{ format: string; content: string } | null>(null);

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
  const isMeasured = String(incident.origin_badge).toUpperCase() === "MEASURED";

  async function recomputeSlo(
    nextObjective: number,
    nextLookback: string,
    nextBudgetMethod: string,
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
          budgeting_method: nextBudgetMethod,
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
        "success",
        `Recomputed SLO (${(nextObjective * 100).toFixed(1)}%, ${nextBudgetMethod}, ${is72h ? "rolling_72h" : nextLookback}) without re-ingesting telemetry.`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "SLO recompute failed";
      setBanner("error", msg);
    } finally {
      setRecomputing(false);
    }
  }

  async function toggleExportYaml(format: "openslo" | "prometheus") {
    if (yamlPreview?.format === format) {
      setYamlPreview(null);
      return;
    }
    try {
      const content = await apiFetchText(
        `/api/v1/slo/${encodeURIComponent(incident.service_id)}/export?format=${format}`,
      );
      setYamlPreview({ format, content });
    } catch (err) {
      setBanner("error", err instanceof ApiError ? err.message : "YAML export failed");
    }
  }

  const tx = incident.transactions;
  const tiers = sli.tier_evaluations ?? [];
  const merchantBreaches = Object.values(sli.merchant_breaches ?? {});

  return (
    <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Gauge className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            SLO Burn Ladder &amp; User-Visible vs Internal Telemetry
          </h2>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => void toggleExportYaml("openslo")}
            className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${
              yamlPreview?.format === "openslo"
                ? "border-emerald-600 bg-emerald-600 text-white"
                : "border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
            }`}
          >
            <FileCode2 className="h-3 w-3" aria-hidden="true" />
            OpenSLO YAML
          </button>
          <button
            type="button"
            onClick={() => void toggleExportYaml("prometheus")}
            className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${
              yamlPreview?.format === "prometheus"
                ? "border-emerald-600 bg-emerald-600 text-white"
                : "border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
            }`}
          >
            <Download className="h-3 w-3" aria-hidden="true" />
            Prom Rules
          </button>
          <ProvenanceBadge origin={incident.origin_badge} />
        </div>
      </div>

      {yamlPreview && (
        <div className="rounded-lg border border-emerald-300 dark:border-emerald-800 bg-slate-950 p-3 space-y-1.5">
          <div className="flex items-center justify-between font-mono text-[11px] text-emerald-400">
            <span>Exported {yamlPreview.format.toUpperCase()} Specification (R8)</span>
            <a
              href={`/api/v1/slo/${encodeURIComponent(incident.service_id)}/export?format=${yamlPreview.format}`}
              download={`${incident.service_id}-${yamlPreview.format}.yaml`}
              className="underline hover:text-emerald-300"
            >
              Download .yaml
            </a>
          </div>
          <pre className="max-h-48 overflow-auto font-mono text-[11px] text-slate-200">{yamlPreview.content}</pre>
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">User-Visible Error</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-slate-900 dark:text-slate-100">
            {(sli.user_visible_error_rate * 100).toFixed(2)}%
          </div>
          <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
            {sli.user_visible_errors.toLocaleString()}/{sli.user_visible_total.toLocaleString()} reqs
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Internal Error Rate</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-amber-700 dark:text-amber-300">
            {(sli.internal_error_rate * 100).toFixed(2)}%
          </div>
          <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
            Retry Amp {sli.amplification_factor.toFixed(2)}x · Load {sli.load_amplification.toFixed(2)}x
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Burn Rate / Tier</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-rose-600 dark:text-rose-400">
            {shownBurn.toFixed(1)}x
          </div>
          <div className="font-mono text-[10px] text-slate-600 dark:text-slate-400">
            {shownTier
              ? `Tier ${shownTier} Paging (Dual-Window)`
              : shortFiredTier
                ? `Tier ${shortFiredTier.tier} Short · 1h ${sli.burn_rate_long.toFixed(1)}x`
                : "Below paging ladder"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
          <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">P99 Latency &amp; 30d Budget</div>
          <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-slate-900 dark:text-slate-100">
            {sli.p99_latency_ms.toFixed(0)} ms
          </div>
          <div className="font-mono text-[10px] font-semibold text-emerald-700 dark:text-emerald-400">
            {remainingPct.toFixed(2)}% budget remaining
          </div>
        </div>
      </div>

      {/* R8 Edge-Case Diagnostic Callouts (Merchant Breach, Scrape Gap, Resets, Queueing, Low-Traffic Guard) */}
      {(merchantBreaches.length > 0 ||
        sli.scrape_gap_detected ||
        (sli.counter_resets_detected ?? 0) > 0 ||
        sli.low_traffic_suppressed ||
        sli.latency_degraded_before_503) && (
        <div className="flex flex-wrap gap-1.5 font-mono text-[11px]">
          {merchantBreaches.map((mb) => (
            <span
              key={mb.merchant}
              className="inline-flex items-center gap-1 rounded border border-rose-300 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/60 px-2 py-0.5 font-semibold text-rose-900 dark:text-rose-200"
            >
              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
              Merchant {mb.merchant}: {(mb.error_rate * 100).toFixed(1)}% err ({mb.errors_last_2h}/{mb.total_last_2h})
            </span>
          ))}
          {sli.scrape_gap_detected && (
            <span className="rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 px-2 py-0.5 text-amber-900 dark:text-amber-200">
              Scrape Gap: {sli.scrape_gap_minutes}m null samples (0 false budget burn)
            </span>
          )}
          {(sli.counter_resets_detected ?? 0) > 0 && (
            <span className="rounded border border-sky-300 dark:border-sky-700 bg-sky-50 dark:bg-sky-950/60 px-2 py-0.5 text-sky-900 dark:text-sky-200">
              Monotonic Counter Resets Handled: {sli.counter_resets_detected}
            </span>
          )}
          {sli.low_traffic_suppressed && (
            <span className="rounded border border-emerald-300 dark:border-emerald-700 bg-emerald-50 dark:bg-emerald-950/60 px-2 py-0.5 text-emerald-900 dark:text-emerald-200">
              Low-Traffic Guard Active (/v1/payments/payout suppressed from SEV-1)
            </span>
          )}
          {sli.latency_degraded_before_503 && (
            <span className="rounded border border-purple-300 dark:border-purple-700 bg-purple-50 dark:bg-purple-950/60 px-2 py-0.5 text-purple-900 dark:text-purple-200">
              Early Queueing Detected Before First 503 UO
            </span>
          )}
        </div>
      )}

      {/* Visual Error Comparison Bars + 4-Tier Dual-Window Burn Chart */}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="space-y-2 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3">
          <div className="text-[11px] font-bold text-slate-700 dark:text-slate-300">
            Dashboard Raw Error vs True User-Visible Error (R1)
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-600 dark:text-slate-400">Raw / Internal Proxy Error</span>
            <span className="font-mono font-semibold tabular-nums text-amber-700 dark:text-amber-300">
              {internalPct.toFixed(2)}%
            </span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
            <div
              className="h-full rounded-full bg-amber-500 transition-all"
              style={{ width: `${Math.max(2, internalPct)}%` }}
            />
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-600 dark:text-slate-400">True User-Visible Edge Error</span>
            <span className="font-mono font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">
              {uvPct.toFixed(2)}%
            </span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
            <div
              className={`h-full rounded-full transition-all ${uvPct > 1 ? "bg-rose-500" : "bg-emerald-500"}`}
              style={{ width: `${Math.max(2, uvPct)}%` }}
            />
          </div>

          {(Number(sli.canary_total ?? 0) > 0 || Number(sli.shed_total ?? 0) > 0 || sli.exclusions_applied) && (
            <div className="pt-1.5 border-t border-slate-200 dark:border-slate-800 flex flex-wrap gap-1.5 font-mono text-[10px]">
              {Number(sli.canary_total ?? 0) > 0 && (
                <span className="rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 px-2 py-0.5 text-amber-950 dark:text-amber-200">
                  Canary Health: {(Number(sli.canary_error_rate ?? 0) * 100).toFixed(1)}% err ({sli.canary_total} reqs)
                </span>
              )}
              {Number(sli.shed_total ?? 0) > 0 && (
                <span className="rounded border border-sky-300 dark:border-sky-700 bg-sky-50 dark:bg-sky-950/60 px-2 py-0.5 text-sky-900 dark:text-sky-200">
                  Shed Rate (429/RL): {(Number(sli.shed_rate ?? 0) * 100).toFixed(1)}% ({sli.shed_total} reqs)
                </span>
              )}
              {Object.values(sli.exclusions_applied ?? {}).map(
                (ex) =>
                  ex.removed_count > 0 && (
                    <span
                      key={ex.rule_id}
                      className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-0.5 text-slate-700 dark:text-slate-300"
                    >
                      {ex.rule_id}: -{ex.removed_count.toLocaleString()} (what-if {ex.burn_rate_without_rule.toFixed(1)}x)
                    </span>
                  ),
              )}
            </div>
          )}
        </div>

        {/* 4-Tier Dual-Window Burn-Rate Ladder Visual Chart */}
        <div
          className={`space-y-2 rounded-lg border p-3 ${
            isMeasured
              ? "border-emerald-300 dark:border-emerald-800/70 bg-emerald-50/30 dark:bg-slate-950/60"
              : "border-dashed border-amber-400/70 dark:border-amber-700/60 bg-slate-50/70 dark:bg-slate-950/60"
          }`}
        >
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-bold text-slate-700 dark:text-slate-300">
              4-Tier Multi-Window Burn-Rate Ladder (AND-Gated)
            </span>
            <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
              {isMeasured ? "Solid [MEASURED]" : "Dashed [SIMULATED]"}
            </span>
          </div>
          <div className="space-y-1.5">
            {tiers.map((t) => {
              const scaleMax = Math.max(t.threshold * 2, t.long_burn, t.short_burn, 15);
              const longW = Math.min(100, (t.long_burn / scaleMax) * 100);
              const shortW = Math.min(100, (t.short_burn / scaleMax) * 100);
              const threshPct = Math.min(98, (t.threshold / scaleMax) * 100);
              return (
                <div key={t.tier} className="space-y-0.5 font-mono text-[10px]">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-700 dark:text-slate-300 font-semibold">
                      T{t.tier} ({t.long_minutes}m+{t.short_minutes}m ≥ {t.threshold}x)
                    </span>
                    <span
                      className={
                        t.triggered
                          ? "text-rose-600 dark:text-rose-400 font-bold"
                          : "text-slate-500 dark:text-slate-400"
                      }
                    >
                      L={t.long_burn.toFixed(1)}x · S={t.short_burn.toFixed(1)}x{" "}
                      {t.triggered ? "● PAGE" : "○ HOLD"}
                    </span>
                  </div>
                  <div className="relative h-3 w-full rounded bg-slate-200 dark:bg-slate-800 overflow-hidden">
                    <div
                      className={`absolute top-0 left-0 h-1.5 ${
                        t.long_burn >= t.threshold ? "bg-rose-500" : "bg-sky-500"
                      }`}
                      style={{ width: `${Math.max(1.5, longW)}%` }}
                      title={`Long window (${t.long_minutes}m): ${t.long_burn.toFixed(2)}x`}
                    />
                    <div
                      className={`absolute bottom-0 left-0 h-1.5 ${
                        t.short_burn >= t.threshold ? "bg-amber-500" : "bg-emerald-500"
                      }`}
                      style={{ width: `${Math.max(1.5, shortW)}%` }}
                      title={`Short window (${t.short_minutes}m): ${t.short_burn.toFixed(2)}x`}
                    />
                    <div
                      className="absolute top-0 bottom-0 w-0.5 bg-slate-900 dark:bg-white"
                      style={{ left: `${threshPct}%` }}
                      title={`Tier ${t.tier} threshold: ${t.threshold}x`}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Live Transaction Tracking */}
      {tx && (
        <div className="rounded-lg border border-amber-300 dark:border-amber-700/60 bg-amber-50/50 dark:bg-amber-950/30 p-3 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-xs font-bold text-amber-950 dark:text-amber-200">
              <Activity className="h-3.5 w-3.5" aria-hidden="true" />
              Live Transaction Tracker
            </div>
            <ProvenanceBadge origin={incident.origin_badge} size="xs" />
          </div>
          <div className="grid grid-cols-4 gap-2 text-center font-mono">
            <div className="rounded bg-white dark:bg-slate-900 p-2 border border-amber-200 dark:border-slate-700">
              <div className="text-[10px] text-slate-500 dark:text-slate-400">PENDING</div>
              <div className="text-sm font-bold text-slate-800 dark:text-slate-100">{tx.pending}</div>
            </div>
            <div className="rounded bg-white dark:bg-slate-900 p-2 border border-amber-200 dark:border-amber-800">
              <div className="text-[10px] text-amber-700 dark:text-amber-400">STUCK</div>
              <div className="text-sm font-bold text-amber-800 dark:text-amber-300">{tx.stuck}</div>
            </div>
            <div className="rounded bg-white dark:bg-slate-900 p-2 border border-red-200 dark:border-red-800">
              <div className="text-[10px] text-red-700 dark:text-red-400">FAILED</div>
              <div className="text-sm font-bold text-red-700 dark:text-red-400">{tx.failed}</div>
            </div>
            <div className="rounded bg-white dark:bg-slate-900 p-2 border border-emerald-200 dark:border-emerald-800">
              <div className="text-[10px] text-emerald-700 dark:text-emerald-400">RECOVERED</div>
              <div className="text-sm font-bold text-emerald-700 dark:text-emerald-400">{tx.recovered}</div>
            </div>
          </div>
        </div>
      )}

      {/* Interactive Live SLO Objective, Lookback, Budgeting Method & Exclusions Recompute */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-200">
            <SlidersHorizontal className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            Live What-If SLO Recompute (Zero Re-Ingestion)
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {[0.999, 0.995, 0.99].map((obj) => (
              <button
                key={obj}
                type="button"
                disabled={recomputing}
                onClick={() => {
                  setObjective(obj);
                  void recomputeSlo(
                    obj,
                    lookbackMode,
                    budgetingMethod,
                    canaryExcluded,
                    limiterExcluded,
                    retriesExcluded,
                  );
                }}
                className={`rounded border px-2 py-0.5 font-mono text-[11px] font-semibold ${
                  objective === obj
                    ? "border-emerald-600 bg-emerald-600 text-white"
                    : "border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
                }`}
              >
                {(obj * 100).toFixed(1)}%
              </button>
            ))}

            <select
              aria-label="Budgeting Method"
              value={budgetingMethod}
              disabled={recomputing}
              onChange={(e) => {
                const nextBm = e.target.value;
                setBudgetingMethod(nextBm);
                void recomputeSlo(
                  objective,
                  lookbackMode,
                  nextBm,
                  canaryExcluded,
                  limiterExcluded,
                  retriesExcluded,
                );
              }}
              className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-700 dark:text-slate-200"
            >
              <option value="occurrences">occurrences</option>
              <option value="timeslices">timeslices</option>
            </select>

            {is72h ? (
              <span className="rounded border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-600 dark:text-slate-400">
                72h series window
              </span>
            ) : (
              <select
                aria-label="Lookback Assumption"
                value={lookbackMode}
                disabled={recomputing}
                onChange={(e) => {
                  const nextLb = e.target.value;
                  setLookbackMode(nextLb);
                  void recomputeSlo(
                    objective,
                    nextLb,
                    budgetingMethod,
                    canaryExcluded,
                    limiterExcluded,
                    retriesExcluded,
                  );
                }}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-700 dark:text-slate-200"
              >
                <option value="clean_prior_history">clean_prior_history (Errata #5)</option>
                <option value="steady_state_projection">steady_state_projection (142x)</option>
              </select>
            )}

            <button
              type="button"
              disabled={recomputing}
              onClick={() =>
                void recomputeSlo(
                  objective,
                  lookbackMode,
                  budgetingMethod,
                  canaryExcluded,
                  limiterExcluded,
                  retriesExcluded,
                )
              }
              className="flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <RefreshCw className={`h-3 w-3 ${recomputing ? "animate-spin" : ""}`} aria-hidden="true" />
              Recompute
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-4 text-[11px] text-slate-700 dark:text-slate-300">
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={canaryExcluded}
              onChange={(e) => {
                const v = e.target.checked;
                setCanaryExcluded(v);
                void recomputeSlo(objective, lookbackMode, budgetingMethod, v, limiterExcluded, retriesExcluded);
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
                void recomputeSlo(objective, lookbackMode, budgetingMethod, canaryExcluded, v, retriesExcluded);
              }}
            />
            Exclude mesh-local-rate-limit (429/RL)
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={retriesExcluded}
              onChange={(e) => {
                const v = e.target.checked;
                setRetriesExcluded(v);
                void recomputeSlo(objective, lookbackMode, budgetingMethod, canaryExcluded, limiterExcluded, v);
              }}
            />
            Deduplicate retried-attempt (&gt;1)
          </label>
        </div>
      </div>
    </section>
  );
}
