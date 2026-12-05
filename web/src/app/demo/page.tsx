"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  CircleHelp,
  Database,
  Loader2,
  LockKeyhole,
  Radio,
  ShieldCheck,
  UserRound,
} from "lucide-react";
import { ApiError, apiFetch } from "@/lib/api";
import { useOps } from "@/components/OpsContext";
import type { IncidentRecord, ServiceInfo } from "@/lib/types";

interface DemoInput {
  service_id: string;
  window_minutes: number;
  request_count: number;
  error_count: number;
  p99_latency_ms: number;
  response_flag: "" | "UO" | "UH" | "URX" | "RL";
  error_message: string;
  trace_id: string;
  include_change: boolean;
  change_event: {
    source: "git" | "gitops" | "k8s_audit" | "feature_flag";
    object_kind: string;
    object_name: string;
    field_path: string;
    previous_value: string;
    current_value: string;
  };
}

interface DemoTimelineEvent {
  event_id: string;
  event_type: string;
  actor: string;
  timestamp: string;
  note: string;
}

interface DemoRun {
  request_id: string;
  dataset_id: string;
  submitted_at: string;
  input: Omit<DemoInput, "include_change" | "trace_id"> & {
    trace_id: string | null;
    change_event: DemoInput["change_event"] | null;
  };
  incident: Pick<
    IncidentRecord,
    | "id"
    | "service_id"
    | "origin_badge"
    | "status"
    | "severity"
    | "severity_reason"
    | "attributed_cause"
    | "missing_evidence"
  >;
  events: DemoTimelineEvent[];
}

interface DemoEvaluation {
  request_id: string;
  dataset_id: string;
  incident: IncidentRecord;
  sli_requests: { raw_total: number; raw_errors: number; p99_latency_ms: number } | null;
  correlation: { evidence_items: Array<{ id: string; summary: string }> };
}

const INITIAL_INPUT: DemoInput = {
  service_id: "payments-api",
  window_minutes: 5,
  request_count: 100,
  error_count: 8,
  p99_latency_ms: 850,
  response_flag: "UO",
  error_message: "upstream connection pool overflow while connecting to ledger-service",
  trace_id: "",
  include_change: true,
  change_event: {
    source: "git",
    object_kind: "DestinationRule",
    object_name: "ledger-service",
    field_path: "trafficPolicy.connectionPool.tcp.maxConnections",
    previous_value: "200",
    current_value: "20",
  },
};

function friendlyDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function severityStyle(severity: string) {
  if (severity === "SEV-1") return "border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-200";
  if (severity === "SEV-2") return "border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-200";
  return "border-sky-300 bg-sky-50 text-sky-800 dark:border-sky-900 dark:bg-sky-950/50 dark:text-sky-200";
}

