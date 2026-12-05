"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Activity, ArrowRight, Cpu, Flame, Loader2, PlayCircle, ShieldCheck, Sparkles } from "lucide-react";
import { ProvenanceBadge, SeverityBadge, StatusBadge } from "@/components/ProvenanceBadge";
import { ServiceMeshTopology } from "@/components/ServiceMeshTopology";
import { DEMO_PRESETS, type DemoPreset, useOps } from "@/components/OpsContext";

export default function OverviewPage() {
  const router = useRouter();
  const {
    services,
    incidents,
    activePersona,
    reasoningStatus,
    activeAdapters,
    killSwitch,
    initialLoading,
    runDemoPreset,
  } = useOps();
  const [busyId, setBusyId] = useState<string | null>(null);

  const simCount = incidents.filter((i) => i.origin_badge !== "MEASURED").length;
  const measCount = incidents.filter((i) => i.origin_badge === "MEASURED").length;
  const ollama = reasoningStatus?.providers?.ollama;
  const latestIncident = incidents.length > 0 ? incidents[incidents.length - 1] : null;

  async function launchPreset(preset: DemoPreset) {
    setBusyId(preset.id);
    try {
      const inc = await runDemoPreset(preset);
      if (inc) {
        router.push(`/ops?incident=${inc.id}`);
      }
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 space-y-6">
      {/* Hero Summary */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-6 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div className="max-w-2xl space-y-2">
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-300 dark:border-emerald-700/60 bg-emerald-50 dark:bg-emerald-950/60 px-3 py-1 text-xs font-semibold text-emerald-900 dark:text-emerald-300">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            R1–R17 Verified · Hexagonal Core · 5 Code Guardrails · GitOps PR Saga
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
            Understand the outage. Act safely. Recover with confidence.
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-300">
            CHA-BAGAN OPS AI connects service-health signals, identifies the most likely cause, and gives operators
            a clear next step. It separates real customer impact from misleading alerts and blocks unsafe changes
            before a human approves the repair.
          </p>
        </div>

        <div className="flex flex-wrap gap-3">
          <Link
            href="/ops"
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-500 shadow-xs"
          >
            <Activity className="h-4 w-4" aria-hidden="true" />
            Operations Workbench (/ops)
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
          <div className="flex flex-wrap gap-3">
            <Link
              href="/simulate"
              className="inline-flex items-center gap-2 rounded-lg border border-amber-400 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/50 px-4 py-2.5 text-sm font-semibold text-amber-950 dark:text-amber-200 hover:bg-amber-100 dark:hover:bg-amber-900/50"
            >
              <Flame className="h-4 w-4 text-amber-600 dark:text-amber-400" aria-hidden="true" />
              Fault Simulator (/simulate)
            </Link>
            <Link
              href="/demo"
              className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/60 bg-emerald-50 px-4 py-2.5 text-sm font-semibold text-emerald-950 hover:bg-emerald-100 dark:bg-emerald-950/50 dark:text-emerald-200 dark:hover:bg-emerald-900/50"
            >
              <Activity className="h-4 w-4" aria-hidden="true" />
              End-to-End Demo
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </section>

      {/* Platform Health KPIs */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Active Incidents</div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-100">
            {initialLoading ? "—" : incidents.length}
          </div>
          <div className="mt-1 flex items-center gap-2 text-[11px] font-mono">
            <span className="text-amber-700 dark:text-amber-300">{simCount} [SIMULATED]</span>
            <span className="text-slate-300 dark:text-slate-700">·</span>
            <span className="text-emerald-700 dark:text-emerald-400">{measCount} [MEASURED]</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500 dark:text-slate-400">
            <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
            Reasoning Cascade
          </div>
          <div className="mt-1 text-sm font-bold text-slate-900 dark:text-slate-100">
            {ollama?.reachable ? `Ollama (${ollama.model})` : "Rules Fallback Ready"}
          </div>
          <div className="mt-1 font-mono text-[11px] text-slate-500 dark:text-slate-400">
            ollama → openrouter → grok → rules
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Active RBAC Operator</div>
          <div className="mt-1 text-sm font-bold text-slate-900 dark:text-slate-100">
            {activePersona?.display_name ?? "Authenticating..."}
          </div>
          <div className="mt-1 font-mono text-[11px] text-emerald-700 dark:text-emerald-400">
            {activePersona?.role} · {activePersona?.team}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">Autonomy &amp; Remediation</div>
          <div className="mt-1 font-mono text-sm font-bold text-slate-900 dark:text-slate-100">
            {killSwitch ? "L0 KILL SWITCH ENGAGED" : "L1 Suggest (Human Gate)"}
          </div>
          <div className="mt-1 font-mono text-[11px] text-slate-500 dark:text-slate-400">
            remediation={activeAdapters.remediation ?? "simulated"} · metrics={activeAdapters.metrics ?? "fixture"}
          </div>
        </div>
      </section>

      {/* 1-Click Judge Demo Launchpad */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
            <Sparkles className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            1-Click Judge Verification Scenarios (A–R)
          </div>
          <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
            Evaluates real telemetry &amp; opens interactive incident workbench
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {DEMO_PRESETS.slice(0, 6).map((preset) => {
            const busy = busyId === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                disabled={busyId !== null}
                onClick={() => void launchPreset(preset)}
                className="group text-left rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3.5 hover:border-emerald-500/70 transition-colors space-y-1.5 disabled:opacity-50"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 font-mono text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                    {preset.badge}
                  </span>
                  {busy ? (
                    <Loader2 className="h-4 w-4 animate-spin text-emerald-500" aria-hidden="true" />
                  ) : (
                    <PlayCircle className="h-4 w-4 text-slate-400 group-hover:text-emerald-500 transition-colors" aria-hidden="true" />
                  )}
                </div>
                <div className="text-xs font-bold text-slate-900 dark:text-slate-100">{preset.title}</div>
                <p className="text-[11px] leading-snug text-slate-600 dark:text-slate-400">{preset.subtitle}</p>
              </button>
            );
          })}
        </div>
      </section>

      {/* Interactive Service Mesh Topology */}
      <ServiceMeshTopology incident={latestIncident} />

      {/* Service Directory Cards */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            Service Directory &amp; Edge Budget Scope ({services.length} Challenge Services)
          </h2>
          <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
            Team Ownership &amp; Edge-Path Isolation
          </span>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {services.map((svc) => {
            const count = incidents.filter((i) => i.service_id === svc.id).length;
            return (
              <div
                key={svc.id}
                className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-3 space-y-1"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-slate-900 dark:text-slate-100">{svc.id}</span>
                  <span
                    className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                      svc.edge_path
                        ? "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300"
                        : "bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-400"
                    }`}
                  >
                    {svc.edge_path ? "EDGE" : "OFF-EDGE"}
                  </span>
                </div>
                <div className="text-xs text-slate-600 dark:text-slate-300">{svc.name}</div>
                <div className="flex items-center justify-between pt-1 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                  <span>{svc.owning_team}</span>
                  <span>{count} incident(s)</span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Recent Incidents Table */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
        <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">Shared Incident Queue</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 text-[11px] uppercase text-slate-500 dark:text-slate-400 font-mono">
                <th className="py-2 pr-3">ID</th>
                <th className="py-2 pr-3">Service</th>
                <th className="py-2 pr-3">Provenance</th>
                <th className="py-2 pr-3">Severity</th>
                <th className="py-2 pr-3">Lifecycle</th>
                <th className="py-2 pr-3">User Error %</th>
                <th className="py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {[...incidents].reverse().map((inc) => (
                <tr key={inc.id}>
                  <td className="py-2 pr-3 font-mono font-bold text-slate-900 dark:text-slate-100">{inc.id}</td>
                  <td className="py-2 pr-3 font-mono text-slate-700 dark:text-slate-300">{inc.service_id}</td>
                  <td className="py-2 pr-3">
                    <ProvenanceBadge origin={inc.origin_badge} size="xs" />
                  </td>
                  <td className="py-2 pr-3">
                    <SeverityBadge severity={inc.severity} />
                  </td>
                  <td className="py-2 pr-3">
                    <StatusBadge status={inc.status} />
                  </td>
                  <td className="py-2 pr-3 font-mono tabular-nums text-slate-800 dark:text-slate-200">
                    {(inc.sli_summary.user_visible_error_rate * 100).toFixed(2)}%
                  </td>
                  <td className="py-2 text-right">
                    <Link
                      href={`/ops?incident=${inc.id}`}
                      className="inline-flex items-center gap-1 rounded border border-emerald-600 px-2.5 py-0.5 font-semibold text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/60"
                    >
                      Open
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  </td>
                </tr>
              ))}
              {incidents.length === 0 && (
                <tr>
                  <td colSpan={7} className="py-6 text-center text-slate-500 dark:text-slate-400">
                    No active incidents yet. Click any <strong>1-Click Judge Verification Scenario</strong> card above or
                    open{" "}
                    <Link href="/ops" className="underline text-emerald-700 dark:text-emerald-400">
                      /ops
                    </Link>
                    .
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
