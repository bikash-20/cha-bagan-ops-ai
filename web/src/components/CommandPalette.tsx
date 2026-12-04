"use client";

import React, { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Activity,
  Command,
  Flame,
  Home,
  Moon,
  OctagonAlert,
  PlayCircle,
  Search,
  Server,
  Sun,
  UserCheck,
  X,
} from "lucide-react";
import { DEMO_PRESETS, useOps } from "@/components/OpsContext";

export function CommandPalette() {
  const router = useRouter();
  const {
    commandOpen,
    setCommandOpen,
    personas,
    incidents,
    killSwitch,
    theme,
    toggleTheme,
    switchPersona,
    toggleKillSwitch,
    runDemoPreset,
  } = useOps();
  const [query, setQuery] = useState("");

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    const all: Array<{
      id: string;
      group: string;
      label: string;
      hint: string;
      icon: React.ReactNode;
      run: () => void | Promise<void>;
    }> = [
      {
        id: "nav-ops",
        group: "Navigation",
        label: "Go to Operations Dashboard (/ops)",
        hint: "Triage, Attribution, Guardrails & GitOps Saga",
        icon: <Activity className="h-3.5 w-3.5 text-emerald-500" aria-hidden="true" />,
        run: () => router.push("/ops"),
      },
      {
        id: "nav-sim",
        group: "Navigation",
        label: "Go to Fault Injection Console (/simulate)",
        hint: "Inject synthetic [SIMULATED] traffic & failures",
        icon: <Flame className="h-3.5 w-3.5 text-amber-500" aria-hidden="true" />,
        run: () => router.push("/simulate"),
      },
      {
        id: "nav-adm",
        group: "Navigation",
        label: "Go to Admin Telemetry & §14B Alerts (/admin)",
        hint: "Outbox worker, circuit breakers, R14 calibration",
        icon: <Server className="h-3.5 w-3.5 text-sky-500" aria-hidden="true" />,
        run: () => router.push("/admin"),
      },
      {
        id: "nav-home",
        group: "Navigation",
        label: "Go to Executive Overview (/)",
        hint: "Service mesh topology & live KPIs",
        icon: <Home className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />,
        run: () => router.push("/"),
      },
      {
        id: "act-theme",
        group: "Controls",
        label: `Switch to ${theme === "dark" ? "Light" : "Dark"} Theme`,
        hint: "Toggle high-contrast operator palette",
        icon:
          theme === "dark" ? (
            <Sun className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
          ) : (
            <Moon className="h-3.5 w-3.5 text-indigo-500" aria-hidden="true" />
          ),
        run: () => toggleTheme(),
      },
      {
        id: "act-ks",
        group: "Controls",
        label: killSwitch ? "Release Global L0 Kill Switch" : "Engage Global L0 Kill Switch",
        hint: "Requires PLATFORM_ENGINEER or PLATFORM_ADMIN",
        icon: <OctagonAlert className="h-3.5 w-3.5 text-rose-500" aria-hidden="true" />,
        run: () => toggleKillSwitch(!killSwitch),
      },
    ];

    for (const preset of DEMO_PRESETS) {
      all.push({
        id: `preset-${preset.id}`,
        group: "1-Click Judge Demo Scenarios",
        label: preset.title,
        hint: preset.badge,
        icon: <PlayCircle className="h-3.5 w-3.5 text-emerald-500" aria-hidden="true" />,
        run: async () => {
          const inc = await runDemoPreset(preset);
          if (inc) router.push(`/ops?incident=${inc.id}`);
        },
      });
    }

    for (const p of personas) {
      all.push({
        id: `persona-${p.persona_id}`,
        group: "Switch RBAC Persona",
        label: `${p.display_name}`,
        hint: `${p.role} · ${p.team}`,
        icon: <UserCheck className="h-3.5 w-3.5 text-cyan-500" aria-hidden="true" />,
        run: () => switchPersona(p.persona_id),
      });
    }

    for (const inc of [...incidents].reverse().slice(0, 8)) {
      all.push({
        id: `inc-${inc.id}`,
        group: "Jump to Incident",
        label: `${inc.id} · ${inc.service_id}`,
        hint: `${inc.severity} · ${inc.status} · [${inc.origin_badge}]`,
        icon: <Activity className="h-3.5 w-3.5 text-emerald-500" aria-hidden="true" />,
        run: () => router.push(`/ops?incident=${inc.id}`),
      });
    }

    if (!q) return all;
    return all.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.hint.toLowerCase().includes(q) ||
        item.group.toLowerCase().includes(q),
    );
  }, [incidents, killSwitch, personas, query, router, runDemoPreset, switchPersona, theme, toggleKillSwitch, toggleTheme]);

  if (!commandOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/65 backdrop-blur-xs px-4 pt-20"
      role="dialog"
      aria-modal="true"
      aria-label="Operator Command Palette"
      onClick={() => setCommandOpen(false)}
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-slate-200 dark:border-slate-800 px-3.5 py-2.5">
          <Command className="h-4 w-4 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
          <Search className="h-4 w-4 text-slate-400" aria-hidden="true" />
          <input
            type="text"
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search scenarios, incidents, RBAC personas, or commands..."
            aria-label="Search commands"
            className="flex-1 bg-transparent text-sm text-slate-900 dark:text-slate-100 placeholder:text-slate-400 focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setCommandOpen(false)}
            aria-label="Close command palette"
            className="rounded p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-96 overflow-y-auto p-2 space-y-1">
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setCommandOpen(false);
                setQuery("");
                void item.run();
              }}
              className="w-full flex items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-xs hover:bg-emerald-50 dark:hover:bg-slate-800/90 transition-colors"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                {item.icon}
                <div className="truncate">
                  <span className="font-semibold text-slate-900 dark:text-slate-100">{item.label}</span>
                  <span className="ml-2 text-[10px] text-slate-400 uppercase font-mono">{item.group}</span>
                </div>
              </div>
              <span className="shrink-0 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                {item.hint}
              </span>
            </button>
          ))}
          {items.length === 0 && (
            <div className="py-8 text-center text-xs text-slate-500 dark:text-slate-400 space-y-2">
              <div>No matching commands for &ldquo;{query}&rdquo;.</div>
              <button
                type="button"
                onClick={() => setQuery("")}
                className="rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 font-mono text-[11px] text-emerald-700 dark:text-emerald-400"
              >
                Reset search
              </button>
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 px-3.5 py-2 font-mono text-[10px] text-slate-500 dark:text-slate-400">
          <span>Click any item to execute immediately</span>
          <span>ESC to close · ⌘K / Ctrl+K</span>
        </div>
      </div>
    </div>
  );
}
