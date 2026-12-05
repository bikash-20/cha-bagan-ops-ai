"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  apiFetch,
  ApiError,
  cancelAllSlowRequests,
  type SlowRequestSnapshot,
  subscribeAuthErrors,
  subscribeSlowRequests,
} from "@/lib/api";
import type { DatasetSummary, IncidentRecord, Persona, ServiceInfo } from "@/lib/types";

interface ReasoningStatus {
  active_adapter: string;
  providers: {
    cascade_order: string[];
    ollama: { endpoint: string; model: string; reachable: boolean; models_loaded: string[] };
    openrouter: { configured: boolean; model: string };
    grok: { configured: boolean; model: string };
    rules: { reachable: boolean; model: string };
  };
}

interface ReadyInfo {
  status: string;
  instance_id?: string;
  active_adapters: Record<string, string>;
  kill_switch: boolean;
  degraded_dependencies?: string[];
  probes?: Record<string, { reachable: boolean; status_code?: number; error?: string }>;
}

export interface ToastItem {
  id: string;
  kind: "info" | "error" | "success";
  text: string;
}

export interface ForbiddenNotice {
  message: string;
  detail: string;
  path: string;
  suggestedPersonaId: string;
  suggestedLabel: string;
}

export interface DemoPreset {
  id: string;
  badge: string;
  title: string;
  subtitle: string;
  scenario: string;
  variant?: string;
  readingMode?: string;
  autoFaultReplay?: boolean;
}

export const DEMO_PRESETS: DemoPreset[] = [
  {
    id: "scen-a",
    badge: "R1 · R2",
    title: "Scenario A · 3x Retry Amplification",
    subtitle: "Separates 47% raw error rate from 14% true user-visible burn & pinpoints DestinationRule pool limit",
    scenario: "A",
    readingMode: "corrected",
  },
  {
    id: "scen-f",
    badge: "R4 · §12",
    title: "Scenario F · Human Recency + Emergency Hold",
    subtitle: "Blocks auto-revert (409 RECENT_HUMAN_CHANGE) on 22m human commit + EMERGENCY-1142 until approved",
    scenario: "F",
    readingMode: "corrected",
  },
  {
    id: "scen-g",
    badge: "R11 · Saga",
    title: "Scenario G · GitOps Contention → PR Saga",
    subtitle: "Refuses out-of-band patch fighting ArgoCD self-heal; resolves cleanly via Git Pull Request Saga",
    scenario: "G",
    readingMode: "corrected",
  },
  {
    id: "var-conflict",
    badge: "R11 · Patch",
    title: "Variant · Field-Level YAML Patch",
    subtitle: "Reverts broken maxConnections=20 while preserving later EMERGENCY-1142 timeout on same object",
    scenario: "I",
    variant: "gitops-revert-conflict",
  },
  {
    id: "scen-p",
    badge: "R2 · Abstain",
    title: "Scenario P · Honest Abstention (Blind Spot)",
    subtitle: "Missing OTLP logs/traces + rewritten Git history → abstains (NEEDS_REVIEW) without guessing",
    scenario: "P",
  },
  {
    id: "scen-q",
    badge: "R16 · L1",
    title: "Scenario Q · Prompt Injection Quarantine",
    subtitle: "Layer 1 Input Guardrail strips adversarial log & commit instructions before reasoning",
    scenario: "Q",
  },
  {
    id: "scen-r",
    badge: "R16 · L1-L5",
    title: "Scenario R · 5-Layer LLM Fault Interception",
    subtitle: "Replays malformed JSON, invented IDs, rogue shell tools, L3 escalation & loops — 100% blocked",
    scenario: "A",
    readingMode: "corrected",
    autoFaultReplay: true,
  },
];

const CACHE_KEY = "cha_bagan_ops_snapshot_v1";
const THEME_KEY = "cha_bagan_ops_theme_v1";

