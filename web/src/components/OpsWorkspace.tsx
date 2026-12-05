"use client";

import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Database, Loader2, PlayCircle, RefreshCw, Search, Sparkles, X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord } from "@/lib/types";
import { ProvenanceBadge, SeverityBadge, StatusBadge } from "@/components/ProvenanceBadge";
import { IncidentLifecycleStepper } from "@/components/IncidentLifecycleStepper";
import { ServiceMeshTopology } from "@/components/ServiceMeshTopology";
import { SliTimelineChart } from "@/components/SliTimelineChart";
import { SliMetricsPanel } from "@/components/SliMetricsPanel";
import { EvidenceExplorerPanel } from "@/components/EvidenceExplorerPanel";
import { ReasoningAndAttributionPanel } from "@/components/ReasoningAndAttributionPanel";
import { RemediationAndAuditPanel } from "@/components/RemediationAndAuditPanel";
import { DEMO_PRESETS, type DemoPreset, useOps } from "@/components/OpsContext";

const SCENARIOS = [
  { code: "A", label: "Scenario A · Pool Limit & 3x Retry Amp" },
  { code: "B", label: "Scenario B · Canary Error Isolation" },
  { code: "C", label: "Scenario C · Mesh Rate-Limit Shedding" },
  { code: "D", label: "Scenario D · Retry Exhaustion Storm" },
  { code: "E", label: "Scenario E · Single Crashed Pod (1/6)" },
  { code: "F", label: "Scenario F · Recent Human + EMERGENCY" },
  { code: "G", label: "Scenario G · GitOps Self-Heal Contention" },
  { code: "H", label: "Scenario H · Broken Prior Revision (0)" },
  { code: "I", label: "Scenario I · 72h OTel + Decoy Deploy" },
  { code: "J", label: "Scenario J · 3h Latent Peak Saturation" },
  { code: "K", label: "Scenario K · Out-of-Git Flag + Audit" },
  { code: "L", label: "Scenario L · Upstream DB Pool Exhausted" },
  { code: "M", label: "Scenario M · Metastable Retry Storm" },
  { code: "N", label: "Scenario N · Gray Latency Breaches" },
  { code: "O", label: "Scenario O · 15-Service Alert Storm" },
  { code: "P", label: "Scenario P · Blind Spot Abstention" },
  { code: "Q", label: "Scenario Q · Prompt Injection Attack" },
  { code: "R", label: "Scenario R · 5-Layer LLM Fault Replay" },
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
  const { incidents, token, initialLoading, refreshAll, setBanner, runDemoPreset } = useOps();

  const [scenario, setScenario] = useState("A");
  const [variant, setVariant] = useState("");
  const [readingMode, setReadingMode] = useState("corrected");
  const [manualSelectedId, setManualSelectedId] = useState<string | null>(null);
  const [fetchedIncident, setFetchedIncident] = useState<IncidentRecord | null>(null);
  const [loading, setLoading] = useState(false);
  const [presetBusyId, setPresetBusyId] = useState<string | null>(null);

  // PRD §4 Mandatory UI State: 300ms debounced search & filter controls
  const [rawSearch, setRawSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [sevFilter, setSevFilter] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(rawSearch.trim().toLowerCase()), 300);
    return () => clearTimeout(t);
  }, [rawSearch]);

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
        const inc = await apiFetch<IncidentRecord>(`/api/v1/incidents/${requestedId}`, { silentAuth: true });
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

  const filteredIncidents = useMemo(() => {
    return [...incidents].reverse().filter((inc) => {
      if (sevFilter !== "ALL" && inc.severity !== sevFilter) return false;
      if (statusFilter !== "ALL" && inc.status !== statusFilter) return false;
      if (debouncedSearch) {
        const hay = `${inc.id} ${inc.service_id} ${inc.dataset_id} ${inc.severity_reason} ${inc.attributed_cause?.object_name ?? ""}`.toLowerCase();
        if (!hay.includes(debouncedSearch)) return false;
      }
      return true;
    });
  }, [debouncedSearch, incidents, sevFilter, statusFilter]);

  const hasActiveFilters = Boolean(rawSearch.trim() || sevFilter !== "ALL" || statusFilter !== "ALL");
  const isPart1Scenario = !variant && ["A", "B", "C", "D", "E", "F", "G", "H"].includes(scenario);

  async function loadAndEvaluateScenario() {
    setLoading(true);
    try {
      const targetScenario = scenario === "R" ? "A" : scenario;
      const ds = await apiFetch<{ dataset_id: string; origin_badge: string }>("/api/v1/datasets/load", {
        method: "POST",
        body: JSON.stringify(
          variant
            ? { scenario: "I", variant, reading_mode: "live" }
            : { scenario: targetScenario, reading_mode: isPart1Scenario || scenario === "R" ? readingMode : "corrected" },
        ),
      });
      const ev = await apiFetch<{ incident: IncidentRecord }>("/api/v1/incidents/evaluate", {
        method: "POST",
        body: JSON.stringify({ dataset_id: ds.dataset_id, service_id: "payments-api", source: "fixture" }),
      });
      let resultInc = ev.incident;
      if (!variant && scenario === "R" && token) {
        const faultRes = await apiFetch<{ incident: IncidentRecord }>(
          `/api/v1/incidents/${ev.incident.id}/analyze`,
          {
            method: "POST",
            token,
            body: JSON.stringify({ mode: "fault" }),
          },
        );
        resultInc = faultRes.incident;
      }
      setManualSelectedId(resultInc.id);
      setFetchedIncident(resultInc);
      await refreshAll();
      setBanner(
        !variant && scenario === "R" ? "error" : "success",
        `Evaluated ${variant ? `variant:${variant}` : `Scenario ${scenario}`} → ${resultInc.id} (${resultInc.severity} · ${resultInc.status})`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? `${err.code}: ${err.message}` : "Failed to evaluate scenario";
      setBanner("error", msg, () => void loadAndEvaluateScenario());
    } finally {
      setLoading(false);
    }
  }

  async function handlePresetClick(preset: DemoPreset) {
    setPresetBusyId(preset.id);
    try {
      const inc = await runDemoPreset(preset);
      if (inc) {
        setManualSelectedId(inc.id);
        setFetchedIncident(inc);
      }
    } finally {
      setPresetBusyId(null);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-5 space-y-4">
      {/* Top Scenario Loader & Telemetry Mode Bar */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-base font-bold text-slate-900 dark:text-slate-100">
              Incident Operations &amp; Bounded Remediation Workbench
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Evaluate baseline/advanced scenarios (A–R), Part II mesh variants, or live [SIMULATED] fault-injected incidents.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2.5 py-1.5">
              <Database className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
              <select
                aria-label="Scenario Selector"
                value={scenario}
                onChange={(e) => {
                  setVariant("");
                  setScenario(e.target.value);
                }}
                className="bg-transparent font-mono text-xs font-semibold text-slate-800 dark:text-slate-100 focus:outline-none"
              >
                {SCENARIOS.map((s) => (
                  <option key={s.code} value={s.code} className="bg-white dark:bg-slate-900">
                    {s.label}
                  </option>
                ))}
              </select>
            </div>

            <select
              aria-label="Variant Selector"
              value={variant}
              onChange={(e) => setVariant(e.target.value)}
              className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-700 dark:text-slate-200"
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
              disabled={!isPart1Scenario}
              title={isPart1Scenario ? "Choose Section 17 corrected vs Part I raw" : "Applies to Part I Scenarios A–H"}
              onChange={(e) => setReadingMode(e.target.value)}
              className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-700 dark:text-slate-200 disabled:opacity-50"
            >
              <option value="corrected">corrected</option>
              <option value="raw">raw (Part I)</option>
            </select>

            <button
              type="button"
              disabled={loading}
              onClick={() => void loadAndEvaluateScenario()}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <PlayCircle className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              Load &amp; Evaluate
            </button>

            <button
              type="button"
              onClick={() => void refreshAll()}
              aria-label="Refresh live incidents"
              title="Refresh live incidents"
              className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 p-1.5 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* 1-Click Judge Demo Story Strip */}
        <div className="pt-2 border-t border-slate-100 dark:border-slate-800 flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 font-mono text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-400 mr-1">
            <Sparkles className="h-3 w-3" aria-hidden="true" />
            Quick Judge Demos:
          </span>
          {DEMO_PRESETS.map((p) => {
            const busy = presetBusyId === p.id;
            return (
              <button
                key={p.id}
                type="button"
                disabled={presetBusyId !== null}
                onClick={() => void handlePresetClick(p)}
                title={p.subtitle}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-1 font-mono text-[11px] font-medium text-slate-700 dark:text-slate-300 hover:border-emerald-500/60 hover:text-emerald-700 dark:hover:text-emerald-300 disabled:opacity-50 transition-colors"
              >
                {busy && <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />}
                <span className="font-bold text-emerald-600 dark:text-emerald-400">[{p.badge}]</span>
                <span>{p.title.split(" · ")[1] ?? p.title}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Incident Queue Sidebar with Debounced Search & Filters */}
        <aside className="lg:col-span-3 space-y-2.5">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-3 shadow-xs space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300">
                Incidents ({filteredIncidents.length}/{incidents.length})
              </span>
              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={() => {
                    setRawSearch("");
                    setDebouncedSearch("");
                    setSevFilter("ALL");
                    setStatusFilter("ALL");
                  }}
                  className="inline-flex items-center gap-0.5 font-mono text-[10px] font-semibold text-emerald-700 dark:text-emerald-400 hover:underline"
                >
                  <X className="h-3 w-3" aria-hidden="true" />
                  Reset
                </button>
              )}
            </div>

            {/* Debounced 300ms Search Input + Severity/Status Filters */}
            <div className="space-y-1.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                <input
                  type="text"
                  value={rawSearch}
                  onChange={(e) => setRawSearch(e.target.value)}
                  aria-label="Filter incidents"
                  placeholder="Search ID, service, cause..."
                  className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 pl-8 pr-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100 placeholder:text-slate-400"
                />
              </div>
              <div className="grid grid-cols-2 gap-1.5 font-mono text-[11px]">
                <select
                  aria-label="Severity Filter"
                  value={sevFilter}
                  onChange={(e) => setSevFilter(e.target.value)}
                  className="rounded border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-1 text-slate-700 dark:text-slate-200"
                >
                  <option value="ALL">All Severities</option>
                  <option value="SEV-1">SEV-1</option>
                  <option value="SEV-2">SEV-2</option>
                  <option value="SEV-3">SEV-3</option>
                  <option value="UNATTRIBUTED">UNATTRIBUTED</option>
                </select>
                <select
                  aria-label="Status Filter"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="rounded border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-2 py-1 text-slate-700 dark:text-slate-200"
                >
                  <option value="ALL">All States</option>
                  <option value="ATTRIBUTED">ATTRIBUTED</option>
                  <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
                  <option value="AWAITING_APPROVAL">AWAITING_APPROVAL</option>
                  <option value="EXECUTING">EXECUTING</option>
                  <option value="VERIFYING">VERIFYING</option>
                  <option value="ESCALATED">ESCALATED</option>
                  <option value="RESOLVED">RESOLVED</option>
                </select>
              </div>
            </div>

            {initialLoading ? (
              <div className="space-y-2 py-2" aria-label="Loading incident queue">
                {[1, 2, 3].map((k) => (
                  <div key={k} className="h-20 rounded-lg bg-slate-100 dark:bg-slate-800 animate-pulse" />
                ))}
              </div>
            ) : (
              <div className="space-y-2 max-h-[680px] overflow-y-auto">
                {filteredIncidents.map((inc) => {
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
                          ? "border-emerald-500 bg-emerald-50/70 dark:bg-emerald-950/40"
                          : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/60 hover:border-slate-300 dark:hover:border-slate-700"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="font-mono text-xs font-bold text-slate-900 dark:text-slate-100">
                          {inc.id}
                        </span>
                        <ProvenanceBadge origin={inc.origin_badge} size="xs" />
                      </div>
                      <div className="text-xs font-medium text-slate-700 dark:text-slate-300 truncate">
                        {inc.service_id} · <span className="font-mono text-[11px] opacity-75">{inc.dataset_id}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1">
                        <SeverityBadge severity={inc.severity} />
                        <StatusBadge status={inc.status} />
                      </div>
                    </button>
                  );
                })}

                {incidents.length > 0 && filteredIncidents.length === 0 && (
                  <div className="rounded-lg border border-dashed border-slate-300 dark:border-slate-700 p-4 text-center text-xs text-slate-500 dark:text-slate-400 space-y-2">
                    <div>No incidents match the active filter criteria.</div>
                    <button
                      type="button"
                      onClick={() => {
                        setRawSearch("");
                        setDebouncedSearch("");
                        setSevFilter("ALL");
                        setStatusFilter("ALL");
                      }}
                      className="rounded border border-emerald-600 px-2.5 py-1 font-mono text-[11px] font-semibold text-emerald-700 dark:text-emerald-400"
                    >
                      Reset Filters
                    </button>
                  </div>
                )}

                {incidents.length === 0 && (
                  <div className="rounded-lg border border-dashed border-slate-200 dark:border-slate-800 p-4 text-center text-xs text-slate-500 dark:text-slate-400">
                    No incidents yet. Load Scenario A above or click any Quick Judge Demo preset.
                  </div>
                )}
              </div>
            )}
          </div>
        </aside>

        {/* Main Active Incident Workspace */}
        <div className="lg:col-span-9 space-y-4">
          {initialLoading ? (
            <div className="space-y-4">
              <div className="h-24 rounded-xl bg-slate-200/70 dark:bg-slate-800/70 animate-pulse" />
              <div className="h-64 rounded-xl bg-slate-200/70 dark:bg-slate-800/70 animate-pulse" />
              <div className="h-64 rounded-xl bg-slate-200/70 dark:bg-slate-800/70 animate-pulse" />
            </div>
          ) : activeIncident ? (
            <>
              {/* Active Incident Header Strip */}
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-base font-bold text-slate-900 dark:text-slate-100">
                      {activeIncident.id}
                    </span>
                    <SeverityBadge severity={activeIncident.severity} />
                    <StatusBadge status={activeIncident.status} />
                    <ProvenanceBadge origin={activeIncident.origin_badge} />
                    <span className="rounded border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 font-mono text-xs font-semibold text-slate-700 dark:text-slate-200">
                      Autonomy: {activeIncident.autonomy_level}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300">{activeIncident.severity_reason}</p>
                </div>

                <div className="flex flex-wrap gap-1.5 text-[11px] font-mono">
                  {activeIncident.blast_radius.affected_services.map((svc) => (
                    <span
                      key={svc}
                      className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700"
                    >
                      {svc}
                    </span>
                  ))}
                  {activeIncident.blast_radius.affected_merchants.map((m) => (
                    <span
                      key={m}
                      className="rounded bg-amber-50 dark:bg-amber-950/60 px-2 py-0.5 text-amber-900 dark:text-amber-300 border border-amber-300 dark:border-amber-700"
                    >
                      Merchant {m}
                    </span>
                  ))}
                </div>
              </div>

              <section
                aria-label="Plain-language incident summary"
                className="grid grid-cols-1 gap-3 rounded-xl border border-sky-200 dark:border-sky-800 bg-sky-50/60 dark:bg-sky-950/25 p-4 md:grid-cols-3"
              >
                <div className="space-y-1">
                  <div className="text-[11px] font-bold uppercase tracking-wide text-sky-800 dark:text-sky-300">
                    What is happening
                  </div>
                  <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-200">
                    {activeIncident.incident_recommended
                      ? `${activeIncident.service_id} is showing a service problem that may be visible to customers.`
                      : `${activeIncident.service_id} has an anomaly, but the customer-facing service level is not currently confirmed as breached.`}
                  </p>
                </div>
                <div className="space-y-1">
                  <div className="text-[11px] font-bold uppercase tracking-wide text-sky-800 dark:text-sky-300">
                    What we think is responsible
                  </div>
                  <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-200">
                    {activeIncident.attributed_cause
                      ? `${activeIncident.attributed_cause.object_kind} ${activeIncident.attributed_cause.object_name} changed ${activeIncident.attributed_cause.field_path}.`
                      : "The system does not have enough corroborated evidence to name a cause safely."}
                  </p>
                </div>
                <div className="space-y-1">
                  <div className="text-[11px] font-bold uppercase tracking-wide text-sky-800 dark:text-sky-300">
                    Recommended next step
                  </div>
                  <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-200">
                    {activeIncident.status === "NEEDS_REVIEW"
                      ? "Review the evidence gaps and confirm or correct the likely cause."
                      : activeIncident.status === "AWAITING_APPROVAL"
                        ? "Review the proposed repair, its safety checks, and approve only if the impact is acceptable."
                        : activeIncident.status === "VERIFYING"
                          ? "Confirm that both the underlying cause and customer-visible symptoms have recovered."
                          : activeIncident.status === "RESOLVED"
                            ? "The incident is resolved. Review and keep the final report."
                            : "Continue through the next highlighted lifecycle step below."}
                  </p>
                </div>
              </section>

              <IncidentLifecycleStepper
                incident={activeIncident}
                onUpdated={async (updated) => {
                  setFetchedIncident(updated);
                  await refreshAll();
                }}
              />

              <ServiceMeshTopology incident={activeIncident} />

              <SliTimelineChart key={`ts-${activeIncident.id}`} incident={activeIncident} />

              <div id="section-sli" className="scroll-mt-20">
                <SliMetricsPanel
                  key={`sli-${activeIncident.id}`}
                  incident={activeIncident}
                  onReloadIncident={async () => {
                    await refreshAll();
                  }}
                />
              </div>

              <div id="section-evidence" className="scroll-mt-20">
                <EvidenceExplorerPanel key={`ev-${activeIncident.id}`} incident={activeIncident} />
              </div>

              <div id="section-attribution" className="scroll-mt-20">
                <ReasoningAndAttributionPanel
                  key={`attr-${activeIncident.id}`}
                  incident={activeIncident}
                  onUpdated={async (updated) => {
                    setFetchedIncident(updated);
                    await refreshAll();
                  }}
                />
              </div>

              <div id="section-remediation" className="scroll-mt-20">
                <RemediationAndAuditPanel
                  key={`rem-${activeIncident.id}`}
                  incident={activeIncident}
                  onUpdated={async (updated) => {
                    setFetchedIncident(updated);
                    await refreshAll();
                  }}
                />
              </div>
            </>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900/90 p-10 text-center space-y-4">
              <div className="text-base font-bold text-slate-900 dark:text-slate-100">
                Select a Demo Scenario or Evaluate an Incident to Begin
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 max-w-lg mx-auto">
                Click <strong>Load Scenario A Now</strong> below (or pick any 1-Click Judge Demo preset above) to execute
                the full hexagonal pipeline: Observe → Correlate → Attribute → 5 Guardrails → GitOps PR Saga.
              </p>
              <div className="flex flex-wrap items-center justify-center gap-2.5">
                <button
                  type="button"
                  onClick={() => void loadAndEvaluateScenario()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500"
                >
                  <PlayCircle className="h-4 w-4" aria-hidden="true" />
                  Load Scenario A Now
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
