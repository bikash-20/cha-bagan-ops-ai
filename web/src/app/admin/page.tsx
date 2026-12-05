"use client";

import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  BarChart3,
  BrainCircuit,
  CheckCircle2,
  RefreshCw,
  Server,
  ShieldAlert,
} from "lucide-react";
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
    attribution_precision: number | null;
    attribution_reviews: number;
    correct_abstention_rate: number | null;
    abstention_reviews: number;
    evidence_path_validity: number | null;
    evidence_path_reviews: number;
    feedback_records: number;
    corrections_recorded: number;
    corrections_reused_events: number;
  };
  learning_model: {
    name: string;
    training_corrections: number;
    training_examples: number;
    latest_adjustments: Array<Record<string, unknown>>;
  };
  learning_feedback: Array<{
    feedback_id: string;
    incident_id: string;
    attribution_correct: boolean | null;
    correct_abstention: boolean | null;
    evidence_path_valid: boolean | null;
    operator_decision: string;
    operator_rationale: string;
    actor: string;
  }>;
  corrections: Array<{
    correction_id: string;
    incident_id: string;
    signal_signature: string;
    rationale: string;
    actor: string;
  }>;
}

interface MLStatus {
  available: boolean;
  training_data_origin: string | null;
  production_validated: boolean;
  root_cause: {
    model_version: string;
    selected_model: string;
    candidate_rows: number;
    incident_groups: number;
    holdout_group_count: number;
    random_forest_metrics: { top_1_accuracy: number; top_3_recall: number };
    xgboost_metrics: { top_1_accuracy: number; top_3_recall: number };
  } | null;
  failure_prediction: {
    model_version: string;
    horizon_minutes: number;
    service_groups: number;
    window_rows: number;
    positive_windows: number;
    holdout_group_count: number;
    metrics: { average_precision: number; roc_auc: number; precision_at_0_5: number; recall_at_0_5: number };
  } | null;
  lstm: { status: string; reason: string } | null;
  limitations: string[];
  cache: { enabled: boolean; backend: string; errors: number };
}

interface FailurePredictionFeatures {
  p99_latency_ms: string;
  p99_delta_5m: string;
  error_rate_pct: string;
  error_delta_5m: string;
  cpu_pct: string;
  cpu_delta_5m: string;
  memory_pct: string;
  memory_delta_5m: string;
  traffic_growth_pct: string;
  retry_rate_pct: string;
}

interface FailurePrediction {
  status: string;
  advisory_only: boolean;
  training_data_origin: string;
  model: string;
  model_version: string;
  horizon_minutes: number;
  probability: number;
  threshold: number;
  risk: string;
}

const INITIAL_FAILURE_FEATURES: FailurePredictionFeatures = {
  p99_latency_ms: "850",
  p99_delta_5m: "120",
  error_rate_pct: "1.2",
  error_delta_5m: "0.3",
  cpu_pct: "74",
  cpu_delta_5m: "8",
  memory_pct: "72",
  memory_delta_5m: "2.2",
  traffic_growth_pct: "18",
  retry_rate_pct: "2.5",
};

const FAILURE_FEATURE_FIELDS: Array<{ key: keyof FailurePredictionFeatures; label: string; step: string; min: string; max: string }> = [
  { key: "p99_latency_ms", label: "P99 latency (ms)", step: "1", min: "0", max: "60000" },
  { key: "p99_delta_5m", label: "Latency change / 5m (ms)", step: "1", min: "-60000", max: "60000" },
  { key: "error_rate_pct", label: "Error rate (%)", step: "0.1", min: "0", max: "100" },
  { key: "error_delta_5m", label: "Error-rate change / 5m", step: "0.1", min: "-100", max: "100" },
  { key: "cpu_pct", label: "CPU usage (%)", step: "0.1", min: "0", max: "100" },
  { key: "cpu_delta_5m", label: "CPU change / 5m", step: "0.1", min: "-100", max: "100" },
  { key: "memory_pct", label: "Memory usage (%)", step: "0.1", min: "0", max: "100" },
  { key: "memory_delta_5m", label: "Memory change / 5m", step: "0.1", min: "-100", max: "100" },
  { key: "traffic_growth_pct", label: "Traffic growth (%)", step: "0.1", min: "-100", max: "1000" },
  { key: "retry_rate_pct", label: "Retry rate (%)", step: "0.1", min: "0", max: "100" },
];

