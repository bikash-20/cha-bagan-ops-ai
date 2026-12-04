"use client";

import React from "react";

export function ProvenanceBadge({
  origin,
  size = "sm",
  isEstimate = false,
}: {
  origin: string | undefined | null;
  size?: "xs" | "sm";
  isEstimate?: boolean;
}) {
  const isMeasured = String(origin ?? "").toUpperCase() === "MEASURED" && !isEstimate;
  const pad = size === "xs" ? "px-1.5 py-0.5 text-[10px]" : "px-2 py-0.5 text-xs";
  if (isMeasured) {
    return (
      <span
        className={`inline-flex items-center gap-1 rounded border border-emerald-600/40 dark:border-emerald-500/40 bg-emerald-50 dark:bg-emerald-950/60 font-mono font-semibold text-emerald-800 dark:text-emerald-300 whitespace-nowrap ${pad}`}
        title="Live OTLP / Prometheus / Loki / Tempo production telemetry"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
        [MEASURED]
      </span>
    );
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded border border-dashed border-amber-600/60 dark:border-amber-500/50 bg-amber-50 dark:bg-amber-950/50 font-mono font-semibold text-amber-900 dark:text-amber-300 whitespace-nowrap ${pad}`}
      title={
        isEstimate
          ? "Deterministic pre-approval impact estimate — distinct from measured telemetry"
          : "Synthetic telemetry from fixtures, fault injection, or simulated impact estimator"
      }
    >
      <span className="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden="true" />
      {isEstimate ? "[SIMULATED ESTIMATE]" : "[SIMULATED]"}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    "SEV-1":
      "border-red-300 dark:border-red-500/50 bg-red-50 dark:bg-red-950/60 text-red-800 dark:text-red-300",
    "SEV-2":
      "border-amber-300 dark:border-amber-500/50 bg-amber-50 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300",
    "SEV-3":
      "border-sky-300 dark:border-sky-500/50 bg-sky-50 dark:bg-sky-950/60 text-sky-800 dark:text-sky-300",
    UNATTRIBUTED:
      "border-slate-300 dark:border-slate-600 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-xs font-semibold whitespace-nowrap ${
        styles[severity] ?? styles.UNATTRIBUTED
      }`}
    >
      {severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    RESOLVED:
      "border-emerald-300 dark:border-emerald-500/50 bg-emerald-50 dark:bg-emerald-950/60 text-emerald-800 dark:text-emerald-300",
    VERIFYING:
      "border-teal-300 dark:border-teal-500/50 bg-teal-50 dark:bg-teal-950/60 text-teal-800 dark:text-teal-300",
    EXECUTING:
      "border-indigo-300 dark:border-indigo-500/50 bg-indigo-50 dark:bg-indigo-950/60 text-indigo-800 dark:text-indigo-300",
    AWAITING_APPROVAL:
      "border-amber-300 dark:border-amber-500/50 bg-amber-50 dark:bg-amber-950/60 text-amber-900 dark:text-amber-300",
    PLANNING:
      "border-sky-300 dark:border-sky-500/50 bg-sky-50 dark:bg-sky-950/60 text-sky-800 dark:text-sky-300",
    ATTRIBUTED:
      "border-cyan-300 dark:border-cyan-500/50 bg-cyan-50 dark:bg-cyan-950/60 text-cyan-800 dark:text-cyan-300",
    NEEDS_REVIEW:
      "border-orange-300 dark:border-orange-500/50 bg-orange-50 dark:bg-orange-950/60 text-orange-900 dark:text-orange-300",
    ESCALATED:
      "border-rose-300 dark:border-rose-500/50 bg-rose-50 dark:bg-rose-950/60 text-rose-800 dark:text-rose-300",
    DETECTED:
      "border-slate-300 dark:border-slate-600 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 font-mono text-xs font-semibold whitespace-nowrap ${
        styles[status] ?? styles.DETECTED
      }`}
    >
      {status}
    </span>
  );
}
