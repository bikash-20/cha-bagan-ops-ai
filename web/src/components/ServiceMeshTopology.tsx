"use client";

import React, { useState } from "react";
import { Network } from "lucide-react";
import type { IncidentRecord } from "@/lib/types";

interface NodeSpec {
  id: string;
  label: string;
  team: string;
  x: number;
  y: number;
  edgePath: boolean;
}

const MESH_NODES: NodeSpec[] = [
  { id: "gateway-edge", label: "gateway-edge", team: "TEAM-PLATFORM", x: 95, y: 125, edgePath: true },
  { id: "payments-api", label: "payments-api", team: "TEAM-PAYMENTS", x: 300, y: 125, edgePath: true },
  { id: "ledger-service", label: "ledger-service", team: "TEAM-LEDGER", x: 535, y: 55, edgePath: true },
  { id: "kyc-service", label: "kyc-service", team: "TEAM-RISK", x: 535, y: 125, edgePath: true },
  { id: "fx-rates-service", label: "fx-rates-service", team: "TEAM-PLATFORM", x: 535, y: 195, edgePath: true },
  { id: "ledger-postgres", label: "ledger-postgres", team: "DATA-TIER", x: 745, y: 55, edgePath: true },
  { id: "fx-rates-cache", label: "fx-rates-cache", team: "OFF-EDGE", x: 745, y: 135, edgePath: false },
  { id: "settlement-service", label: "settlement-svc", team: "OFF-EDGE", x: 745, y: 190, edgePath: false },
  { id: "notification-service", label: "notification-svc", team: "OFF-EDGE", x: 745, y: 242, edgePath: false },
];

const MESH_EDGES: Array<{ from: string; to: string; targetMatch: string }> = [
  { from: "gateway-edge", to: "payments-api", targetMatch: "payments-api" },
  { from: "payments-api", to: "ledger-service", targetMatch: "ledger-service" },
  { from: "payments-api", to: "kyc-service", targetMatch: "kyc-service" },
  { from: "payments-api", to: "fx-rates-service", targetMatch: "fx-rates-service" },
  { from: "ledger-service", to: "ledger-postgres", targetMatch: "ledger-postgres" },
];

