"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Cpu, Flame, Leaf, OctagonAlert, Server, ShieldCheck, UserCheck } from "lucide-react";
import { useOps } from "@/components/OpsContext";

export function TopNav() {
  const pathname = usePathname();
  const {
    personas,
    quickToggle,
    activePersona,
    killSwitch,
    reasoningStatus,
    backendReachable,
    bannerMessage,
    clearBanner,
    switchPersona,
    toggleKillSwitch,
  } = useOps();

  const navItems = [
    { href: "/", label: "Overview", icon: Leaf },
    { href: "/ops", label: "Operations Dashboard", icon: Activity },
    { href: "/simulate", label: "Fault Injection Console", icon: Flame },
    { href: "/admin", label: "Admin & Alerts", icon: Server },
  ];

  const ollamaUp = reasoningStatus?.providers?.ollama?.reachable ?? false;

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex items-center gap-4">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-700 text-white shadow-sm">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-slate-900">CHA-BAGAN OPS AI</div>
              <div className="text-[11px] font-medium text-slate-500">Kolapata Pay · Mesh Commander</div>
            </div>
          </Link>

          <nav className="flex items-center gap-1 rounded-lg bg-slate-100 p-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                    active ? "bg-white text-emerald-800 shadow-sm" : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Live API & Ollama status */}
          <div className="flex items-center gap-1.5 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-mono">
            <span className={`h-2 w-2 rounded-full ${backendReachable ? "bg-emerald-500" : "bg-red-500"}`} />
            <span className="text-slate-700">API</span>
            <span className="text-slate-300">|</span>
            <Cpu className="h-3 w-3 text-slate-500" />
            <span className={ollamaUp ? "text-emerald-700 font-semibold" : "text-amber-700"}>
              {ollamaUp ? "Ollama 3.2" : "Rules"}
            </span>
          </div>

          {/* 2-Role Quick Toggle + Full Persona Switcher */}
          <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1">
            <UserCheck className="ml-1.5 h-3.5 w-3.5 text-slate-500" />
            {quickToggle.map((p) => {
              const isSelected = activePersona?.persona_id === p.persona_id;
              return (
                <button
                  key={p.persona_id}
                  type="button"
                  onClick={() => void switchPersona(p.persona_id)}
                  className={`rounded px-2 py-1 text-[11px] font-semibold transition-colors ${
                    isSelected
                      ? "bg-emerald-700 text-white"
                      : "text-slate-600 hover:bg-white hover:text-slate-900"
                  }`}
                  title={`${p.display_name} (${p.role} · ${p.team})`}
                >
                  {p.role === "SRE_ONCALL" ? "SRE: Nadia" : "Owner: Farhana"}
                </button>
              );
            })}
            <select
              aria-label="Full Persona Switcher"
              value={activePersona?.persona_id ?? "sre-oncall"}
              onChange={(e) => void switchPersona(e.target.value)}
              className="ml-1 rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 focus:outline-none"
            >
              {personas.map((p) => (
                <option key={p.persona_id} value={p.persona_id}>
                  {p.display_name} [{p.role}]
                </option>
              ))}
            </select>
          </div>

          {/* L0 Global Kill Switch */}
          <button
            type="button"
            onClick={() => void toggleKillSwitch(!killSwitch)}
            className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-bold transition-colors ${
              killSwitch
                ? "border-red-600 bg-red-600 text-white shadow-sm"
                : "border-slate-300 bg-white text-slate-700 hover:border-red-400 hover:text-red-700"
            }`}
          >
            <OctagonAlert className="h-3.5 w-3.5" />
            {killSwitch ? "L0 KILL ACTIVE (Release)" : "Kill Switch (L1)"}
          </button>
        </div>
      </div>

      {bannerMessage && (
        <div
          className={`border-t px-4 py-1.5 text-xs font-medium flex items-center justify-between ${
            bannerMessage.kind === "error"
              ? "border-red-200 bg-red-50 text-red-900"
              : bannerMessage.kind === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-slate-200 bg-slate-50 text-slate-800"
          }`}
        >
          <span>{bannerMessage.text}</span>
          <button
            type="button"
            onClick={clearBanner}
            className="ml-4 font-mono text-[11px] underline opacity-75 hover:opacity-100"
          >
            Dismiss
          </button>
        </div>
      )}
    </header>
  );
}
