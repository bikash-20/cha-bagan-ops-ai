"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ArrowRight, Flame, Loader2, ShieldAlert, Zap } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import type { IncidentRecord, TransactionCounts } from "@/lib/types";
import { ProvenanceBadge, SeverityBadge, StatusBadge } from "@/components/ProvenanceBadge";
import { useOps } from "@/components/OpsContext";

const FAULT_TYPES = [
  { id: "100_percent_failure", label: "100% Failure Rate", desc: "Immediate 503 burst across target service", badge: "UO" },
  { id: "increased_latency", label: "High Latency Spike", desc: "Slow upstream spans > 1,400ms (p99 breach)", badge: "UT" },
  { id: "service_unavailable", label: "Service Unavailable", desc: "Upstream host ejection & health failure", badge: "UH" },
  { id: "tx_failure", label: "Transaction Failure", desc: "Merchant settlement & charge processing failure", badge: "UO" },
];

export default function FaultInjectionConsolePage() {
  const { services, incidents, datasets, refreshAll, setBanner } = useOps();
  const [serviceId, setServiceId] = useState("payments-api");
  const [merchantId, setMerchantId] = useState("M-1007");
  const [faultType, setFaultType] = useState("tx_failure");
  const [durationMinutes, setDurationMinutes] = useState(2);
  const [rps, setRps] = useState(12);
  const [injecting, setInjecting] = useState(false);

  const simulatedDatasets = datasets.filter((d) => d.source_kind === "fault_injection");
  const simulatedIncidents = incidents.filter((i) => i.transactions !== null);

  const totals: TransactionCounts = simulatedIncidents.reduce(
    (acc, inc) => ({
      pending: acc.pending + (inc.transactions?.pending ?? 0),
      stuck: acc.stuck + (inc.transactions?.stuck ?? 0),
      failed: acc.failed + (inc.transactions?.failed ?? 0),
      recovered: acc.recovered + (inc.transactions?.recovered ?? 0),
    }),
    { pending: 0, stuck: 0, failed: 0, recovered: 0 },
  );

  async function handleInject(e: React.FormEvent) {
    e.preventDefault();
    setInjecting(true);
    try {
      const res = await apiFetch<{
        dataset: { dataset_id: string; origin_badge: string; transactions: TransactionCounts };
        evaluation: { incident: IncidentRecord };
      }>("/api/v1/simulate/fault", {
        method: "POST",
        body: JSON.stringify({
          service_id: serviceId,
          fault_type: faultType,
          merchant_id: merchantId.trim() || null,
          duration_minutes: durationMinutes,
          rps,
        }),
      });
      await refreshAll();
      setBanner(
        "error",
        `[SIMULATED] Injected ${faultType} on ${serviceId} -> created ${res.evaluation.incident.id} (${res.evaluation.incident.severity})`,
      );
    } catch (err) {
      const msg = err instanceof ApiError ? `[${err.status} ${err.code}] ${err.detail || err.message}` : "Fault injection failed";
      setBanner("error", msg);
    } finally {
      setInjecting(false);
    }
  }

  return (
    <div className="mx-auto max-w-7xl px-4 py-5 space-y-5">
      {/* Unmistakable [SIMULATED] Isolation Notice */}
      <div className="rounded-xl border border-amber-400/70 bg-amber-50 p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-3">
          <ShieldAlert className="h-5 w-5 text-amber-800 shrink-0 mt-0.5" />
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-bold text-amber-950">Fault Injection &amp; Chaos Simulation Console</h1>
              <ProvenanceBadge origin="SIMULATED" />
            </div>
            <p className="text-xs text-amber-900 mt-0.5">
              Synthetic failures injected here carry strict <strong className="font-mono">[SIMULATED]</strong> provenance,
              isolated from live <strong className="font-mono">[MEASURED]</strong> OTLP/Prometheus production telemetry while sharing real-time incident state with <span className="font-mono">/ops</span>.
            </p>
          </div>
        </div>
        <Link
          href="/ops"
          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-950"
        >
          Open Operations Dashboard
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Injection Controls */}
        <form onSubmit={(e) => void handleInject(e)} className="lg:col-span-5 rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-4">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Flame className="h-4 w-4 text-amber-700" />
            Configure Synthetic Failure Scenario
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1" htmlFor="sim-svc">
                Target Service
              </label>
              <select
                id="sim-svc"
                value={serviceId}
                onChange={(e) => setServiceId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-mono"
              >
                {services.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.id} ({s.owning_team})
                  </option>
                ))}
                {services.length === 0 && <option value="payments-api">payments-api</option>}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1" htmlFor="sim-merchant">
                Merchant Filter (Optional)
              </label>
              <input
                id="sim-merchant"
                type="text"
                value={merchantId}
                onChange={(e) => setMerchantId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono"
                placeholder="e.g. M-1007"
              />
            </div>
          </div>

          <div>
            <div className="text-xs font-semibold text-slate-700 mb-1.5">Failure Mode</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {FAULT_TYPES.map((ft) => {
                const selected = faultType === ft.id;
                return (
                  <button
                    key={ft.id}
                    type="button"
                    onClick={() => setFaultType(ft.id)}
                    className={`rounded-lg border p-2.5 text-left transition-colors ${
                      selected
                        ? "border-amber-600 bg-amber-50/70"
                        : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-900">{ft.label}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold">{ft.badge}</span>
                    </div>
                    <div className="text-[11px] text-slate-600 mt-0.5">{ft.desc}</div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1" htmlFor="sim-dur">
                Duration: {durationMinutes} min
              </label>
              <input
                id="sim-dur"
                type="range"
                min={1}
                max={15}
                value={durationMinutes}
                onChange={(e) => setDurationMinutes(Number(e.target.value))}
                className="w-full"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1" htmlFor="sim-rps">
                Traffic Rate: {rps} req/s
              </label>
              <input
                id="sim-rps"
                type="range"
                min={1}
                max={50}
                value={rps}
                onChange={(e) => setRps(Number(e.target.value))}
                className="w-full"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={injecting}
            className="w-full flex items-center justify-center gap-2 rounded-lg bg-amber-600 px-4 py-2 text-xs font-bold text-white hover:bg-amber-700 disabled:opacity-50"
          >
            {injecting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Zap className="h-4 w-4" />}
            Inject Controlled Fault &amp; Evaluate Incident
          </button>
        </form>

        {/* Live Real-Time Transaction Telemetry & Triggered Simulated Incidents */}
        <div className="lg:col-span-7 space-y-4">
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900">Real-Time Simulated Transaction Counts</h2>
              <ProvenanceBadge origin="SIMULATED" size="xs" />
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 font-mono">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-[11px] text-slate-500">PENDING</div>
                <div className="mt-0.5 text-xl font-bold tabular-nums text-slate-900">{totals.pending}</div>
              </div>
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                <div className="text-[11px] text-amber-800">STUCK</div>
                <div className="mt-0.5 text-xl font-bold tabular-nums text-amber-900">{totals.stuck}</div>
              </div>
              <div className="rounded-lg border border-red-200 bg-red-50 p-3">
                <div className="text-[11px] text-red-800">FAILED</div>
                <div className="mt-0.5 text-xl font-bold tabular-nums text-red-700">{totals.failed}</div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3">
                <div className="text-[11px] text-emerald-800">RECOVERED</div>
                <div className="mt-0.5 text-xl font-bold tabular-nums text-emerald-800">{totals.recovered}</div>
              </div>
            </div>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900">
                Simulated Fault Incidents ({simulatedIncidents.length} incidents · {simulatedDatasets.length} datasets)
              </h2>
            </div>

            <div className="divide-y divide-slate-100">
              {[...simulatedIncidents].reverse().map((inc) => (
                <div key={inc.id} className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-xs font-bold text-slate-900">{inc.id}</span>
                      <span className="text-xs font-medium text-slate-700">{inc.service_id}</span>
                      <SeverityBadge severity={inc.severity} />
                      <StatusBadge status={inc.status} />
                      <ProvenanceBadge origin={inc.origin_badge} size="xs" />
                    </div>
                    <div className="font-mono text-[11px] text-slate-500">
                      failed={inc.transactions?.failed ?? 0} · stuck={inc.transactions?.stuck ?? 0} · recovered={inc.transactions?.recovered ?? 0}
                    </div>
                  </div>
                  <Link
                    href={`/ops?incident=${inc.id}`}
                    className="inline-flex items-center gap-1 rounded-md border border-emerald-700 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-900 hover:bg-emerald-100"
                  >
                    Inspect &amp; Remediate
                    <ArrowRight className="h-3 w-3" />
                  </Link>
                </div>
              ))}
              {simulatedIncidents.length === 0 && (
                <div className="py-6 text-center text-xs text-slate-500">
                  No synthetic faults injected yet. Submit the form on the left to stream synthetic telemetry and create a live incident.
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
