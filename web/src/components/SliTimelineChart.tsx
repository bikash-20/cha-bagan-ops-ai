"use client";

import React, { useEffect, useState } from "react";
import { GitCommit, LineChart } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { IncidentRecord, IncidentTimelineSeries } from "@/lib/types";
import { ProvenanceBadge } from "@/components/ProvenanceBadge";

export function SliTimelineChart({ incident }: { incident: IncidentRecord }) {
  const [series, setSeries] = useState<IncidentTimelineSeries | null>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    async function loadSeries() {
      try {
        const res = await apiFetch<IncidentTimelineSeries>(
          `/api/v1/incidents/${encodeURIComponent(incident.id)}/timeline-series`,
          { silentAuth: true },
        );
        if (active) setSeries(res);
      } catch {
        // Keep panel resilient if unavailable
      }
    }
    void loadSeries();
    return () => {
      active = false;
    };
  }, [incident.id]);

  const pts = series?.points ?? [];
  if (pts.length < 2) return null;

  const W = 780;
  const H = 165;
  const PAD_L = 40;
  const PAD_R = 42;
  const PAD_T = 22;
  const PAD_B = 26;
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;

  const maxErr = Math.max(0.05, ...pts.map((p) => Math.max(p.raw_error_rate, p.user_visible_error_rate)));
  const maxLat = Math.max(350, ...pts.map((p) => p.p99_latency_ms));

  const xAt = (i: number) => PAD_L + (i / Math.max(pts.length - 1, 1)) * plotW;
  const yErr = (rate: number) => PAD_T + plotH - Math.min(1, rate / maxErr) * plotH;
  const yLat = (ms: number) => PAD_T + plotH - Math.min(1, ms / maxLat) * plotH;

  const rawPath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yErr(p.raw_error_rate).toFixed(1)}`).join(" ");
  const uvPath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yErr(p.user_visible_error_rate).toFixed(1)}`).join(" ");
  const latPath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yLat(p.p99_latency_ms).toFixed(1)}`).join(" ");

  const startMs = new Date(pts[0].ts).getTime();
  const endMs = new Date(pts[pts.length - 1].ts).getTime();
  const spanMs = Math.max(endMs - startMs, 1);

  const activePoint = hoverIdx !== null && pts[hoverIdx] ? pts[hoverIdx] : pts[pts.length - 1];
  const isMeasured = String(incident.origin_badge).toUpperCase() === "MEASURED";

  return (
    <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <LineChart className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            Causal Telemetry Timeline &amp; Change-Event Correlation ({series?.resolution})
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-3 font-mono text-[10px] text-slate-600 dark:text-slate-400">
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 bg-rose-500 inline-block" aria-hidden="true" />
            User-Visible Err %
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 bg-amber-400 inline-block" aria-hidden="true" />
            Raw Proxy Err %
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-0.5 w-3 bg-sky-400 inline-block" aria-hidden="true" />
            P99 Latency (ms)
          </span>
          <ProvenanceBadge origin={incident.origin_badge} size="xs" />
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-[#0b101b] p-2">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-label="Incident error rate, P99 latency, and causal change marker timeline"
          className="w-full min-w-[640px] h-auto"
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Horizontal grid lines */}
          {[0, 0.5, 1].map((frac) => {
            const y = PAD_T + plotH - frac * plotH;
            return (
              <g key={frac}>
                <line x1={PAD_L} y1={y} x2={W - PAD_R} y2={y} stroke="#334155" strokeWidth="0.6" strokeDasharray="3 3" opacity="0.55" />
                <text x={PAD_L - 5} y={y + 3} textAnchor="end" fontSize="8.5" fontFamily="monospace" fill="#94a3b8">
                  {(frac * maxErr * 100).toFixed(0)}%
                </text>
                <text x={W - PAD_R + 5} y={y + 3} textAnchor="start" fontSize="8.5" fontFamily="monospace" fill="#38bdf8">
                  {(frac * maxLat).toFixed(0)}ms
                </text>
              </g>
            );
          })}

          {/* Scrape gaps & Counter reset bands (R8) */}
          {pts.map((p, i) => {
            const x = xAt(i);
            const bandW = Math.max(6, plotW / pts.length);
            return (
              <g key={`diag-${i}`}>
                {p.scrape_gap && (
                  <g>
                    <rect x={x - bandW / 2} y={PAD_T} width={bandW} height={plotH} fill="#f59e0b" opacity="0.22" />
                    <text x={x} y={PAD_T + 10} textAnchor="middle" fontSize="7.5" fontFamily="monospace" fill="#fbbf24">
                      GAP
                    </text>
                  </g>
                )}
                {p.counter_reset && (
                  <g>
                    <line x1={x} y1={PAD_T} x2={x} y2={PAD_T + plotH} stroke="#38bdf8" strokeWidth="1.2" strokeDasharray="2 2" />
                    <text x={x} y={PAD_T + 19} textAnchor="middle" fontSize="7.5" fontFamily="monospace" fill="#38bdf8">
                      RESET
                    </text>
                  </g>
                )}
              </g>
            );
          })}

          {/* Causal ChangeEvent Markers */}
          {(series?.change_markers ?? []).map((mk, idx) => {
            const mkMs = new Date(mk.synced_at ?? mk.occurred_at).getTime();
            const clampedFrac = Math.min(0.96, Math.max(0.04, (mkMs - startMs) / spanMs));
            const mx = PAD_L + clampedFrac * plotW;
            const color = mk.is_attributed_cause ? "#f43f5e" : mk.is_emergency ? "#a855f7" : "#64748b";
            return (
              <g key={`${mk.id}-${idx}`}>
                <line x1={mx} y1={PAD_T - 4} x2={mx} y2={PAD_T + plotH} stroke={color} strokeWidth={mk.is_attributed_cause ? 1.8 : 1.1} strokeDasharray="4 2" />
                <rect x={mx - 28} y={4} width="56" height="13" rx="3" fill={color} />
                <text x={mx} y={13} textAnchor="middle" fontSize="8" fontWeight="bold" fontFamily="monospace" fill="#ffffff">
                  {mk.id.slice(0, 8)}
                </text>
              </g>
            );
          })}

          {/* Series paths */}
          <path d={latPath} fill="none" stroke="#38bdf8" strokeWidth="1.4" opacity="0.8" />
          <path d={rawPath} fill="none" stroke="#f59e0b" strokeWidth="1.6" strokeDasharray="4 3" />
          <path
            d={uvPath}
            fill="none"
            stroke="#f43f5e"
            strokeWidth="2.3"
            strokeDasharray={isMeasured ? undefined : "6 2"}
          />

          {/* Interactive hover columns */}
          {pts.map((p, i) => {
            const x = xAt(i);
            const colW = plotW / pts.length;
            return (
              <g key={`hit-${i}`} onMouseEnter={() => setHoverIdx(i)} className="cursor-crosshair">
                <rect x={x - colW / 2} y={PAD_T} width={colW} height={plotH} fill="transparent" />
                {hoverIdx === i && (
                  <>
                    <line x1={x} y1={PAD_T} x2={x} y2={PAD_T + plotH} stroke="#e2e8f0" strokeWidth="0.9" />
                    <circle cx={x} cy={yErr(p.user_visible_error_rate)} r="3.5" fill="#f43f5e" />
                    <circle cx={x} cy={yLat(p.p99_latency_ms)} r="3" fill="#38bdf8" />
                  </>
                )}
              </g>
            );
          })}

          {/* X-axis timestamps */}
          {[0, Math.floor(pts.length / 2), pts.length - 1].map((idx) => (
            <text
              key={`lbl-${idx}`}
              x={xAt(idx)}
              y={H - 7}
              textAnchor={idx === 0 ? "start" : idx === pts.length - 1 ? "end" : "middle"}
              fontSize="8.5"
              fontFamily="monospace"
              fill="#94a3b8"
            >
              {pts[idx].label}
            </text>
          ))}
        </svg>
      </div>

      {/* Live Point Inspector + Change Event Legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 px-3 py-1.5 font-mono text-[11px]">
        <div className="flex flex-wrap items-center gap-3 text-slate-700 dark:text-slate-300">
          <span>
            Bucket <strong>{activePoint.label}</strong>
          </span>
          <span className="text-rose-600 dark:text-rose-400">
            User Err: <strong>{(activePoint.user_visible_error_rate * 100).toFixed(2)}%</strong>
          </span>
          <span className="text-amber-700 dark:text-amber-300">
            Raw Err: <strong>{(activePoint.raw_error_rate * 100).toFixed(2)}%</strong>
          </span>
          <span className="text-sky-600 dark:text-sky-400">
            P99: <strong>{activePoint.p99_latency_ms.toFixed(0)} ms</strong>
          </span>
          <span className="text-slate-500">Reqs: {activePoint.requests}</span>
        </div>

        {(series?.change_markers ?? []).filter((m) => m.is_attributed_cause).map((m) => (
          <span
            key={m.id}
            className="inline-flex items-center gap-1 rounded bg-rose-500/15 border border-rose-500/30 px-2 py-0.5 text-[10px] font-bold text-rose-700 dark:text-rose-300"
          >
            <GitCommit className="h-3 w-3" aria-hidden="true" />
            Attributed Pin: {m.id} ({m.summary})
          </span>
        ))}
      </div>
    </section>
  );
}
