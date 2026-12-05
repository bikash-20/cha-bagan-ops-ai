"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Activity,
  ArrowRight,
  Cpu,
  Flame,
  Loader2,
  PlayCircle,
} from "lucide-react";
import { ProvenanceBadge, SeverityBadge, StatusBadge } from "@/components/ProvenanceBadge";
import { ServiceMeshTopology } from "@/components/ServiceMeshTopology";
import { DEMO_PRESETS, type DemoPreset, useOps } from "@/components/OpsContext";

const scenarioCopy: Record<string, { title: string; description: string }> = {
  "scen-a": {
    title: "Separate retries from customer errors",
    description: "See how retry traffic can make an outage look worse than it is.",
  },
  "scen-f": {
    title: "Protect a recent human change",
    description: "Review a repair that could overwrite an operator's recent update.",
  },
  "scen-g": {
    title: "Recover through a pull request",
    description: "Create a safe, reviewable fix that works with GitOps.",
  },
  "var-conflict": {
    title: "Keep unrelated changes safe",
    description: "Revert one bad setting without losing a newer emergency change.",
  },
  "scen-p": {
    title: "See when evidence is missing",
    description: "Review an incident the system cannot safely explain yet.",
  },
  "scen-q": {
    title: "Block unsafe incident instructions",
    description: "See how untrusted instructions are stopped before analysis.",
  },
  "scen-r": {
    title: "Test the safety checks",
    description: "Run the decision through the full set of safety controls.",
  },
};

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

  const activeIncidents = incidents.filter((incident) => incident.status !== "RESOLVED");
  const simulatedCount = activeIncidents.filter((incident) => incident.origin_badge !== "MEASURED").length;
  const measuredCount = activeIncidents.length - simulatedCount;
  const ollama = reasoningStatus?.providers?.ollama;
  const latestIncident = incidents.at(-1) ?? null;

  async function launchPreset(preset: DemoPreset) {
    setBusyId(preset.id);
    try {
      const incident = await runDemoPreset(preset);
      if (incident) router.push(`/ops?incident=${incident.id}`);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="mx-auto max-w-[1440px] space-y-7 px-4 py-8 sm:px-6">
      <section className="rounded-2xl border border-teal-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:p-8">
        <div className="max-w-3xl space-y-4">
          <h1 className="text-slate-950 dark:text-white">Service health at a glance</h1>
          <p className="max-w-2xl text-base leading-7 text-slate-600 dark:text-slate-300">
            See what is affected, understand the likely cause, and choose a safe next step.
          </p>
          <div className="flex flex-wrap gap-3 pt-2">
            <Link
              href="/ops"
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-emerald-700 px-5 py-3 text-base font-semibold text-white hover:bg-emerald-600"
            >
              <Activity className="h-5 w-5" aria-hidden="true" />
              Review incidents
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
            <Link
              href="/simulate"
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-5 py-3 text-base font-semibold text-amber-950 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100 dark:hover:bg-amber-900/50"
            >
              <Flame className="h-5 w-5" aria-hidden="true" />
              Run a simulation
            </Link>
          </div>
        </div>
      </section>

      <section aria-label="Current platform status" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-sm font-medium text-slate-600 dark:text-slate-300">Open incidents</div>
          <div className="mt-2 text-3xl font-bold tabular-nums text-slate-950 dark:text-white">
            {initialLoading ? "—" : activeIncidents.length}
          </div>
          <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-sm">
            <span className="text-amber-800 dark:text-amber-300">{simulatedCount} simulated</span>
            <span className="text-emerald-800 dark:text-emerald-300">{measuredCount} measured</span>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-600 dark:text-slate-300">
            <Cpu className="h-4 w-4" aria-hidden="true" />
            Incident analysis
          </div>
          <div className="mt-2 text-xl font-bold text-slate-950 dark:text-white">
            {ollama?.reachable ? "AI-assisted analysis" : "Reliable analysis"}
          </div>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
            {ollama?.reachable ? "AI service connected · rules fallback available" : "Rules-based analysis is active"}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-sm font-medium text-slate-600 dark:text-slate-300">Signed-in operator</div>
          <div className="mt-2 text-xl font-bold text-slate-950 dark:text-white">
            {activePersona?.display_name ?? "Loading operator"}
          </div>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
            {activePersona ? `${activePersona.role.replaceAll("_", " ")} · ${activePersona.team}` : "Operator details"}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-sm font-medium text-slate-600 dark:text-slate-300">Repair permissions</div>
          <div className="mt-2 text-xl font-bold text-slate-950 dark:text-white">
            {killSwitch ? "Emergency stop is on" : "Operator approval required"}
          </div>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
            {killSwitch
              ? "Automated repair actions are paused."
              : activeAdapters.remediation === "git_pr"
                ? "Repairs use a reviewable pull request."
                : "Repairs are simulated; approval is still required."}
          </p>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="font-bold text-slate-950 dark:text-white">Try a guided scenario</h2>
            <p className="mt-1 text-base text-slate-600 dark:text-slate-400">
              Choose a situation to see how the incident workflow responds.
            </p>
          </div>
          <Link href="/ops" className="inline-flex items-center gap-2 text-sm font-semibold text-emerald-800 hover:underline dark:text-emerald-300">
            All scenarios
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>

        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {DEMO_PRESETS.slice(0, 6).map((preset) => {
            const busy = busyId === preset.id;
            const copy = scenarioCopy[preset.id] ?? { title: preset.title, description: preset.subtitle };
            return (
              <button
                key={preset.id}
                type="button"
                disabled={busyId !== null}
                onClick={() => void launchPreset(preset)}
                className="group flex min-h-36 items-start justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 text-left hover:border-emerald-500 hover:shadow-sm disabled:opacity-60 dark:border-slate-800 dark:bg-slate-900"
              >
                <span className="space-y-2">
                  <span className="block text-base font-bold text-slate-950 dark:text-white">{copy.title}</span>
                  <span className="block text-sm leading-6 text-slate-600 dark:text-slate-400">{copy.description}</span>
                </span>
                {busy ? (
                  <Loader2 className="mt-1 h-5 w-5 shrink-0 animate-spin text-emerald-600" aria-label="Loading scenario" />
                ) : (
                  <PlayCircle className="mt-1 h-5 w-5 shrink-0 text-slate-400 group-hover:text-emerald-600" aria-hidden="true" />
                )}
              </button>
            );
          })}
        </div>
      </section>

      <ServiceMeshTopology incident={latestIncident} />

      <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="font-bold text-slate-950 dark:text-white">Services</h2>
            <p className="mt-1 text-base text-slate-600 dark:text-slate-400">
              Service owners and incident counts
            </p>
          </div>
          <span className="text-sm font-medium text-slate-600 dark:text-slate-400">{services.length} services</span>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {services.map((service) => {
            const count = incidents.filter((incident) => incident.service_id === service.id).length;
            return (
              <article
                key={service.id}
                className="rounded-xl border border-slate-200 bg-slate-50 p-4 transition-colors hover:border-emerald-400 dark:border-slate-800 dark:bg-slate-950/50"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold text-slate-950 dark:text-white">{service.name}</h3>
                  <span className={`rounded-full px-2.5 py-1 text-sm font-semibold ${
                    service.edge_path
                      ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-300"
                      : "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-300"
                  }`}>
                    {service.edge_path ? "Customer path" : "Background"}
                  </span>
                </div>
                <p className="mt-2 break-all font-mono text-sm text-slate-600 dark:text-slate-400">{service.id}</p>
                <div className="mt-3 flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-3 text-sm text-slate-600 dark:border-slate-800 dark:text-slate-400">
                  <span>{service.owning_team.replaceAll("_", " ")}</span>
                  <span>{count} {count === 1 ? "incident" : "incidents"}</span>
                </div>
              </article>
            );
          })}
        </div>
      </section>

      <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="font-bold text-slate-950 dark:text-white">Recent incidents</h2>
            <p className="mt-1 text-base text-slate-600 dark:text-slate-400">
              Review severity, status, and customer impact
            </p>
          </div>
          <Link href="/ops" className="inline-flex items-center gap-2 text-sm font-semibold text-emerald-800 hover:underline dark:text-emerald-300">
            Open incident workspace
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[700px] text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-sm font-semibold text-slate-600 dark:border-slate-800 dark:text-slate-300">
                <th scope="col" className="py-3 pr-4">Incident</th>
                <th scope="col" className="py-3 pr-4">Service</th>
                <th scope="col" className="py-3 pr-4">Data source</th>
                <th scope="col" className="py-3 pr-4">Severity</th>
                <th scope="col" className="py-3 pr-4">Status</th>
                <th scope="col" className="py-3 pr-4">Customer errors</th>
                <th scope="col" className="py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {[...incidents].reverse().map((incident) => (
                <tr key={incident.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                  <td className="py-3 pr-4 font-mono font-semibold text-slate-950 dark:text-white">{incident.id}</td>
                  <td className="py-3 pr-4 font-mono">{incident.service_id}</td>
                  <td className="py-3 pr-4"><ProvenanceBadge origin={incident.origin_badge} /></td>
                  <td className="py-3 pr-4"><SeverityBadge severity={incident.severity} /></td>
                  <td className="py-3 pr-4"><StatusBadge status={incident.status} /></td>
                  <td className="py-3 pr-4 tabular-nums">
                    {(incident.sli_summary.user_visible_error_rate * 100).toFixed(2)}%
                  </td>
                  <td className="py-3 text-right">
                    <Link
                      href={`/ops?incident=${incident.id}`}
                      className="inline-flex min-h-10 items-center gap-1 rounded-lg border border-emerald-700 px-3 py-2 font-semibold text-emerald-800 hover:bg-emerald-50 dark:text-emerald-300 dark:hover:bg-emerald-950"
                    >
                      Review
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    </Link>
                  </td>
                </tr>
              ))}
              {incidents.length === 0 && (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-base text-slate-600 dark:text-slate-400">
                    No incidents yet. Run a guided scenario or open the incident workspace.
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
