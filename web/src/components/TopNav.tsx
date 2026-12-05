"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Command,
  Cpu,
  Database,
  Flame,
  KeyRound,
  Leaf,
  Loader2,
  Lock,
  Moon,
  OctagonAlert,
  RefreshCw,
  Server,
  ShieldCheck,
  Sun,
  UserCheck,
  WifiOff,
  X,
} from "lucide-react";
import { useOps } from "@/components/OpsContext";

export function TopNav() {
  const pathname = usePathname();
  const {
    personas,
    quickToggle,
    activePersona,
    incidents,
    killSwitch,
    reasoningStatus,
    instanceId,
    sseConnected,
    degradedDeps,
    backendReachable,
    isOffline,
    usingCachedSnapshot,
    slowRequests,
    cancelSlow,
    bannerMessage,
    clearBanner,
    toasts,
    dismissToast,
    reauthOpen,
    setReauthOpen,
    loginWithCredentials,
    forbiddenNotice,
    clearForbiddenNotice,
    theme,
    toggleTheme,
    setCommandOpen,
    switchPersona,
    toggleKillSwitch,
    refreshAll,
  } = useOps();

  const [loginEmail, setLoginEmail] = useState("nadia.islam@kolapata.example");
  const [loginPassword, setLoginPassword] = useState("kolapata-demo");
  const [loginError, setLoginError] = useState("");
  const [degradedDismissed, setDegradedDismissed] = useState(false);

  const ollamaUp = reasoningStatus?.providers?.ollama?.reachable ?? false;
  const activeBurningCount = incidents.filter(
    (i) => i.status !== "RESOLVED" && i.incident_recommended && i.severity === "SEV-1",
  ).length;

  const navItems = [
    { href: "/", label: "Overview", icon: Leaf, badge: 0 },
    { href: "/ops", label: "Operations", icon: Activity, badge: activeBurningCount },
    { href: "/simulate", label: "Fault Lab", icon: Flame, badge: 0 },
    { href: "/demo", label: "E2E Demo", icon: Database, badge: 0 },
    { href: "/admin", label: "Admin & §14B", icon: Server, badge: activeBurningCount > 0 ? 1 : 0 },
  ];

  async function handleReauthSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!loginEmail.trim() || !loginPassword.trim()) {
      setLoginError("Both email and password are required.");
      return;
    }
    setLoginError("");
    const ok = await loginWithCredentials(loginEmail.trim(), loginPassword);
    if (!ok) {
      setLoginError("Invalid credentials. Default demo password is 'kolapata-demo'.");
    }
  }

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2.5 px-4 py-2.5">
          <div className="flex min-w-0 max-w-full flex-wrap items-center gap-3">
            <Link href="/" className="flex items-center gap-2.5 group">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-600 text-white shadow-sm group-hover:bg-emerald-500 transition-colors">
                <ShieldCheck className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <div className="flex items-center gap-1.5">
                  <span className="text-sm font-bold tracking-tight text-slate-900 dark:text-slate-100">
                    CHA-BAGAN OPS AI
                  </span>
                  <span className="hidden sm:inline-block rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[9px] font-bold text-emerald-700 dark:text-emerald-300 border border-emerald-500/30">
                    R1–R17
                  </span>
                </div>
                <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                  Kolapata Pay · Mesh Incident Commander
                </div>
              </div>
            </Link>

            <nav
              aria-label="Primary Navigation"
              className="flex max-w-full flex-wrap items-center gap-1 rounded-lg bg-slate-100 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-1"
            >
              {navItems.map((item) => {
                const Icon = item.icon;
                const active = pathname === item.href;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                      active
                        ? "bg-white dark:bg-emerald-600 text-emerald-800 dark:text-white shadow-xs"
                        : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-100"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                    {item.label}
                    {item.badge > 0 && (
                      <span className="rounded-full bg-rose-600 px-1.5 py-0.2 font-mono text-[10px] font-bold text-white">
                        {item.badge}
                      </span>
                    )}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Command Palette Trigger */}
            <button
              type="button"
              onClick={() => setCommandOpen(true)}
              aria-label="Open Command Palette"
              className="hidden md:inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 px-2.5 py-1.5 font-mono text-[11px] text-slate-600 dark:text-slate-300 hover:border-emerald-500/50 transition-colors"
            >
              <Command className="h-3 w-3 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
              <span>Command</span>
              <kbd className="rounded bg-slate-200 dark:bg-slate-800 px-1 py-0.5 text-[10px]">⌘K</kbd>
            </button>

            {/* Live API, Replica & Reasoning Cascade Indicator */}
            <div
              className="flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 px-2.5 py-1 text-[11px] font-mono"
              title={`Serving replica: ${instanceId}`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  backendReachable ? "bg-emerald-500 animate-pulse" : "bg-red-500"
                }`}
                aria-hidden="true"
              />
              <span className="text-slate-700 dark:text-slate-300">
                {instanceId}
                {sseConnected ? " · SSE" : ""}
              </span>
              <span className="text-slate-300 dark:text-slate-700">|</span>
              <Cpu className="h-3 w-3 text-slate-500 dark:text-slate-400" aria-hidden="true" />
              <span
                className={
                  ollamaUp
                    ? "text-emerald-700 dark:text-emerald-400 font-semibold"
                    : "text-amber-700 dark:text-amber-400"
                }
              >
                {ollamaUp ? "Ollama 3.2" : "Rules v1"}
              </span>
            </div>

            {/* 2-Role Quick Toggle + Full 6-Persona Switcher */}
            <div className="flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 p-1">
              <UserCheck className="ml-1.5 h-3.5 w-3.5 text-slate-500 dark:text-slate-400" aria-hidden="true" />
              {quickToggle.map((p) => {
                const isSelected = activePersona?.persona_id === p.persona_id;
                return (
                  <button
                    key={p.persona_id}
                    type="button"
                    onClick={() => void switchPersona(p.persona_id)}
                    aria-pressed={isSelected}
                    className={`rounded px-2 py-1 text-[11px] font-semibold transition-colors ${
                      isSelected
                        ? "bg-emerald-600 text-white"
                        : "text-slate-600 dark:text-slate-400 hover:bg-white dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-slate-100"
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
                className="ml-0.5 max-w-44 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 px-1.5 py-1 text-[11px] font-medium text-slate-700 dark:text-slate-200 focus:outline-none"
              >
                {personas.map((p) => (
                  <option key={p.persona_id} value={p.persona_id}>
                    {p.display_name} [{p.role}]
                  </option>
                ))}
              </select>
            </div>

            {/* Theme Toggle */}
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-1.5 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4 text-amber-400" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4 text-slate-700" aria-hidden="true" />
              )}
            </button>

            {/* L0 Global Kill Switch */}
            <button
              type="button"
              onClick={() => void toggleKillSwitch(!killSwitch)}
              aria-pressed={killSwitch}
              className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-bold transition-colors ${
                killSwitch
                  ? "border-red-500 bg-red-600 text-white shadow-sm"
                  : "border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 hover:border-red-400 hover:text-red-600 dark:hover:text-red-400"
              }`}
            >
              <OctagonAlert className="h-3.5 w-3.5" aria-hidden="true" />
              {killSwitch ? "L0 KILL ACTIVE (Release)" : "Kill Switch (L1)"}
            </button>
          </div>
        </div>

        {/* PRD §4 Mandatory UI State: Slow-Request (>2.5s) Indicator + AbortController Cancel */}
        {slowRequests.length > 0 && (
          <div className="border-t border-amber-300 dark:border-amber-700/60 bg-amber-50 dark:bg-amber-950/70 px-4 py-1.5 text-xs text-amber-950 dark:text-amber-200 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-700 dark:text-amber-400" aria-hidden="true" />
              <span>
                Slow request in progress (&gt;2.5s):{" "}
                <strong className="font-mono">{slowRequests[0].path}</strong> — stored telemetry remains readable.
              </span>
            </div>
            <button
              type="button"
              onClick={cancelSlow}
              className="rounded border border-amber-600 bg-white dark:bg-slate-900 px-2.5 py-0.5 font-mono text-[11px] font-bold text-amber-900 dark:text-amber-300 hover:bg-amber-100 dark:hover:bg-slate-800"
            >
              Cancel Request
            </button>
          </div>
        )}

        {/* PRD §4 Mandatory UI State: Offline / Cached Read-Only Mode Banner */}
        {isOffline && (
          <div className="border-t border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/80 px-4 py-1.5 text-xs text-rose-950 dark:text-rose-200 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <WifiOff className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" aria-hidden="true" />
              <span>
                <strong>Offline / Backend Unreachable</strong> —{" "}
                {usingCachedSnapshot
                  ? "displaying last cached incident snapshot in read-only survival mode."
                  : "waiting for API connectivity."}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void refreshAll()}
              className="inline-flex items-center gap-1 rounded border border-rose-500 bg-white dark:bg-slate-900 px-2.5 py-0.5 font-mono text-[11px] font-bold text-rose-800 dark:text-rose-300"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              Retry Connection
            </button>
          </div>
        )}

        {/* PRD §4 Mandatory UI State: Degraded Live OTel Stack Banner */}
        {!isOffline && degradedDeps.length > 0 && !degradedDismissed && (
          <div className="border-t border-slate-200 dark:border-slate-800 bg-slate-100/90 dark:bg-slate-900/90 px-4 py-1 text-[11px] text-slate-700 dark:text-slate-300 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-mono">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400 shrink-0" aria-hidden="true" />
              <span>
                Labelled Degraded Mode (R13): live OTel collectors offline [{degradedDeps.join(", ")}] — Fixture &amp; Deterministic Rules adapters active with 0 data loss.
              </span>
            </div>
            <button
              type="button"
              onClick={() => setDegradedDismissed(true)}
              className="font-mono text-[10px] underline opacity-75 hover:opacity-100"
            >
              Hide
            </button>
          </div>
        )}

        {/* PRD §4 Mandatory UI State: Structured 403 Role-Denied Callout with 1-Click Persona Switch */}
        {forbiddenNotice && (
          <div
            role="alert"
            className="border-t border-rose-300 dark:border-rose-700/70 bg-rose-50 dark:bg-rose-950/75 px-4 py-2 text-xs text-rose-950 dark:text-rose-100 flex flex-wrap items-center justify-between gap-3"
          >
            <div className="flex items-center gap-2">
              <Lock className="h-4 w-4 text-rose-600 dark:text-rose-400 shrink-0" aria-hidden="true" />
              <div>
                <span className="font-bold">[403 FORBIDDEN_ROLE]</span> {forbiddenNotice.message} —{" "}
                <span className="opacity-90">{forbiddenNotice.detail}</span>{" "}
                <span className="font-mono text-[11px] opacity-80">
                  (Current: {activePersona?.display_name} [{activePersona?.role}])
                </span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void switchPersona(forbiddenNotice.suggestedPersonaId)}
                className="rounded bg-rose-700 hover:bg-rose-600 px-2.5 py-1 font-mono text-[11px] font-bold text-white"
              >
                Switch to {forbiddenNotice.suggestedLabel}
              </button>
              <button
                type="button"
                onClick={clearForbiddenNotice}
                className="font-mono text-[11px] underline opacity-80 hover:opacity-100"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        {/* Retryable / Actionable Status Banner */}
        {bannerMessage && (
          <div
            className={`border-t px-4 py-1.5 text-xs font-medium flex flex-wrap items-center justify-between gap-2 ${
              bannerMessage.kind === "error"
                ? "border-red-200 dark:border-red-800/60 bg-red-50 dark:bg-red-950/60 text-red-900 dark:text-red-200"
                : bannerMessage.kind === "success"
                  ? "border-emerald-200 dark:border-emerald-800/60 bg-emerald-50 dark:bg-emerald-950/60 text-emerald-900 dark:text-emerald-200"
                  : "border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 text-slate-800 dark:text-slate-200"
            }`}
          >
            <span className="flex items-center gap-1.5">
              {bannerMessage.kind === "success" && (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" aria-hidden="true" />
              )}
              {bannerMessage.text}
            </span>
            <div className="flex items-center gap-3">
              {bannerMessage.onRetry && (
                <button
                  type="button"
                  onClick={bannerMessage.onRetry}
                  className="rounded border border-current px-2 py-0.5 font-mono text-[11px] font-bold"
                >
                  Retry
                </button>
              )}
              <button
                type="button"
                onClick={clearBanner}
                className="font-mono text-[11px] underline opacity-75 hover:opacity-100"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}
      </header>

      {/* PRD §4 Mandatory UI State: 401 Session-Expired Re-Auth Modal (Preserves Unsaved Edits) */}
      {reauthOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 backdrop-blur-xs p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="reauth-title"
        >
          <div className="w-full max-w-md rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-5 shadow-2xl space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-500/15 text-amber-600 dark:text-amber-400">
                  <KeyRound className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h2 id="reauth-title" className="text-sm font-bold text-slate-900 dark:text-slate-100">
                    Session Expired (HTTP 401)
                  </h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Re-authenticate below — all unsaved rationale &amp; plan inputs are preserved.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setReauthOpen(false)}
                aria-label="Close re-authentication modal"
                className="rounded p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <form onSubmit={(e) => void handleReauthSubmit(e)} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1" htmlFor="reauth-email">
                  Operator Email
                </label>
                <input
                  id="reauth-email"
                  type="email"
                  autoComplete="username"
                  value={loginEmail}
                  onChange={(e) => setLoginEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1" htmlFor="reauth-pass">
                  Password
                </label>
                <input
                  id="reauth-pass"
                  type="password"
                  autoComplete="current-password"
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-xs font-mono"
                />
              </div>
              {loginError && <div className="text-xs font-medium text-rose-600 dark:text-rose-400">{loginError}</div>}
              <div className="flex items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void switchPersona(activePersona?.persona_id ?? "sre-oncall")}
                  className="rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Quick Demo Token Renew
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-emerald-500"
                >
                  Sign In &amp; Resume
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* PRD §4 Mandatory UI State: Non-Blocking Toast Stack */}
      {toasts.length > 0 && (
        <div
          aria-live="polite"
          className="fixed bottom-4 right-4 z-40 flex flex-col gap-2 max-w-sm pointer-events-none"
        >
          {toasts.map((t) => (
            <div
              key={t.id}
              className={`pointer-events-auto flex items-start justify-between gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs shadow-lg backdrop-blur ${
                t.kind === "error"
                  ? "border-rose-300 dark:border-rose-800 bg-rose-50/95 dark:bg-rose-950/95 text-rose-950 dark:text-rose-100"
                  : t.kind === "success"
                    ? "border-emerald-300 dark:border-emerald-800 bg-emerald-50/95 dark:bg-emerald-950/95 text-emerald-950 dark:text-emerald-100"
                    : "border-slate-200 dark:border-slate-700 bg-white/95 dark:bg-slate-900/95 text-slate-900 dark:text-slate-100"
              }`}
            >
              <div className="flex items-start gap-2">
                {t.kind === "success" && (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" aria-hidden="true" />
                )}
                <span className="leading-snug">{t.text}</span>
              </div>
              <button
                type="button"
                onClick={() => dismissToast(t.id)}
                aria-label="Dismiss notification"
                className="opacity-60 hover:opacity-100"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