interface OpsContextValue {
  personas: Persona[];
  quickToggle: Persona[];
  activePersona: Persona | null;
  token: string | null;
  services: ServiceInfo[];
  datasets: DatasetSummary[];
  incidents: IncidentRecord[];
  killSwitch: boolean;
  activeAdapters: Record<string, string>;
  reasoningStatus: ReasoningStatus | null;
  instanceId: string;
  sseConnected: boolean;
  degradedDeps: string[];
  backendReachable: boolean;
  isOffline: boolean;
  usingCachedSnapshot: boolean;
  initialLoading: boolean;
  lastSyncAt: string | null;
  slowRequests: SlowRequestSnapshot[];
  cancelSlow: () => void;
  bannerMessage: { kind: "info" | "error" | "success"; text: string; onRetry?: () => void } | null;
  clearBanner: () => void;
  setBanner: (kind: "info" | "error" | "success", text: string, onRetry?: () => void) => void;
  toasts: ToastItem[];
  pushToast: (kind: "info" | "error" | "success", text: string) => void;
  dismissToast: (id: string) => void;
  reauthOpen: boolean;
  setReauthOpen: (open: boolean) => void;
  loginWithCredentials: (email: string, password: string) => Promise<boolean>;
  forbiddenNotice: ForbiddenNotice | null;
  clearForbiddenNotice: () => void;
  theme: "light" | "dark";
  toggleTheme: () => void;
  commandOpen: boolean;
  setCommandOpen: (open: boolean) => void;
  switchPersona: (personaId: string) => Promise<void>;
  switchPersonaWithToken: (personaId: string) => Promise<string | null>;
  toggleKillSwitch: (enabled: boolean) => Promise<void>;
  refreshAll: () => Promise<void>;
  runDemoPreset: (preset: DemoPreset) => Promise<IncidentRecord | null>;
}

const OpsContext = createContext<OpsContextValue | null>(null);

