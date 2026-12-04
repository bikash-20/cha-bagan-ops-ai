"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch, ApiError } from "@/lib/api";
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
  active_adapters: Record<string, string>;
  kill_switch: boolean;
}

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
  backendReachable: boolean;
  bannerMessage: { kind: "info" | "error" | "success"; text: string } | null;
  clearBanner: () => void;
  setBanner: (kind: "info" | "error" | "success", text: string) => void;
  switchPersona: (personaId: string) => Promise<void>;
  toggleKillSwitch: (enabled: boolean) => Promise<void>;
  refreshAll: () => Promise<void>;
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
  const [backendReachable, setBackendReachable] = useState(true);
  const [bannerMessage, setBannerMessage] = useState<{ kind: "info" | "error" | "success"; text: string } | null>(null);

  const clearBanner = useCallback(() => setBannerMessage(null), []);
  const setBanner = useCallback((kind: "info" | "error" | "success", text: string) => {
    setBannerMessage({ kind, text });
  }, []);

  const switchPersona = useCallback(async (personaId: string) => {
    try {
      const res = await apiFetch<{ access_token: string; user: Persona }>("/api/v1/auth/demo-switch", {
        method: "POST",
        body: JSON.stringify({ persona_id: personaId }),
      });
      setToken(res.access_token);
      setActivePersona({ ...res.user, persona_id: personaId });
      setBannerMessage({
        kind: "info",
        text: `Active identity: ${res.user.display_name} (${res.user.role} · ${res.user.team})`,
      });
    } catch (err) {
      const msg = err instanceof ApiError ? `${err.code}: ${err.message}` : "Failed to switch persona";
      setBannerMessage({ kind: "error", text: msg });
    }
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [svcRes, dsRes, incRes, readyRes, reasonRes] = await Promise.all([
        apiFetch<{ services: ServiceInfo[] }>("/api/v1/services"),
        apiFetch<{ datasets: DatasetSummary[] }>("/api/v1/datasets"),
        apiFetch<{ incidents: IncidentRecord[] }>("/api/v1/incidents"),
        apiFetch<ReadyInfo>("/ready"),
        apiFetch<ReasoningStatus>("/api/v1/controls/reasoning-status"),
      ]);
      setServices(svcRes.services);
      setDatasets(dsRes.datasets);
      setIncidents(incRes.incidents);
      setKillSwitch(readyRes.kill_switch);
      setActiveAdapters(readyRes.active_adapters);
      setReasoningStatus(reasonRes);
      setBackendReachable(true);
    } catch {
      setBackendReachable(false);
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
        setBannerMessage({
          kind: enabled ? "error" : "success",
          text: enabled
            ? "GLOBAL L0 KILL SWITCH ENGAGED — all remediation actions locked"
            : "Kill switch released — autonomy restored to default L1 policy",
        });
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? `[${err.status} ${err.code}] ${err.detail || err.message}`
            : "Kill switch toggle failed";
        setBannerMessage({ kind: "error", text: msg });
      }
    },
    [refreshAll, token],
  );

  useEffect(() => {
    let active = true;
    async function boot() {
      try {
        const pRes = await apiFetch<{ quick_toggle: Persona[]; all_personas: Persona[] }>("/api/v1/auth/personas");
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
      void refreshAll();
    }, 3000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [refreshAll, switchPersona]);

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
        backendReachable,
        bannerMessage,
        clearBanner,
        setBanner,
        switchPersona,
        toggleKillSwitch,
        refreshAll,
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
