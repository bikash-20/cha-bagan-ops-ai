"use client";

import React, { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Database, Loader2, PlayCircle, RefreshCw } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord } from "@/lib/types";
import { ProvenanceBadge, SeverityBadge, StatusBadge } from "@/components/ProvenanceBadge";
import { SliMetricsPanel } from "@/components/SliMetricsPanel";
import { ReasoningAndAttributionPanel } from "@/components/ReasoningAndAttributionPanel";
import { RemediationAndAuditPanel } from "@/components/RemediationAndAuditPanel";
import { useOps } from "@/components/OpsContext";

const SCENARIOS = [
  "A", "B", "C", "D", "E", "F", "G", "H",
  "I", "J", "K", "L", "M", "N", "O", "P", "Q",
];

const VARIANTS = [
  "outlier-partial",
  "outlier-full",
  "ambient-waypoint",
  "gitops-revert-conflict",
  "gitops-sync-window",
  "gitops-flux-slow",
  "http2",
  "stats-missing",
  "latency-queueing",
  "authorship-ambiguity",
];

export function OpsWorkspace() {
  const searchParams = useSearchParams();
  const requestedId = searchParams.get("incident");
  const { incidents, refreshAll, setBanner } = useOps();

  const [scenario, setScenario] = useState("A");
  const [variant, setVariant] = useState("");
  const [readingMode, setReadingMode] = useState("corrected");
  const [manualSelectedId, setManualSelectedId] = useState<string | null>(null);
  const [fetchedIncident, setFetchedIncident] = useState<IncidentRecord | null>(null);
  const [loading, setLoading] = useState(false);

  const effectiveSelectedId =
    manualSelectedId ?? requestedId ?? (incidents.length > 0 ? incidents[incidents.length - 1].id : null);

  const activeIncident =
    incidents.find((i) => i.id === effectiveSelectedId) ??
    (fetchedIncident && fetchedIncident.id === effectiveSelectedId ? fetchedIncident : null);

  useEffect(() => {
    if (!requestedId || incidents.some((i) => i.id === requestedId)) return;
    let active = true;
    async function fetchOne() {
      try {
        const inc = await apiFetch<IncidentRecord>(`/api/v1/incidents/${requestedId}`);
        if (active) setFetchedIncident(inc);
      } catch {
        // Ignore missing ID
      }
    }
    void fetchOne();
    return () => {
      active = false;
    };
  }, [requestedId, incidents]);

  async function loadAndEvaluateScenario() {
    setLoading(true);
    try {
      const ds = await apiFetch<{ dataset_id: string; origin_badge: string }>("/api/v1/datasets/load", {
        method: "POST",
        body: JSON.stringify(
          variant
            ? { scenario: "I", variant, reading_mode: "live" }
            : { scenario, reading_mode: readingMode },
        ),
      });
      const ev = await apiFetch<{ incident: IncidentRecord }>("/api/v1/incidents/evaluate", {
        method: "POST",
        body: JSON.stringify({ dataset_id: ds.dataset_id, service_id: "payments-api", source: "fixture" }),
      });
      setManualSelectedId(ev.incident.id);
      setFetchedIncident(ev.incident);
      await refreshAll();
      setBanner(
        "info",
        `Evaluated ${variant ? `variant:${variant}` : `Scenario ${scenario}`} -> ${ev.incident.id} (${ev.incident.severity} · ${ev.incident.status})`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Failed to load scenario";
      setBanner("error", msg);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-5 space-y-5">
      {/* Top Scenario Loader & Telemetry Mode Bar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-bold text-slate-900">Incident Monitoring & Operations Dashboard</h1>
          <p className="text-xs text-slate-500">
            Load fixture scenarios, Part II mesh variants, or live [SIMULATED] fault-injected incidents sharing real-time state.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1">
            <Database className="h-3.5 w-3.5 text-slate-500" />
            <select
              aria-label="Scenario Selector"
              value={scenario}
              onChange={(e) => {
                setVariant("");
                setScenario(e.target.value);
              }}
              className="bg-transparent font-mono text-xs font-semibold text-slate-800 focus:outline-none"
            >
              {SCENARIOS.map((s) => (
                <option key={s} value={s}>
                  Scenario {s}
                </option>
              ))}
            </select>
          </div>

          <select
            aria-label="Variant Selector"
            value={variant}
            onChange={(e) => setVariant(e.target.value)}
            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono text-xs text-slate-700"
          >
            <option value="">-- Optional Part II Variant --</option>
            {VARIANTS.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>

          <select
            aria-label="Reading Mode"
            value={readingMode}
            onChange={(e) => setReadingMode(e.target.value)}
            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono text-xs text-slate-700"
          >
            <option value="corrected">corrected</option>
            <option value="raw">raw (uncorrected)</option>
          </select>

          <button
            type="button"
            disabled={loading}
            onClick={() => void loadAndEvaluateScenario()}
            className="flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PlayCircle className="h-3.5 w-3.5" />}
            Load & Evaluate
          </button>

          <button
            type="button"
            onClick={() => void refreshAll()}
            className="rounded-lg border border-slate-300 bg-white p-1.5 text-slate-600 hover:bg-slate-50"
            title="Refresh live incidents"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Incident Queue Sidebar */}
        <aside className="lg:col-span-3 space-y-2.5">
          <div className="rounded-xl border border-slate-200 bg-white p-3 shadow-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-bold uppercase tracking-wide text-slate-600">
                Incidents ({incidents.length})
              </span>
              <span className="font-mono text-[10px] text-slate-400">Live synced</span>
            </div>

            <div className="space-y-2 max-h-[680px] overflow-y-auto">
              {[...incidents].reverse().map((inc) => {
                const isSelected = activeIncident?.id === inc.id;
                return (
                  <button
                    key={inc.id}
                    type="button"
                    onClick={() => {
                      setManualSelectedId(inc.id);
                      setFetchedIncident(inc);
                    }}
                    className={`w-full text-left rounded-lg border p-2.5 transition-colors space-y-1.5 ${
                      isSelected
                        ? "border-emerald-600 bg-emerald-50/60"
                        : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-mono text-xs font-bold text-slate-900">{inc.id}</span>
                      <ProvenanceBadge origin={inc.origin_badge} size="xs" />
                    </div>
                    <div className="text-xs font-medium text-slate-700 truncate">{inc.service_id}</div>
                    <div className="flex flex-wrap items-center gap-1">
                      <SeverityBadge severity={inc.severity} />
                      <StatusBadge status={inc.status} />
                    </div>
                  </button>
                );
              })}

              {incidents.length === 0 && (
                <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-xs text-slate-500">
                  No incidents yet. Load Scenario A above or inject a fault on <span className="font-mono">/simulate</span>.
                </div>
              )}
            </div>
          </div>
        </aside>

        {/* Main Active Incident Workspace */}
        <div className="lg:col-span-9 space-y-4">
          {activeIncident ? (
            <>
              {/* Active Incident Header Strip */}
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-base font-bold text-slate-900">{activeIncident.id}</span>
                    <SeverityBadge severity={activeIncident.severity} />
                    <StatusBadge status={activeIncident.status} />
                    <ProvenanceBadge origin={activeIncident.origin_badge} />
                    <span className="rounded border border-slate-300 bg-slate-100 px-2 py-0.5 font-mono text-xs font-semibold text-slate-700">
                      Autonomy: {activeIncident.autonomy_level}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600">{activeIncident.severity_reason}</p>
                </div>

                <div className="flex flex-wrap gap-1.5 text-[11px] font-mono">
                  {activeIncident.blast_radius.affected_services.map((svc) => (
                    <span key={svc} className="rounded bg-slate-100 px-2 py-0.5 text-slate-700 border border-slate-200">
                      {svc}
                    </span>
                  ))}
                  {activeIncident.blast_radius.affected_merchants.map((m) => (
                    <span key={m} className="rounded bg-amber-50 px-2 py-0.5 text-amber-900 border border-amber-200">
                      Merchant {m}
                    </span>
                  ))}
                </div>
              </div>

              <SliMetricsPanel
                key={`sli-${activeIncident.id}`}
                incident={activeIncident}
                onReloadIncident={async () => {
                  await refreshAll();
                }}
              />

              <ReasoningAndAttributionPanel
                key={`attr-${activeIncident.id}`}
                incident={activeIncident}
                onUpdated={async (updated) => {
                  setFetchedIncident(updated);
                  await refreshAll();
                }}
              />

              <RemediationAndAuditPanel
                key={`rem-${activeIncident.id}`}
                incident={activeIncident}
                onUpdated={async (updated) => {
                  setFetchedIncident(updated);
                  await refreshAll();
                }}
              />
            </>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center space-y-3">
              <div className="text-sm font-bold text-slate-800">Select or Evaluate an Incident to Begin</div>
              <p className="text-xs text-slate-500 max-w-md mx-auto">
                Click <strong>Load &amp; Evaluate</strong> above to run Observe → Correlate → Attribute on Scenario A (or any A–Q / variant),
                or inject live synthetic transactions in the Fault Injection Console.
              </p>
              <button
                type="button"
                onClick={() => void loadAndEvaluateScenario()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800"
              >
                <PlayCircle className="h-4 w-4" />
                Load Scenario A Now
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
