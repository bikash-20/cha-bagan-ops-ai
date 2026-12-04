"use client";

import React from "react";

export function ProvenanceBadge({
  origin,
  size = "sm",
}: {
  origin: string | undefined | null;
  size?: "xs" | "sm";
}) {
  const isMeasured = String(origin ?? "").toUpperCase() === "MEASURED";
  const pad = size === "xs" ? "px-1.5 py-0.5 text-[10px]" : "px-2 py-0.5 text-xs";
  if (isMeasured) {
    return (
      <span
        className={`inline-flex items-center gap-1 rounded border border-emerald-700/30 bg-emerald-50 font-mono font-semibold text-emerald-800 ${pad}`}
        title="Live OTLP / Prometheus / Loki / Tempo production telemetry"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
        [MEASURED]
      </span>
    );
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded border border-amber-600/40 bg-amber-50 font-mono font-semibold text-amber-900 ${pad}`}
      title="Synthetic telemetry from fixtures, fault injection, or simulated impact estimator"
    >
      <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
      [SIMULATED]
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    "SEV-1": "border-red-300 bg-red-50 text-red-800",
    "SEV-2": "border-amber-300 bg-amber-50 text-amber-800",
    "SEV-3": "border-sky-300 bg-sky-50 text-sky-800",
    UNATTRIBUTED: "border-slate-300 bg-slate-100 text-slate-700",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-xs font-semibold ${
        styles[severity] ?? "border-slate-300 bg-slate-100 text-slate-700"
      }`}
    >
      {severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    RESOLVED: "border-emerald-300 bg-emerald-50 text-emerald-800",
    VERIFYING: "border-teal-300 bg-teal-50 text-teal-800",
    EXECUTING: "border-indigo-300 bg-indigo-50 text-indigo-800",
    AWAITING_APPROVAL: "border-amber-300 bg-amber-50 text-amber-900",
    PLANNING: "border-sky-300 bg-sky-50 text-sky-800",
    ATTRIBUTED: "border-cyan-300 bg-cyan-50 text-cyan-800",
    NEEDS_REVIEW: "border-orange-300 bg-orange-50 text-orange-900",
    ESCALATED: "border-rose-300 bg-rose-50 text-rose-800",
    DETECTED: "border-slate-300 bg-slate-100 text-slate-700",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-xs font-semibold ${
        styles[status] ?? "border-slate-300 bg-slate-100 text-slate-700"
      }`}
    >
      {status}
    </span>
  );
}
