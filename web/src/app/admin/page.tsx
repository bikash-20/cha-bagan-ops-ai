"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, BarChart3, CheckCircle2, RefreshCw, Server, ShieldAlert } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface AdminTelemetry {
  instance_id: string;
  active_adapters: Record<string, string>;
  kill_switch: boolean;
  http: { total: number; errors_4xx: number; errors_5xx: number };
  endpoints: Array<{ endpoint: string; count: number; latest_ms: number; avg_ms: number; p95_ms: number }>;
  worker_heartbeats: Array<{ worker_id: string; last_beat_at: string; queue_depth: number; oldest_age_sec: number; status: string }>;
  outbox_queue: { pending_count: number; done_count: number; dead_letter_count: number; oldest_age_sec: number };
  alerts: Array<{ alert_id: string; alert_name: string; state: string; condition_text: string; observation_win: string; recovery_cond: string }>;
  circuit_breakers: Record<string, { name: string; state: string; consecutive_failures: number }>;
  security_feed: Array<{ event_id: string; incident_id: string; event_type: string; actor: string; note: string; timestamp: string }>;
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
  corrections: Array<{ correction_id: string; incident_id: string; signal_signature: string; rationale: string; actor: string }>;
}

export default function AdminTelemetryPage() {
  const [telemetry, setTelemetry] = useState<AdminTelemetry | null>(null);
  const [calibration, setCalibration] = useState<CalibrationSummary | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let active = true;
    async function loadData() {
      try {
        const [tel, cal] = await Promise.all([
          apiFetch<AdminTelemetry>("/api/v1/admin/telemetry"),
          apiFetch<CalibrationSummary>("/api/v1/calibration"),
        ]);
        if (!active) return;
        setTelemetry(tel);
        setCalibration(cal);
      } catch {
        // Ignore transient poll errors
      }
    }
    void loadData();
    const timer = setInterval(() => void loadData(), 3000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [tick]);

  return (
    <div className="mx-auto max-w-7xl px-4 py-5 space-y-5">
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-bold text-slate-900">Admin Telemetry, §14B Alerts &amp; R14 Calibration</h1>
          <p className="text-xs text-slate-500">
            Self-observability across API nodes, outbox worker, 14B alerts, R14 calibration metrics, and guardrail security events.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href="/metrics"
            target="_blank"
            rel="noreferrer"
            className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-1.5 font-mono text-xs font-semibold text-slate-800 hover:bg-slate-100"
          >
            Prometheus /metrics
          </a>
          <button
            type="button"
            onClick={() => setTick((t) => t + 1)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* §14B Alerts */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
          <AlertCircle className="h-4 w-4 text-emerald-700" />
          §14B Platform Operational Alerts (Firing &amp; Clearing)
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {(telemetry?.alerts ?? []).map((a) => {
            const firing = a.state === "FIRING";
            return (
              <div
                key={a.alert_id}
                className={`rounded-lg border p-3 space-y-1 ${
                  firing ? "border-rose-300 bg-rose-50" : "border-emerald-200 bg-emerald-50/40"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-slate-900">{a.alert_name}</span>
                  <span
                    className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[11px] font-bold ${
                      firing ? "bg-rose-700 text-white" : "bg-emerald-700 text-white"
                    }`}
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    {a.state}
                  </span>
                </div>
                <div className="text-xs text-slate-700">{a.condition_text}</div>
                <div className="font-mono text-[10px] text-slate-500">
                  Window: {a.observation_win} · Recovery: {a.recovery_cond}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* R14 Agent Calibration */}
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
          <BarChart3 className="h-4 w-4 text-emerald-700" />
          R14 Agent Calibration Metrics &amp; Operator Learning Loop
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 font-mono">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">Attribution Precision</div>
            <div className="text-lg font-bold text-slate-900">
              {((calibration?.metrics.attribution_precision ?? 1) * 100).toFixed(1)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">Correct Abstention</div>
            <div className="text-lg font-bold text-slate-900">
              {((calibration?.metrics.correct_abstention_rate ?? 1) * 100).toFixed(1)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">Evidence Path Validity</div>
            <div className="text-lg font-bold text-emerald-800">
              {((calibration?.metrics.evidence_path_validity ?? 1) * 100).toFixed(1)}%
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[11px] text-slate-500">Corrections Reused</div>
            <div className="text-lg font-bold text-slate-900">
              {calibration?.metrics.corrections_recorded ?? 0} / {calibration?.metrics.corrections_reused_events ?? 0}x
            </div>
          </div>
        </div>
      </section>

      {/* Node / Worker / Endpoint Latency & Security Feed */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Server className="h-4 w-4 text-emerald-700" />
              Node ({telemetry?.instance_id ?? "..."}) &amp; Worker Outbox
            </div>
            <span className="font-mono text-[11px] text-slate-500">
              Outbox pending={telemetry?.outbox_queue.pending_count ?? 0} · done={telemetry?.outbox_queue.done_count ?? 0}
            </span>
          </div>

          <div className="flex flex-wrap gap-2 font-mono text-[11px]">
            {Object.values(telemetry?.circuit_breakers ?? {}).map((cb) => (
              <span
                key={cb.name}
                className={`rounded border px-2 py-0.5 ${
                  cb.state === "OPEN" ? "border-rose-300 bg-rose-50 text-rose-800" : "border-slate-200 bg-slate-50 text-slate-700"
                }`}
              >
                CB {cb.name}: {cb.state}
              </span>
            ))}
          </div>

          <div className="max-h-56 overflow-y-auto">
            <table className="w-full text-left font-mono text-[11px]">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-1.5">Endpoint</th>
                  <th className="py-1.5 text-right">Count</th>
                  <th className="py-1.5 text-right">Latest</th>
                  <th className="py-1.5 text-right">P95 (ms)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(telemetry?.endpoints ?? []).map((ep) => (
                  <tr key={ep.endpoint}>
                    <td className="py-1 pr-2 truncate max-w-56">{ep.endpoint}</td>
                    <td className="py-1 text-right">{ep.count}</td>
                    <td className="py-1 text-right">{ep.latest_ms}</td>
                    <td className="py-1 text-right">{ep.p95_ms}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <ShieldAlert className="h-4 w-4 text-rose-700" />
            Security &amp; Guardrail Interception Feed ({telemetry?.security_feed.length ?? 0})
          </div>
          <div className="max-h-64 overflow-y-auto divide-y divide-slate-100 text-xs">
            {(telemetry?.security_feed ?? []).map((ev) => (
              <div key={ev.event_id} className="py-2 space-y-0.5">
                <div className="flex items-center justify-between font-mono text-[11px]">
                  <span className="font-bold text-rose-800">
                    {ev.event_type} · {ev.incident_id}
                  </span>
                  <span className="text-slate-500">{ev.actor}</span>
                </div>
                <div className="text-slate-700">{ev.note}</div>
              </div>
            ))}
            {(telemetry?.security_feed.length ?? 0) === 0 && (
              <div className="py-6 text-center text-slate-500">
                No security or guardrail rejections yet. Trigger Scenario Q or Replay Scenario R Faults in /ops.
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