export function ServiceMeshTopology({ incident }: { incident?: IncidentRecord | null }) {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const claim = incident?.attributed_cause ?? null;
  const affectedSet = new Set(incident?.blast_radius?.affected_services ?? []);
  const topFlags = Object.entries(incident?.correlation?.response_flag_counts ?? {})
    .sort((a, b) => b[1] - a[1])
    .map(([f, c]) => `${f}:${c}`);

  const rootNodeId = (() => {
    if (!claim) return null;
    if (claim.object_kind === "DatabasePool") return "ledger-postgres";
    const obj = claim.object_name.toLowerCase();
    for (const n of MESH_NODES) {
      if (obj.includes(n.id)) return n.id;
    }
    if (obj.includes("ratelimit")) return "payments-api";
    return incident?.service_id ?? null;
  })();

  const selectedNode = MESH_NODES.find((n) => n.id === (selectedNodeId ?? rootNodeId ?? "payments-api"));

  return (
    <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Network className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
            How services connect
          </h2>
          {incident?.blast_radius?.mesh_mode && (
            <span className="rounded border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-700 dark:text-slate-300">
              Network: {incident.blast_radius.mesh_mode}
            </span>
          )}
          {(incident?.blast_radius?.alert_storm_services_count ?? 0) > 1 && (
            <span className="rounded border border-purple-300 dark:border-purple-700 bg-purple-50 dark:bg-purple-950/60 px-2 py-0.5 font-mono text-[10px] font-bold text-purple-900 dark:text-purple-300">
              Alert Storm Deduplicated: {incident?.blast_radius.alert_storm_services_count} alerts → 1 Root Incident
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3 font-mono text-[10px] text-slate-600 dark:text-slate-400">
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500" aria-hidden="true" />
            Likely cause
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-amber-500" aria-hidden="true" />
            Affected service
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" aria-hidden="true" />
            Healthy service
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full bg-slate-400" aria-hidden="true" />
            Background service
          </span>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-[#0b101b] p-2">
        <svg
          viewBox="0 0 860 280"
          role="img"
          aria-label="Kolapata Pay Service Mesh Topology Diagram"
          className="w-full min-w-[680px] h-auto"
        >
          <defs>
            <marker id="arrow-ok" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981" />
            </marker>
            <marker id="arrow-err" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#f43f5e" />
            </marker>
            <marker id="arrow-warn" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b" />
            </marker>
          </defs>

          {/* Off-edge isolation boundary box */}
          <rect
            x="668"
            y="102"
            width="178"
            height="168"
            rx="10"
            fill="none"
            stroke="#64748b"
            strokeWidth="1.2"
            strokeDasharray="4 4"
            opacity="0.55"
          />
          <text x="678" y="117" fontSize="10.5" fontFamily="monospace" fill="#94a3b8">
            BACKGROUND SERVICES
          </text>

          {/* Edges */}
          {MESH_EDGES.map((edge) => {
            const from = MESH_NODES.find((n) => n.id === edge.from)!;
            const to = MESH_NODES.find((n) => n.id === edge.to)!;
            const isFailingHop =
              rootNodeId === edge.to ||
              (rootNodeId === "ledger-postgres" && edge.to === "ledger-service") ||
              (affectedSet.has(edge.from) && affectedSet.has(edge.to) && incident?.incident_recommended);
            const isCallerImpact =
              !isFailingHop && edge.from === "gateway-edge" && Boolean(incident?.incident_recommended);

            const stroke = isFailingHop ? "#f43f5e" : isCallerImpact ? "#f59e0b" : "#10b981";
            const marker = isFailingHop
              ? "url(#arrow-err)"
              : isCallerImpact
                ? "url(#arrow-warn)"
                : "url(#arrow-ok)";

            return (
              <g key={`${edge.from}-${edge.to}`}>
                <line
                  x1={from.x + 62}
                  y1={from.y}
                  x2={to.x - 64}
                  y2={to.y}
                  stroke={stroke}
                  strokeWidth={isFailingHop ? 2.6 : 1.7}
                  strokeDasharray={isFailingHop ? "6 4" : undefined}
                  markerEnd={marker}
                  opacity={isFailingHop || isCallerImpact ? 0.95 : 0.6}
                />
                {isFailingHop && topFlags.length > 0 && edge.from === "payments-api" && (
                  <g transform={`translate(${(from.x + to.x) / 2 - 26}, ${(from.y + to.y) / 2 - 11})`}>
                    <rect width="54" height="16" rx="4" fill="#881337" stroke="#fb7185" strokeWidth="0.8" />
                    <text x="27" y="11" textAnchor="middle" fontSize="10" fontFamily="monospace" fill="#ffe4e6">
                      {topFlags[0]}
                    </text>
                  </g>
                )}
              </g>
            );
          })}

          {/* Nodes */}
          {MESH_NODES.map((node) => {
            const isRoot = rootNodeId === node.id;
            const isAffected = !isRoot && affectedSet.has(node.id) && Boolean(incident);
            const isSelected = selectedNode?.id === node.id;

            const fill = !node.edgePath
              ? "#1e293b"
              : isRoot
                ? "#4c0519"
                : isAffected
                  ? "#451a03"
                  : "#064e3b";
            const stroke = !node.edgePath
              ? "#475569"
              : isRoot
                ? "#f43f5e"
                : isAffected
                  ? "#f59e0b"
                  : "#10b981";

            return (
              <g
                key={node.id}
                transform={`translate(${node.x - 60}, ${node.y - 22})`}
                onClick={() => setSelectedNodeId(node.id)}
                className="cursor-pointer"
                role="button"
                tabIndex={0}
                aria-label={`Inspect service node ${node.label}`}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelectedNodeId(node.id);
                  }
                }}
              >
                {isRoot && (
                  <rect
                    x="-4"
                    y="-4"
                    width="128"
                    height="52"
                    rx="11"
                    fill="none"
                    stroke="#f43f5e"
                    strokeWidth="1.5"
                    strokeDasharray="3 3"
                  />
                )}
                <rect
                  width="120"
                  height="44"
                  rx="8"
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSelected ? 2.5 : 1.5}
                />
                <text x="60" y="19" textAnchor="middle" fontSize="12" fontWeight="bold" fontFamily="monospace" fill="#f8fafc">
                  {node.label}
                </text>
                <text x="60" y="34" textAnchor="middle" fontSize="10" fontFamily="monospace" fill="#cbd5e1">
                  {isRoot ? "LIKELY CAUSE" : isAffected ? "AFFECTED" : node.team}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {selectedNode && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 px-3 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono font-bold text-slate-900 dark:text-slate-100">{selectedNode.id}</span>
            <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">({selectedNode.team})</span>
            {rootNodeId === selectedNode.id && claim ? (
              <span className="min-w-0 max-w-full break-all rounded border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-rose-700 dark:text-rose-300">
                Fault: {claim.object_kind}/{claim.object_name} · {claim.field_path} ({claim.previous_value ?? "?"} →{" "}
                {claim.current_value ?? "?"})
              </span>
            ) : affectedSet.has(selectedNode.id) ? (
              <span className="rounded bg-amber-500/15 border border-amber-500/40 px-2 py-0.5 font-mono text-[11px] text-amber-800 dark:text-amber-300">
                Caller observing downstream errors — healthy pods, do NOT restart caller
              </span>
            ) : !selectedNode.edgePath ? (
              <span className="min-w-0 max-w-full break-all font-mono text-[11px] text-slate-500 dark:text-slate-400">
                Off-edge background workload — isolated from gateway-edge 30d error budget (R1.5)
              </span>
            ) : (
              <span className="font-mono text-[11px] text-emerald-700 dark:text-emerald-400">
                Healthy edge-path participant
              </span>
            )}
          </div>
          {incident?.blast_radius?.affected_routes && incident.blast_radius.affected_routes.length > 0 && (
            <span className="min-w-0 max-w-full break-all font-mono text-[11px] text-slate-500 dark:text-slate-400">
              Routes: {incident.blast_radius.affected_routes.join(", ")}
            </span>
          )}
        </div>
      )}
    </section>
  );
}