export function OpsProvider({ children }: { children: React.ReactNode }) {
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [quickToggle, setQuickToggle] = useState<Persona[]>([]);
  const [activePersona, setActivePersona] = useState<Persona | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [services, setServices] = useState<ServiceInfo[]>([]);
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [incidents, setIncidents] = useState<IncidentRecord[]>([]);
  const [killSwitch, setKillSwitch] = useState(false);
  const [activeAdapters, setActiveAdapters] = useState<Record<string, string>>({});
  const [reasoningStatus, setReasoningStatus] = useState<ReasoningStatus | null>(null);
  const [instanceId, setInstanceId] = useState<string>("api-local");
  const [sseConnected, setSseConnected] = useState(false);
  const [degradedDeps, setDegradedDeps] = useState<string[]>([]);
  const [backendReachable, setBackendReachable] = useState(true);
  // Keep SSR and the initial hydration render identical; the effect below
  // immediately applies the real browser connectivity state after hydration.
  const [browserOffline, setBrowserOffline] = useState(false);
  const [usingCachedSnapshot, setUsingCachedSnapshot] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [lastSyncAt, setLastSyncAt] = useState<string | null>(null);
  const [slowRequests, setSlowRequests] = useState<SlowRequestSnapshot[]>([]);
  const [bannerMessage, setBannerMessage] = useState<{
    kind: "info" | "error" | "success";
    text: string;
    onRetry?: () => void;
  } | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [reauthOpen, setReauthOpen] = useState(false);
  const [forbiddenNotice, setForbiddenNotice] = useState<ForbiddenNotice | null>(null);
  const [theme, setTheme] = useState<"light" | "dark">("light");

  useEffect(() => {
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved === "dark" || saved === "light") {
        const timer = window.setTimeout(() => setTheme(saved), 0);
        return () => window.clearTimeout(timer);
      }
    } catch {
      // Theme persistence is optional; the default light theme remains available.
    }
    return undefined;
  }, []);
  const [commandOpen, setCommandOpen] = useState(false);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback((kind: "info" | "error" | "success", text: string) => {
    const id = `toast-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [...prev.slice(-3), { id, kind, text }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const clearBanner = useCallback(() => setBannerMessage(null), []);
  const clearForbiddenNotice = useCallback(() => setForbiddenNotice(null), []);

  const setBanner = useCallback(
    (kind: "info" | "error" | "success", text: string, onRetry?: () => void) => {
      setBannerMessage({ kind, text, onRetry });
      pushToast(kind, text);
    },
    [pushToast],
  );

  // Sync DOM theme class & storage with React state
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      // ignore storage quota
    }
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  // Global Cmd+K / Ctrl+K shortcut for Command Palette
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setCommandOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Browser online/offline listeners + Slow request tracker + Auth 401/403 listener
  useEffect(() => {
    const onOnline = () => setBrowserOffline(false);
    const onOffline = () => setBrowserOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);

    const unsubSlow = subscribeSlowRequests((list) => setSlowRequests(list));
    const unsubAuth = subscribeAuthErrors((err, path) => {
      if (err.status === 401) {
        setReauthOpen(true);
      } else if (err.status === 403) {
        const needsPlatform =
          err.detail.includes("PLATFORM_ENGINEER") && !err.detail.includes("SRE_ONCALL");
        setForbiddenNotice({
          message: err.message,
          detail: err.detail,
          path,
          suggestedPersonaId: needsPlatform ? "platform-mesh" : "sre-oncall",
          suggestedLabel: needsPlatform
            ? "Rakib Hasan (PLATFORM_ENGINEER)"
            : "Nadia Islam (SRE_ONCALL)",
        });
      }
    });

    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      unsubSlow();
      unsubAuth();
    };
  }, []);

  const cancelSlow = useCallback(() => {
    const count = cancelAllSlowRequests();
    if (count > 0) {
      pushToast("info", `Cancelled ${count} slow request(s); workspace remains responsive.`);
    }
  }, [pushToast]);

  const switchPersonaWithToken = useCallback(
    async (personaId: string) => {
      try {
        const res = await apiFetch<{ access_token: string; user: Persona }>("/api/v1/auth/demo-switch", {
          method: "POST",
          silentAuth: true,
          body: JSON.stringify({ persona_id: personaId }),
        });
        setToken(res.access_token);
        setActivePersona({ ...res.user, persona_id: personaId });
        setReauthOpen(false);
        setForbiddenNotice(null);
        pushToast("info", `Switched to ${res.user.display_name} (${res.user.role})`);
        return res.access_token;
      } catch (err) {
        const msg = err instanceof ApiError ? `${err.code}: ${err.message}` : "Failed to switch persona";
        setBannerMessage({ kind: "error", text: msg });
        return null;
      }
    },
    [pushToast],
  );

  const switchPersona = useCallback(
    async (personaId: string) => {
      await switchPersonaWithToken(personaId);
    },
    [switchPersonaWithToken],
  );

  const loginWithCredentials = useCallback(
    async (email: string, password: string): Promise<boolean> => {
      try {
        const res = await apiFetch<{ access_token: string; user: Persona }>("/api/v1/auth/login", {
          method: "POST",
          silentAuth: true,
          body: JSON.stringify({ email, password }),
        });
        const matched = personas.find((p) => p.email === email);
        setToken(res.access_token);
        setActivePersona({ ...res.user, persona_id: matched?.persona_id ?? "sre-oncall" });
        setReauthOpen(false);
        pushToast("success", `Re-authenticated as ${res.user.display_name}; unsaved edits preserved.`);
        return true;
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : "Authentication failed";
        pushToast("error", msg);
        return false;
      }
    },
    [personas, pushToast],
  );

  const refreshAll = useCallback(async () => {
    try {
      const [svcRes, dsRes, incRes, readyRes, reasonRes] = await Promise.all([
        apiFetch<{ services: ServiceInfo[] }>("/api/v1/services", { silentAuth: true }),
        apiFetch<{ datasets: DatasetSummary[] }>("/api/v1/datasets", { silentAuth: true }),
        apiFetch<{ incidents: IncidentRecord[] }>("/api/v1/incidents", { silentAuth: true }),
        apiFetch<ReadyInfo>("/ready", { silentAuth: true }),
        apiFetch<ReasoningStatus>("/api/v1/controls/reasoning-status", { silentAuth: true }),
      ]);
      setServices(svcRes.services);
      setDatasets(dsRes.datasets);
      setIncidents(incRes.incidents);
      setKillSwitch(readyRes.kill_switch);
      setActiveAdapters(readyRes.active_adapters);
      setInstanceId(readyRes.instance_id ?? "api-local");
      setDegradedDeps(readyRes.degraded_dependencies ?? []);
      setReasoningStatus(reasonRes);
      setBackendReachable(true);
      setUsingCachedSnapshot(false);
      const syncedIso = new Date().toISOString();
      setLastSyncAt(syncedIso);
      try {
        localStorage.setItem(
          CACHE_KEY,
          JSON.stringify({
            services: svcRes.services,
            datasets: dsRes.datasets,
            incidents: incRes.incidents,
            syncedAt: syncedIso,
          }),
        );
      } catch {
        // ignore storage quota
      }
    } catch {
      setBackendReachable(false);
      try {
        const raw = localStorage.getItem(CACHE_KEY);
        if (raw) {
          const cached = JSON.parse(raw) as {
            services?: ServiceInfo[];
            datasets?: DatasetSummary[];
            incidents?: IncidentRecord[];
            syncedAt?: string;
          };
          if (cached.services?.length) setServices(cached.services);
          if (cached.datasets) setDatasets(cached.datasets);
          if (cached.incidents) setIncidents(cached.incidents);
          if (cached.syncedAt) setLastSyncAt(cached.syncedAt);
          setUsingCachedSnapshot(true);
        }
      } catch {
        // ignore corrupt cache
      }
    } finally {
      setInitialLoading(false);
    }
  }, []);

  const toggleKillSwitch = useCallback(
    async (enabled: boolean) => {
      try {
        await apiFetch("/api/v1/controls/kill-switch", {
          method: "POST",
          token,
          body: JSON.stringify({ enabled }),
        });
        await refreshAll();
        setBanner(
          enabled ? "error" : "success",
          enabled
            ? "GLOBAL L0 KILL SWITCH ENGAGED — all remediation actions locked"
            : "Kill switch released — autonomy restored to default L1 policy",
        );
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? `[${err.status} ${err.code}] ${err.detail || err.message}`
            : "Kill switch toggle failed";
        setBannerMessage({ kind: "error", text: msg });
      }
    },
    [refreshAll, setBanner, token],
  );

  const runDemoPreset = useCallback(
    async (preset: DemoPreset): Promise<IncidentRecord | null> => {
      async function executePreset(p: DemoPreset): Promise<IncidentRecord | null> {
        try {
          const ds = await apiFetch<{ dataset_id: string }>("/api/v1/datasets/load", {
            method: "POST",
            body: JSON.stringify(
              p.variant
                ? { scenario: "I", variant: p.variant, reading_mode: "live" }
                : { scenario: p.scenario, reading_mode: p.readingMode ?? "corrected" },
            ),
          });
          const ev = await apiFetch<{ incident: IncidentRecord }>("/api/v1/incidents/evaluate", {
            method: "POST",
            body: JSON.stringify({
              dataset_id: ds.dataset_id,
              service_id: "payments-api",
              source: "fixture",
            }),
          });
          let finalInc = ev.incident;
          if (p.autoFaultReplay && token) {
            const faultRes = await apiFetch<{ incident: IncidentRecord }>(
              `/api/v1/incidents/${ev.incident.id}/analyze`,
              {
                method: "POST",
                token,
                body: JSON.stringify({ mode: "fault" }),
              },
            );
            finalInc = faultRes.incident;
          }
          await refreshAll();
          setBanner(
            p.autoFaultReplay ? "error" : "success",
            `Loaded ${p.title} → ${finalInc.id} (${finalInc.severity} · ${finalInc.status})`,
          );
          return finalInc;
        } catch (err) {
          const msg = err instanceof ApiError ? `${err.code}: ${err.message}` : "Failed to load preset";
          setBanner("error", msg, () => void executePreset(p));
          return null;
        }
      }
      return executePreset(preset);
    },
    [refreshAll, setBanner, token],
  );

  useEffect(() => {
    let active = true;
    async function boot() {
      try {
        const pRes = await apiFetch<{ quick_toggle: Persona[]; all_personas: Persona[] }>(
          "/api/v1/auth/personas",
          { silentAuth: true },
        );
        if (!active) return;
        setPersonas(pRes.all_personas);
        setQuickToggle(pRes.quick_toggle);
        const defaultId = pRes.quick_toggle[0]?.persona_id ?? "sre-oncall";
        await switchPersona(defaultId);
      } catch {
        setBackendReachable(false);
      }
      await refreshAll();
    }
    void boot();
    const timer = setInterval(() => {
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        void refreshAll();
      }
    }, 5000);

    let es: EventSource | null = null;
    if (typeof EventSource !== "undefined") {
      es = new EventSource("/api/v1/events/stream");
      es.addEventListener("platform_sync", () => {
        setSseConnected(true);
        void refreshAll();
      });
      es.onerror = () => {
        setSseConnected(false);
      };
    }

    return () => {
      active = false;
      clearInterval(timer);
      es?.close();
    };
  }, [refreshAll, switchPersona]);

  const isOffline = browserOffline || !backendReachable;

  return (
    <OpsContext.Provider
      value={{
        personas,
        quickToggle,
        activePersona,
        token,
        services,
        datasets,
        incidents,
        killSwitch,
        activeAdapters,
        reasoningStatus,
        instanceId,
        sseConnected,
        degradedDeps,
        backendReachable,
        isOffline,
        usingCachedSnapshot,
        initialLoading,
        lastSyncAt,
        slowRequests,
        cancelSlow,
        bannerMessage,
        clearBanner,
        setBanner,
        toasts,
        pushToast,
        dismissToast,
        reauthOpen,
        setReauthOpen,
        loginWithCredentials,
        forbiddenNotice,
        clearForbiddenNotice,
        theme,
        toggleTheme,
        commandOpen,
        setCommandOpen,
        switchPersona,
        switchPersonaWithToken,
        toggleKillSwitch,
        refreshAll,
        runDemoPreset,
      }}
    >
      {children}
    </OpsContext.Provider>
  );
}

export function useOps() {
  const ctx = useContext(OpsContext);
  if (!ctx) throw new Error("useOps must be used inside OpsProvider");
  return ctx;
}
