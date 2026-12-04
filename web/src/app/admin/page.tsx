"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, BarChart3, CheckCircle2, RefreshCw, Server, ShieldAlert } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";

interface AdminTelemetry {
  instance_id: string;
  active_adapters: Record<string, string>;
  kill_switch: boolean;
  http: { total: number; errors_4xx: number; errors_5xx: number };
  endpoints: Array<{ endpoint: string; count: number; latest_ms: number; avg_ms: number; p95_ms: number }>;
  worker_heartbeats: Array<{
    worker_id: string;
    last_beat_at: string;
    queue_depth: number;
    oldest_age_sec: number;
    status: string;
  }>;
  outbox_queue: { pending_count: number; done_count: number; dead_letter_count: number; oldest_age_sec: number };
  alerts: Array<{
    alert_id: string;
    alert_name: string;
    state: string;
    condition_text: string;
    observation_win: string;
    recovery_cond: string;
    evidence_json?: Record<string, unknown>;
  }>;
  circuit_breakers: Record<string, { name: string; state: string; consecutive_failures: number }>;
  security_feed: Array<{
    event_id: string;
    incident_id: string;
    event_type: string;
    actor: string;
    note: string;
    timestamp: string;
  }>;
}

interface CalibrationSummary {
  metrics: {
    total_incidents: number;
    attributed_count: number;
    abstained_count: number;
    attribution_precision: number;
    correct_abstention_rate: number;
    evidence_path_validity: number;
    corrections_recorded: number;
    corrections_reused_events: number;
  };
  corrections: Array<{
    correction_id: string;
    incident_id: string;
    signal_signature: string;
    rationale: string;
    actor: string;
  }>;
}