export default function EndToEndDemoPage() {
  const { activePersona, personas, services, switchPersonaWithToken, refreshAll } = useOps();
  const [demoToken, setDemoToken] = useState<string | null>(null);
  const [demoRole, setDemoRole] = useState<"operator" | "observer" | null>(null);
  const [input, setInput] = useState<DemoInput>(INITIAL_INPUT);
  const [runs, setRuns] = useState<DemoRun[]>([]);
  const [result, setResult] = useState<DemoEvaluation | null>(null);
  const [busy, setBusy] = useState(false);
  const [signingIn, setSigningIn] = useState<string | null>(null);
  const [error, setError] = useState("");

  async function loadRuns(token: string) {
    const response = await apiFetch<{ runs: DemoRun[] }>("/api/v1/demo/runs", { token });
    setRuns(response.runs);
  }

  async function signIn(role: "operator" | "observer") {
    const personaId = role === "operator" ? "sre-oncall" : "eng-manager";
    setSigningIn(personaId);
    setError("");
    try {
      const token = await switchPersonaWithToken(personaId);
      if (!token) {
        setError("Sign-in did not complete. Please try again.");
        return;
      }
      setDemoToken(token);
      setDemoRole(role);
      setResult(null);
      await loadRuns(token);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load demo run history.");
    } finally {
      setSigningIn(null);
    }
  }

  function applyPreset(preset: "stable" | "latency" | "error") {
    setResult(null);
    setInput((current) => {
      if (preset === "stable") {
        return {
          ...current,
          request_count: 100,
          error_count: 0,
          p99_latency_ms: 100,
          response_flag: "",
          error_message: "",
          include_change: false,
        };
      }
      if (preset === "latency") {
        return {
          ...current,
          request_count: 100,
          error_count: 0,
          p99_latency_ms: 900,
          response_flag: "UO",
          error_message: "upstream request latency exceeded the service objective",
          include_change: false,
        };
      }
      return {
        ...current,
        request_count: 100,
        error_count: 12,
        p99_latency_ms: 850,
        response_flag: "UO",
        error_message: "upstream connection pool overflow while connecting to ledger-service",
        include_change: true,
      };
    });
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!demoToken || demoRole !== "operator") return;
    setBusy(true);
    setError("");
    setResult(null);
    const requestId = crypto.randomUUID();
    const { include_change, trace_id, ...fields } = input;
    const payload = {
      ...fields,
      ...(trace_id.trim() ? { trace_id: trace_id.trim() } : {}),
      change_event: include_change ? input.change_event : null,
    };
    try {
      const response = await apiFetch<DemoEvaluation>("/api/v1/demo/ingest", {
        method: "POST",
        token: demoToken,
        headers: { "X-Request-ID": requestId },
        body: JSON.stringify(payload),
      });
      setResult(response);
      await Promise.all([loadRuns(demoToken), refreshAll()]);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `${err.message}${err.detail ? ` — ${err.detail}` : ""}`
          : "The backend could not process this submission.",
      );
    } finally {
      setBusy(false);
    }
  }

  function updateField<K extends keyof DemoInput>(field: K, value: DemoInput[K]) {
    setInput((current) => ({ ...current, [field]: value }));
  }

  function updateChangeField<K extends keyof DemoInput["change_event"]>(
    field: K,
    value: DemoInput["change_event"][K],
  ) {
    setInput((current) => ({
      ...current,
      change_event: { ...current.change_event, [field]: value },
    }));
  }

  const serviceName = (id: string) => services.find((service: ServiceInfo) => service.id === id)?.name ?? id;
  const isOperator = demoRole === "operator";

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-5">
          <div className="max-w-3xl space-y-2">
            <div className="inline-flex items-center gap-2 rounded-full border border-emerald-300 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200">
              <Radio className="h-3.5 w-3.5" aria-hidden="true" />
              End-to-end backend demonstration
            </div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
              Submit signals. Follow the backend decision.
            </h1>
            <p className="text-sm leading-6 text-slate-600 dark:text-slate-300">
              Enter a service-health sample as the Operator. The backend builds request observations, evaluates its
              SLO, checks available evidence, and records the result. The Observer can inspect the same run history
              without submitting or changing anything.
            </p>
          </div>
          <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs leading-5 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
            <strong>[SIMULATED] Demo data only.</strong>
            <br />
            Inputs are stored as synthetic telemetry and never represented as live production measurements.
          </div>
        </div>

        <div className="mt-5 grid gap-3 md:grid-cols-2">
          <button
            type="button"
            disabled={signingIn !== null}
            onClick={() => void signIn("operator")}
            className={`flex items-start gap-3 rounded-xl border p-4 text-left transition-colors disabled:opacity-60 ${
              isOperator
                ? "border-emerald-500 bg-emerald-50 dark:bg-emerald-950/30"
                : "border-slate-200 bg-slate-50 hover:border-emerald-400 dark:border-slate-700 dark:bg-slate-950/40"
            }`}
          >
            {signingIn === "sre-oncall" ? <Loader2 className="mt-0.5 h-5 w-5 animate-spin" /> : <UserRound className="mt-0.5 h-5 w-5 text-emerald-600" />}
            <span>
              <span className="block text-sm font-bold">Operator · SRE_ONCALL</span>
              <span className="mt-1 block text-xs text-slate-600 dark:text-slate-400">
                Submit synthetic telemetry and trigger backend evaluation.
              </span>
            </span>
          </button>
          <button
            type="button"
            disabled={signingIn !== null}
            onClick={() => void signIn("observer")}
            className={`flex items-start gap-3 rounded-xl border p-4 text-left transition-colors disabled:opacity-60 ${
              demoRole === "observer"
                ? "border-sky-500 bg-sky-50 dark:bg-sky-950/30"
                : "border-slate-200 bg-slate-50 hover:border-sky-400 dark:border-slate-700 dark:bg-slate-950/40"
            }`}
          >
            {signingIn === "eng-manager" ? <Loader2 className="mt-0.5 h-5 w-5 animate-spin" /> : <LockKeyhole className="mt-0.5 h-5 w-5 text-sky-600" />}
            <span>
              <span className="block text-sm font-bold">Observer / Judge · ENGINEERING_MANAGER</span>
              <span className="mt-1 block text-xs text-slate-600 dark:text-slate-400">
                Read run history and decisions; backend rejects submissions from this role.
              </span>
            </span>
          </button>
        </div>
        <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
          {demoRole && activePersona
            ? `Signed in as ${activePersona.display_name} (${activePersona.role}).`
            : "Choose one of the two existing demo personas to begin."}
          {personas.length === 0 ? " Persona details are loading from the backend." : ""}
        </p>
      </section>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
          {error}
        </div>
      )}

      {!demoToken ? (
        <section className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center dark:border-slate-700 dark:bg-slate-900">
          <CircleHelp className="mx-auto h-8 w-8 text-slate-400" aria-hidden="true" />
          <h2 className="mt-3 font-semibold">Start with a demo role</h2>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Signing in uses the backend&apos;s seeded demo authentication; no new account or permission is created.
          </p>
        </section>
      ) : (
        <>
          {isOperator ? (
            <form onSubmit={(event) => void submit(event)} className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-bold">1. Describe the observed service behavior</h2>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                    These values create synthetic request observations. Severity is computed by the backend SLO rules; it is not an input.
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" onClick={() => applyPreset("stable")} className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:border-emerald-500 dark:border-slate-700">
                    Healthy sample
                  </button>
                  <button type="button" onClick={() => applyPreset("latency")} className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:border-amber-500 dark:border-slate-700">
                    Latency issue
                  </button>
                  <button type="button" onClick={() => applyPreset("error")} className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:border-rose-500 dark:border-slate-700">
                    Error + evidence
                  </button>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  Service
                  <select value={input.service_id} onChange={(event) => updateField("service_id", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100">
                    {services.map((service) => <option key={service.id} value={service.id}>{service.name} ({service.id})</option>)}
                    {!services.some((service) => service.id === input.service_id) && <option value={input.service_id}>{input.service_id}</option>}
                  </select>
                </label>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  Observation window (minutes)
                  <input type="number" min={1} max={60} required value={input.window_minutes} onChange={(event) => updateField("window_minutes", Number(event.target.value))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                </label>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  Requests observed
                  <input type="number" min={1} max={2000} required value={input.request_count} onChange={(event) => updateField("request_count", Number(event.target.value))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                </label>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  Failed requests
                  <input type="number" min={0} max={input.request_count} required value={input.error_count} onChange={(event) => updateField("error_count", Number(event.target.value))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                </label>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                  p99 latency (ms)
                  <input type="number" min={1} max={60000} required value={input.p99_latency_ms} onChange={(event) => updateField("p99_latency_ms", Number(event.target.value))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                </label>
              </div>

              <details className="rounded-lg border border-slate-200 p-4 dark:border-slate-700" open>
                <summary className="cursor-pointer text-sm font-semibold">2. Add optional evidence (logs, trace, and a recent change)</summary>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Evidence helps explain possible causes. Without enough evidence, the system should say so instead of guessing.
                </p>
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    Log message
                    <textarea maxLength={500} rows={3} value={input.error_message} onChange={(event) => updateField("error_message", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-normal text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                  </label>
                  <div className="space-y-3">
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300">
                      Proxy response flag (optional)
                      <select value={input.response_flag} onChange={(event) => updateField("response_flag", event.target.value as DemoInput["response_flag"])} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100">
                        <option value="">Not provided</option>
                        <option value="UO">UO · upstream overflow</option>
                        <option value="UH">UH · upstream connection failure</option>
                        <option value="URX">URX · retry limit reached</option>
                        <option value="RL">RL · rate limited</option>
                      </select>
                    </label>
                    <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300">
                      Trace ID (optional, 32 hex characters)
                      <input maxLength={32} pattern="[a-fA-F0-9]{32}" value={input.trace_id} onChange={(event) => updateField("trace_id", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 font-mono text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                    </label>
                  </div>
                </div>
                <label className="mt-4 flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={input.include_change} onChange={(event) => updateField("include_change", event.target.checked)} />
                  Include a simulated recent change record to test evidence-based attribution
                </label>
                {input.include_change && (
                  <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    <label className="text-xs font-semibold">Change source
                      <select value={input.change_event.source} onChange={(event) => updateChangeField("source", event.target.value as DemoInput["change_event"]["source"])} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950">
                        <option value="git">Git</option><option value="gitops">GitOps</option><option value="k8s_audit">Kubernetes audit</option><option value="feature_flag">Feature flag</option>
                      </select>
                    </label>
                    <label className="text-xs font-semibold">Object type
                      <input required value={input.change_event.object_kind} onChange={(event) => updateChangeField("object_kind", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
                    </label>
                    <label className="text-xs font-semibold">Object name
                      <input required value={input.change_event.object_name} onChange={(event) => updateChangeField("object_name", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
                    </label>
                    <label className="text-xs font-semibold sm:col-span-2 lg:col-span-1">Changed field
                      <input required value={input.change_event.field_path} onChange={(event) => updateChangeField("field_path", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
                    </label>
                    <label className="text-xs font-semibold">Previous value
                      <input value={input.change_event.previous_value} onChange={(event) => updateChangeField("previous_value", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
                    </label>
                    <label className="text-xs font-semibold">New value
                      <input value={input.change_event.current_value} onChange={(event) => updateChangeField("current_value", event.target.value)} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950" />
                    </label>
                  </div>
                )}
              </details>

              <button type="submit" disabled={busy} className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-60">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Activity className="h-4 w-4" aria-hidden="true" />}
                {busy ? "Sending to backend and evaluating…" : "Submit telemetry to backend"}
              </button>
            </form>
          ) : (
            <section className="rounded-xl border border-sky-300 bg-sky-50 p-4 text-sm text-sky-900 dark:border-sky-900 dark:bg-sky-950/30 dark:text-sky-200">
              <div className="flex items-center gap-2 font-semibold"><ShieldCheck className="h-4 w-4" /> Read-only Observer view</div>
              <p className="mt-1">Submission controls are unavailable for this view. The API also enforces this restriction independently.</p>
            </section>
          )}

          {result && (
            <section aria-live="polite" className="rounded-2xl border border-emerald-300 bg-white p-5 shadow-sm dark:border-emerald-900 dark:bg-slate-900">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" /> Backend evaluation received
                  </div>
                  <h2 className="mt-2 text-lg font-bold">Run {result.incident.id} · {serviceName(result.incident.service_id)}</h2>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{result.incident.severity_reason}</p>
                </div>
                <span className={`rounded-full border px-3 py-1 text-xs font-bold ${severityStyle(result.incident.severity)}`}>
                  {result.incident.severity} · {result.incident.status}
                </span>
              </div>
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950/50"><div className="text-xs text-slate-500">Provenance</div><div className="mt-1 font-mono text-sm font-bold">[{result.incident.origin_badge}]</div></div>
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950/50"><div className="text-xs text-slate-500">Request failures</div><div className="mt-1 font-mono text-sm font-bold">{result.sli_requests?.raw_errors ?? "—"} / {result.sli_requests?.raw_total ?? "—"}</div></div>
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950/50"><div className="text-xs text-slate-500">Computed p99 · simulated</div><div className="mt-1 font-mono text-sm font-bold">{result.sli_requests?.p99_latency_ms.toFixed(0) ?? "—"} ms</div></div>
                <div className="rounded-lg bg-slate-50 p-3 dark:bg-slate-950/50"><div className="text-xs text-slate-500">Evidence items</div><div className="mt-1 font-mono text-sm font-bold">{result.correlation.evidence_items.length}</div></div>
              </div>
              <p className="mt-4 text-sm">
                <strong>Attribution:</strong>{" "}
                {result.incident.attributed_cause
                  ? result.incident.attributed_cause.narrative
                  : "No cause was attributed from this evidence. The system keeps the result unassigned rather than inventing a cause."}
              </p>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-3 text-xs dark:border-slate-800">
                <span className="font-mono text-slate-600 dark:text-slate-300">Request ID: {result.request_id}</span>
                <span className="font-mono text-slate-500">Dataset: {result.dataset_id}</span>
                <Link href={`/ops?incident=${result.incident.id}`} className="inline-flex items-center gap-1 font-semibold text-emerald-700 hover:underline dark:text-emerald-300">
                  Open incident workbench <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </section>
          )}

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold">3. Shared backend run history</h2>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                  Runs are fetched from the API and linked to incident audit events using the request ID.
                </p>
              </div>
              <button type="button" disabled={!demoToken || busy} onClick={() => demoToken && void loadRuns(demoToken).catch((err: unknown) => setError(err instanceof ApiError ? err.message : "Could not load demo run history."))} className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:border-emerald-500 disabled:opacity-50 dark:border-slate-700">
                Refresh history
              </button>
            </div>
            <div className="mt-4 space-y-3">
              {runs.map((run) => (
                <article key={run.request_id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-700">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-bold">{run.incident.id}</span>
                        <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${severityStyle(run.incident.severity)}`}>{run.incident.severity} · {run.incident.status}</span>
                        <span className="rounded bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-900 dark:bg-amber-950 dark:text-amber-200">[{run.incident.origin_badge}]</span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">{serviceName(run.incident.service_id)} · submitted {friendlyDate(run.submitted_at)}</p>
                    </div>
                    <Link href={`/ops?incident=${run.incident.id}`} className="text-xs font-semibold text-emerald-700 hover:underline dark:text-emerald-300">View incident</Link>
                  </div>
                  <p className="mt-3 text-sm"><strong>Backend reason:</strong> {run.incident.severity_reason}</p>
                  <p className="mt-1 text-sm"><strong>Evidence conclusion:</strong> {run.incident.attributed_cause?.narrative ?? "No cause attributed; evidence was insufficient or no change matched."}</p>
                  <div className="mt-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-950/50">
                    <p className="font-mono text-[11px] text-slate-700 dark:text-slate-300">Request ID: {run.request_id}</p>
                    <p className="mt-1 text-[11px] text-slate-500">Dataset {run.dataset_id} · {run.input.request_count} requests · {run.input.error_count} errors · {run.events.length} linked audit events</p>
                    {run.events.length > 0 && (
                      <ol className="mt-2 space-y-1 border-l border-slate-300 pl-3 dark:border-slate-700">
                        {run.events.map((item) => (
                          <li key={item.event_id} className="text-[11px] text-slate-600 dark:text-slate-400">
                            <span className="font-mono font-semibold">{item.event_type}</span> · {item.actor} · {friendlyDate(item.timestamp)}
                          </li>
                        ))}
                      </ol>
                    )}
                  </div>
                </article>
              ))}
              {runs.length === 0 && (
                <div className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500 dark:border-slate-700">
                  <Database className="mx-auto h-6 w-6" aria-hidden="true" />
                  <p className="mt-2">No demo submissions have been recorded yet.</p>
                </div>
              )}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
