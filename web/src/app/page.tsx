"use client";

import React from "react";
import Link from "next/link";
import { Activity, ArrowRight, Cpu, Flame, Network, ShieldCheck } from "lucide-react";
import { ProvenanceBadge, SeverityBadge, StatusBadge } from "@/components/ProvenanceBadge";
import { useOps } from "@/components/OpsContext";

export default function OverviewPage() {
  const { services, incidents, activePersona, reasoningStatus, activeAdapters, killSwitch } = useOps();
  const simCount = incidents.filter((i) => i.origin_badge !== "MEASURED").length;
  const measCount = incidents.filter((i) => i.origin_badge === "MEASURED").length;
  const ollama = reasoningStatus?.providers?.ollama;

  return (
    <div className="mx-auto max-w-7xl px-4 py-6 space-y-6">
      {/* Hero Summary */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div className="max-w-2xl space-y-2">
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-900">
            <ShieldCheck className="h-3.5 w-3.5" />
            R1–R17 Verified · Bounded Agent Under Human Control
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            CHA-BAGAN OPS AI · Incident Command Center
          </h1>
          <p className="text-sm text-slate-600">
            Evidence-backed service-mesh incident commander for Kolapata Pay. Distinguishes true user-visible SLO burn from retry amplification, enforces 5 external guardrails, and safeguards GitOps PR remediations against controller contention.
          </p>
        </div>

        <div className="flex flex-wrap gap-3">
          <Link
            href="/ops"
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-800 shadow-xs"
          >
            <Activity className="h-4 w-4" />
            Operations Dashboard (/ops)
            <ArrowRight className="h-4 w-4" />
          </Link>
          <Link
            href="/simulate"
            className="inline-flex items-center gap-2 rounded-lg border border-amber-400 bg-amber-50 px-4 py-2.5 text-sm font-semibold text-amber-950 hover:bg-amber-100"
          >
            <Flame className="h-4 w-4 text-amber-700" />
            Fault Injection (/simulate)
          </Link>
        </div>
      </section>

      {/* Platform Health KPIs */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Active Incidents</div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-slate-900">{incidents.length}</div>
          <div className="mt-1 flex items-center gap-2 text-[11px] font-mono">
            <span className="text-amber-800">{simCount} [SIMULATED]</span>
            <span className="text-slate-300">·</span>
            <span className="text-emerald-800">{measCount} [MEASURED]</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
            <Cpu className="h-3.5 w-3.5" />
            Reasoning Cascade
          </div>
          <div className="mt-1 text-sm font-bold text-slate-900">
            {ollama?.reachable ? `Ollama (${ollama.model})` : "Rules Fallback Ready"}
          </div>
          <div className="mt-1 font-mono text-[11px] text-slate-500">
            Order: ollama → openrouter → grok → rules
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Active RBAC Operator</div>
          <div className="mt-1 text-sm font-bold text-slate-900">{activePersona?.display_name ?? "Loading..."}</div>
          <div className="mt-1 font-mono text-[11px] text-emerald-800">
            {activePersona?.role} · {activePersona?.team}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="text-xs font-medium text-slate-500">Autonomy &amp; Remediation Mode</div>
          <div className="mt-1 font-mono text-sm font-bold text-slate-900">
            {killSwitch ? "L0 KILL SWITCH ENGAGED" : "L1 Suggest (Human Gate)"}
          </div>
          <div className="mt-1 font-mono text-[11px] text-slate-500">
            adapter={activeAdapters.remediation ?? "simulated"} · metrics={activeAdapters.metrics ?? "fixture"}
          </div>
        </div>
      </section>

      {/* Service Mesh Topology Grid */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Network className="h-4 w-4 text-emerald-700" />
            Kolapata Pay Service Mesh (8 Services)
          </div>
          <span className="font-mono text-[11px] text-slate-500">Edge-path &amp; Team Ownership Boundaries</span>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {services.map((svc) => {
            const count = incidents.filter((i) => i.service_id === svc.id).length;
            return (
              <div key={svc.id} className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-slate-900">{svc.id}</span>
                  <span
                    className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                      svc.edge_path ? "bg-emerald-100 text-emerald-900" : "bg-slate-200 text-slate-700"
                    }`}
                  >
                    {svc.edge_path ? "EDGE" : "OFF-EDGE"}
                  </span>
                </div>
                <div className="text-xs text-slate-600">{svc.name}</div>
                <div className="flex items-center justify-between pt-1 font-mono text-[10px] text-slate-500">
                  <span>{svc.owning_team}</span>
                  <span>{count} incident(s)</span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Recent Incidents Table */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <h2 className="text-sm font-bold text-slate-900">Shared Incident Queue</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-[11px] uppercase text-slate-500 font-mono">
                <th className="py-2 pr-3">ID</th>
                <th className="py-2 pr-3">Service</th>
                <th className="py-2 pr-3">Provenance</th>
                <th className="py-2 pr-3">Severity</th>
                <th className="py-2 pr-3">Lifecycle</th>
                <th className="py-2 pr-3">User Error %</th>
                <th className="py-2 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {[...incidents].reverse().map((inc) => (
                <tr key={inc.id}>
                  <td className="py-2 pr-3 font-mono font-bold text-slate-900">{inc.id}</td>
                  <td className="py-2 pr-3 font-mono text-slate-700">{inc.service_id}</td>
                  <td className="py-2 pr-3">
                    <ProvenanceBadge origin={inc.origin_badge} size="xs" />
                  </td>
                  <td className="py-2 pr-3">
                    <SeverityBadge severity={inc.severity} />
                  </td>
                  <td className="py-2 pr-3">
                    <StatusBadge status={inc.status} />
                  </td>
                  <td className="py-2 pr-3 font-mono tabular-nums">
                    {(inc.sli_summary.user_visible_error_rate * 100).toFixed(2)}%
                  </td>
                  <td className="py-2 text-right">
                    <Link
                      href={`/ops?incident=${inc.id}`}
                      className="inline-flex items-center gap-1 rounded border border-emerald-700 px-2 py-0.5 font-semibold text-emerald-800 hover:bg-emerald-50"
                    >
                      Open
                      <ArrowRight className="h-3 w-3" />
                    </Link>
                  </td>
                </tr>
              ))}
              {incidents.length === 0 && (
                <tr>
                  <td colSpan={7} className="py-6 text-center text-slate-500">
                    No active incidents yet. Head to <Link href="/ops" className="underline text-emerald-800">/ops</Link> or <Link href="/simulate" className="underline text-amber-800">/simulate</Link> to evaluate scenarios or inject a fault.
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