export default function AdminTelemetryPage() {
  const [telemetry, setTelemetry] = useState<AdminTelemetry | null>(null);
  const [calibration, setCalibration] = useState<CalibrationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let active = true;
    async function loadData() {
      try {
        const [tel, cal] = await Promise.all([
          apiFetch<AdminTelemetry>("/api/v1/admin/telemetry", { silentAuth: true }),
          apiFetch<CalibrationSummary>("/api/v1/calibration", { silentAuth: true }),
        ]);
        if (!active) return;
        setTelemetry(tel);
        setCalibration(cal);
        setErrorMsg(null);
      } catch (err) {
        if (active) {
          setErrorMsg(err instanceof ApiError ? err.message : "Failed to poll admin telemetry");
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void loadData();
    const timer = setInterval(() => {
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        void loadData();
      }
    }, 3500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [tick]);

  return (
    <div className="mx-auto max-w-7xl px-4 py-5 space-y-5">
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-bold text-slate-900 dark:text-slate-100">
            Admin Self-Observability (R13), §14B Alerts &amp; R14 Calibration
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Meta-OTel metrics across HA API nodes, PostgreSQL SKIP LOCKED outbox worker, 4 operational alerts, R14
            calibration, and guardrail interceptions.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href="/metrics"
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 px-3 py-1.5 font-mono text-xs font-semibold text-slate-800 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            Prometheus /metrics
          </a>
          <button
            type="button"
            onClick={() => setTick((t) => t + 1)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-xl border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-xs text-rose-900 dark:text-rose-200 flex items-center justify-between">
          <span>{errorMsg}</span>
          <button
            type="button"
            onClick={() => setTick((t) => t + 1)}
            className="rounded border border-rose-500 px-2.5 py-0.5 font-mono text-[11px] font-bold"
          >
            Retry
          </button>
        </div>
      )}

      {/* §14B Alerts */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
          <AlertCircle className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          §14B Platform Operational Alerts (Firing &amp; Clearing)
        </div>
        {loading ? (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {[1, 2, 3, 4].map((k) => (
              <div key={k} className="h-24 rounded-lg bg-slate-100 dark:bg-slate-800 animate-pulse" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {(telemetry?.alerts ?? []).map((a) => {
              const firing = a.state === "FIRING";
              return (
                <div
                  key={a.alert_id}
                  className={`rounded-lg border p-3 space-y-1 ${
                    firing
                      ? "border-rose-400 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/50"
                      : "border-emerald-200 dark:border-emerald-800/60 bg-emerald-50/40 dark:bg-emerald-950/25"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-bold text-slate-900 dark:text-slate-100">
                      {a.alert_name}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[11px] font-bold ${
                        firing ? "bg-rose-600 text-white" : "bg-emerald-600 text-white"
                      }`}
                    >
                      <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      {a.state}
                    </span>
                  </div>
                  <div className="text-xs text-slate-700 dark:text-slate-300">{a.condition_text}</div>
                  <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
                    Window: {a.observation_win} · Recovery: {a.recovery_cond}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* R14 Agent Calibration */}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
          <BarChart3 className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          R14 Agent Calibration Metrics &amp; Operator Learning Loop
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 font-mono">
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Attribution Precision</div>
            <div className="text-lg font-bold text-slate-900 dark:text-slate-100">
              {((calibration?.metrics.attribution_precision ?? 1) * 100).toFixed(1)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Correct Abstention</div>
            <div className="text-lg font-bold text-slate-900 dark:text-slate-100">
              {((calibration?.metrics.correct_abstention_rate ?? 1) * 100).toFixed(1)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Evidence Path Validity</div>
            <div className="text-lg font-bold text-emerald-700 dark:text-emerald-400">
              {((calibration?.metrics.evidence_path_validity ?? 1) * 100).toFixed(1)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Corrections Saved / Reused</div>
            <div className="text-lg font-bold text-slate-900 dark:text-slate-100">
              {calibration?.metrics.corrections_recorded ?? 0} / {calibration?.metrics.corrections_reused_events ?? 0}x
            </div>
          </div>
        </div>

        {(calibration?.corrections.length ?? 0) > 0 && (
          <div className="rounded-lg border border-purple-200 dark:border-purple-800/70 bg-purple-50/40 dark:bg-purple-950/25 p-2.5 space-y-1 text-xs">
            <div className="font-mono text-[10px] font-bold uppercase text-purple-800 dark:text-purple-300">
              Persisted Operator Corrections (Influence Subsequent Attribution &amp; Reasoning)
            </div>
            {calibration?.corrections.slice(-5).map((c) => (
              <div key={c.correction_id} className="font-mono text-[11px] text-slate-700 dark:text-slate-300">
                <strong>{c.correction_id}</strong> ({c.incident_id} · sig={c.signal_signature}) by {c.actor}:{" "}
                {c.rationale}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Node / Worker / Endpoint Latency & Security Feed */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
              <Server className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
              Node ({telemetry?.instance_id ?? "..."}) &amp; Worker Outbox
            </div>
            <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
              pending={telemetry?.outbox_queue.pending_count ?? 0} · done={telemetry?.outbox_queue.done_count ?? 0} ·
              dlq={telemetry?.outbox_queue.dead_letter_count ?? 0}
            </span>
          </div>

          <div className="flex flex-wrap gap-2 font-mono text-[11px]">
            {Object.values(telemetry?.circuit_breakers ?? {}).map((cb) => (
              <span
                key={cb.name}
                className={`rounded border px-2 py-0.5 ${
                  cb.state === "OPEN"
                    ? "border-rose-300 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/60 text-rose-800 dark:text-rose-300"
                    : "border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-700 dark:text-slate-300"
                }`}
              >
                CB {cb.name}: {cb.state}
              </span>
            ))}
          </div>

          <div className="max-h-56 overflow-y-auto">
            <table className="w-full text-left font-mono text-[11px]">
              <thead>
                <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400">
                  <th className="py-1.5">Endpoint</th>
                  <th className="py-1.5 text-right">Count</th>
                  <th className="py-1.5 text-right">Latest</th>
                  <th className="py-1.5 text-right">P95 (ms)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {(telemetry?.endpoints ?? []).map((ep) => (
                  <tr key={ep.endpoint}>
                    <td className="py-1 pr-2 truncate max-w-56 text-slate-800 dark:text-slate-200">{ep.endpoint}</td>
                    <td className="py-1 text-right text-slate-600 dark:text-slate-300">{ep.count}</td>
                    <td className="py-1 text-right text-slate-600 dark:text-slate-300">{ep.latest_ms}</td>
                    <td className="py-1 text-right text-slate-600 dark:text-slate-300">{ep.p95_ms}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
            <ShieldAlert className="h-4 w-4 text-rose-600 dark:text-rose-400" aria-hidden="true" />
            Security &amp; Guardrail Interception Feed ({telemetry?.security_feed.length ?? 0})
          </div>
          <div className="max-h-64 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 text-xs">
            {(telemetry?.security_feed ?? []).map((ev) => (
              <div key={ev.event_id} className="py-2 space-y-0.5">
                <div className="flex items-center justify-between font-mono text-[11px]">
                  <span className="font-bold text-rose-700 dark:text-rose-400">
                    {ev.event_type} · {ev.incident_id}
                  </span>
                  <span className="text-slate-500 dark:text-slate-400">{ev.actor}</span>
                </div>
                <div className="text-slate-700 dark:text-slate-300">{ev.note}</div>
              </div>
            ))}
            {(telemetry?.security_feed.length ?? 0) === 0 && (
              <div className="py-6 text-center text-slate-500 dark:text-slate-400">
                No security or guardrail rejections yet. Trigger Scenario Q or Replay Scenario R Faults in /ops.
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