export default function AdminTelemetryPage() {
  const [telemetry, setTelemetry] = useState<AdminTelemetry | null>(null);
  const [calibration, setCalibration] = useState<CalibrationSummary | null>(null);
  const [mlStatus, setMlStatus] = useState<MLStatus | null>(null);
  const [failureFeatures, setFailureFeatures] = useState(INITIAL_FAILURE_FEATURES);
  const [failurePrediction, setFailurePrediction] = useState<FailurePrediction | null>(null);
  const [failurePredictionError, setFailurePredictionError] = useState<string | null>(null);
  const [predicting, setPredicting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let active = true;
    async function loadData() {
      try {
        const [tel, cal, ml] = await Promise.all([
          apiFetch<AdminTelemetry>("/api/v1/admin/telemetry", { silentAuth: true }),
          apiFetch<CalibrationSummary>("/api/v1/calibration", { silentAuth: true }),
          apiFetch<MLStatus>("/api/v1/ml/status", { silentAuth: true }),
        ]);
        if (!active) return;
        setTelemetry(tel);
        setCalibration(cal);
        setMlStatus(ml);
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

  async function submitFailurePrediction(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPredicting(true);
    setFailurePredictionError(null);
    try {
      const inputs = Object.fromEntries(
        Object.entries(failureFeatures).map(([key, value]) => [key, Number(value)]),
      );
      const prediction = await apiFetch<FailurePrediction>("/api/v1/ml/failure-prediction", {
        method: "POST",
        body: JSON.stringify(inputs),
      });
      setFailurePrediction(prediction);
    } catch (error) {
      setFailurePredictionError(error instanceof ApiError ? error.message : "Failure prediction request failed");
    } finally {
      setPredicting(false);
    }
  }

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
              {calibration?.metrics.attribution_precision == null
                ? "Not reviewed"
                : `${(calibration.metrics.attribution_precision * 100).toFixed(1)}%`}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Correct Abstention</div>
            <div className="text-lg font-bold text-slate-900 dark:text-slate-100">
              {calibration?.metrics.correct_abstention_rate == null
                ? "Not reviewed"
                : `${(calibration.metrics.correct_abstention_rate * 100).toFixed(1)}%`}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Evidence Path Validity</div>
            <div className="text-lg font-bold text-emerald-700 dark:text-emerald-400">
              {calibration?.metrics.evidence_path_validity == null
                ? "Not reviewed"
                : `${(calibration.metrics.evidence_path_validity * 100).toFixed(1)}%`}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3">
            <div className="text-[11px] text-slate-500 dark:text-slate-400">Corrections Saved / Reused</div>
            <div className="text-lg font-bold text-slate-900 dark:text-slate-100">
              {calibration?.metrics.corrections_recorded ?? 0} / {calibration?.metrics.corrections_reused_events ?? 0}x
            </div>
          </div>
        </div>

        <div className="text-[11px] text-slate-600 dark:text-slate-400">
          These rates use operator-reviewed labels only. Attribution: {calibration?.metrics.attribution_reviews ?? 0} reviews ·
          Abstention: {calibration?.metrics.abstention_reviews ?? 0} reviews · Evidence path:{" "}
          {calibration?.metrics.evidence_path_reviews ?? 0} reviews. No labels means “Not reviewed,” not a 100% score.
        </div>

        <div className="rounded-lg border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/40 dark:bg-emerald-950/25 p-2.5 space-y-1 text-xs">
          <div className="font-mono text-[10px] font-bold uppercase text-emerald-800 dark:text-emerald-300">
            R14 Learning Model · {calibration?.learning_model.name ?? "operator-correction logistic ranker"}
          </div>
          <div className="text-slate-700 dark:text-slate-300">
            Trained on {calibration?.learning_model.training_examples ?? 0} candidate labels from{" "}
            {calibration?.learning_model.training_corrections ?? 0} saved corrections. A later candidate score changes
            only when reviewed corrections match its service and signal signature, by at most ±25 points. This changes
            ranking only; it cannot change the safety gate, approval requirement, or autonomy level.
          </div>
          {(calibration?.learning_feedback.length ?? 0) > 0 && (
            <div className="space-y-1 border-t border-emerald-200/70 dark:border-emerald-800/50 pt-1.5">
              <div className="font-mono text-[10px] font-bold uppercase text-emerald-800 dark:text-emerald-300">
                Latest reviewed outcomes
              </div>
              {calibration?.learning_feedback.slice(-5).reverse().map((feedback) => (
                <div key={feedback.feedback_id} className="text-[11px] text-slate-700 dark:text-slate-300">
                  <strong>{feedback.incident_id}</strong> · attribution{" "}
                  {feedback.attribution_correct == null ? "not labeled" : feedback.attribution_correct ? "correct" : "incorrect"} ·
                  abstention{" "}
                  {feedback.correct_abstention == null ? "not labeled" : feedback.correct_abstention ? "correct" : "incorrect"} ·
                  evidence{" "}
                  {feedback.evidence_path_valid == null ? "not checked" : feedback.evidence_path_valid ? "valid" : "invalid"} ·{" "}
                  {feedback.actor}: {feedback.operator_rationale}
                </div>
              ))}
            </div>
          )}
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

      <section className="rounded-xl border border-sky-200 dark:border-sky-800 bg-white dark:bg-slate-900/90 p-4 shadow-xs space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-2">
            <BrainCircuit className="mt-0.5 h-4 w-4 text-sky-700 dark:text-sky-300" aria-hidden="true" />
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                Experimental ML Signals · Root-Cause Ranking &amp; Failure Prediction
              </h2>
              <p className="mt-1 max-w-4xl text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                These models were trained and evaluated only on generated synthetic data. Holdout metrics below are
                synthetic-only and are not evidence of production accuracy. ML results are advisory: they cannot
                override deterministic attribution, abstention, human approval, or safety controls.
              </p>
            </div>
          </div>
          <span className="rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/50 px-2 py-1 font-mono text-[10px] font-bold text-amber-900 dark:text-amber-200">
            {mlStatus?.production_validated ? "VALIDATED" : "SYNTHETIC · NOT PRODUCTION VALIDATED"}
          </span>
        </div>

        {!mlStatus?.available && (
          <div className="rounded border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/40 p-2 text-xs text-rose-800 dark:text-rose-200">
            Model artifacts are unavailable. Train the experiment before requesting predictions.
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3 space-y-1">
            <div className="text-[11px] font-bold uppercase text-slate-500 dark:text-slate-400">Root-cause benchmark</div>
            <div className="text-xs text-slate-800 dark:text-slate-200">
              Selected: <strong>{mlStatus?.root_cause?.selected_model ?? "unavailable"}</strong> ·{" "}
              {mlStatus?.root_cause?.candidate_rows.toLocaleString() ?? 0} candidate rows from{" "}
              {mlStatus?.root_cause?.incident_groups.toLocaleString() ?? 0} synthetic incident groups.
            </div>
            <div className="text-[11px] text-slate-600 dark:text-slate-400">
              Random Forest top-1 {((mlStatus?.root_cause?.random_forest_metrics.top_1_accuracy ?? 0) * 100).toFixed(1)}% ·
              XGBoost top-1 {((mlStatus?.root_cause?.xgboost_metrics.top_1_accuracy ?? 0) * 100).toFixed(1)}% · holdout{" "}
              {mlStatus?.root_cause?.holdout_group_count ?? 0} groups.
            </div>
            <div className="text-[10px] text-slate-500 dark:text-slate-400">
              Inference only reorders changes that deterministic correlation already found evidence for.
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3 space-y-1">
            <div className="text-[11px] font-bold uppercase text-slate-500 dark:text-slate-400">Deterioration model</div>
            <div className="text-xs text-slate-800 dark:text-slate-200">
              XGBoost estimates a synthetic-data risk signal for the next{" "}
              {mlStatus?.failure_prediction?.horizon_minutes ?? 15} minutes.
            </div>
            <div className="text-[11px] text-slate-600 dark:text-slate-400">
              {mlStatus?.failure_prediction?.window_rows.toLocaleString() ?? 0} telemetry windows across{" "}
              {mlStatus?.failure_prediction?.service_groups ?? 0} synthetic service streams ·{" "}
              {((mlStatus?.failure_prediction?.metrics.average_precision ?? 0) * 100).toFixed(1)}% synthetic holdout
              average precision.
            </div>
            <div className="text-[10px] text-slate-500 dark:text-slate-400">
              LSTM deferred: no independently labelled real sequential history exists.
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3 space-y-1">
            <div className="text-[11px] font-bold uppercase text-slate-500 dark:text-slate-400">Shared prediction cache</div>
            <div className="flex items-center gap-1.5 text-xs text-slate-800 dark:text-slate-200">
              <Activity className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" aria-hidden="true" />
              {mlStatus?.cache.enabled ? "Redis configured" : "Disabled outside configured Redis environments"}
            </div>
            <div className="text-[11px] text-slate-600 dark:text-slate-400">
              Cache errors: {mlStatus?.cache.errors ?? 0}. Cache failures fall back to uncached inference; they never
              block a prediction or change safety decisions.
            </div>
            <div className="text-[10px] text-slate-500 dark:text-slate-400">
              Versioned keys · 60s prediction TTL · 300s root-ranking TTL.
            </div>
          </div>
        </div>

        <form onSubmit={(event) => void submitFailurePrediction(event)} className="space-y-3 border-t border-slate-200 dark:border-slate-800 pt-3">
          <div>
            <h3 className="text-xs font-bold text-slate-900 dark:text-slate-100">Try a 15-minute prediction</h3>
            <p className="text-[11px] text-slate-600 dark:text-slate-400">
              Enter current readings and 5-minute changes. These are operator-supplied values, not an automatic live
              Prometheus feed. The result is a synthetic-trained advisory score.
            </p>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
            {FAILURE_FEATURE_FIELDS.map((field) => (
              <div key={field.key}>
                <label htmlFor={`ml-${field.key}`} className="mb-1 block text-[10px] font-semibold text-slate-600 dark:text-slate-400">
                  {field.label}
                </label>
                <input
                  id={`ml-${field.key}`}
                  type="number"
                  required
                  min={field.min}
                  max={field.max}
                  step={field.step}
                  value={failureFeatures[field.key]}
                  onChange={(event) =>
                    setFailureFeatures((current) => ({ ...current, [field.key]: event.target.value }))
                  }
                  className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1.5 text-xs text-slate-900 dark:text-slate-100"
                />
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="submit"
              disabled={predicting || !mlStatus?.available}
              className="rounded-md bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {predicting ? "Scoring..." : "Predict deterioration"}
            </button>
            {failurePredictionError && (
              <span role="alert" className="text-xs text-rose-700 dark:text-rose-300">
                {failurePredictionError}
              </span>
            )}
          </div>
          {failurePrediction && (
            <div
              role="status"
              className={`rounded-lg border p-3 text-xs ${
                failurePrediction.risk === "elevated"
                  ? "border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 text-amber-950 dark:text-amber-200"
                  : "border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-950 dark:text-emerald-200"
              }`}
            >
              <strong>
                {failurePrediction.risk === "elevated" ? "Elevated model signal" : "No elevated model signal"} ·{" "}
                {(failurePrediction.probability * 100).toFixed(1)}%
              </strong>
              <span className="ml-1">
                within {failurePrediction.horizon_minutes} minutes (experimental {failurePrediction.model} ·{" "}
                {failurePrediction.training_data_origin} data). This is not a diagnosis or remediation instruction.
              </span>
            </div>
          )}
        </form>

        <div className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
          Generated artifacts: datasets/ml/root_cause_candidates_synthetic.csv · datasets/ml/failure_windows_synthetic.csv · models/model_card.json
        </div>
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
