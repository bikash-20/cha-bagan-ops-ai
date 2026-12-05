# Experimental ML Models and Shared Prediction Cache

## Status and boundaries

The Random Forest/XGBoost root-cause ranker and XGBoost deterioration predictor are research/demo adapters, not production-validated models. Every training and holdout row described here is synthetic. The current model must not be used to claim real-world accuracy or to trigger a remediation.

The existing deterministic correlation, mechanism attribution, and evidence-based abstention remain authoritative. Root-cause ML only reorders candidates that already have independent supporting signals; it cannot add evidence, change the attributed cause, or bypass a safety gate. Failure prediction is an advisory signal only.

## Datasets and training

Reproduce the deterministic training run from the repository root:

```bash
uv run python -m adapters.ml.training --root .
```

Default training uses seed `20261205` and writes:

| Dataset | Rows | Synthetic groups | Label |
|---|---:|---:|---|
| `datasets/ml/root_cause_candidates_synthetic.csv` | 4,000 candidate rows | 800 incident groups | Which candidate is the generated target for an incident |
| `datasets/ml/failure_windows_synthetic.csv` | 10,560 telemetry windows | 240 service streams | Whether a configured SLI/resource threshold is crossed within the next 15 minutes |

The candidate ranker benchmarks Random Forest and XGBoost. The failure model uses XGBoost. Both evaluations hold out entire incident/service groups (25% split), rather than randomly splitting adjacent rows from the same group. The reproducible model card and fitted artifacts are under `models/`.

The latest deterministic synthetic holdout reported:

| Experiment | Model | Synthetic holdout result |
|---|---|---|
| Root-cause candidate ranking | Random Forest | Top-1 accuracy 96.5%; Top-3 recall 100% |
| Root-cause candidate ranking | XGBoost (selected on metric tie-break) | Top-1 accuracy 96.5%; Top-3 recall 100% |
| 15-minute deterioration | XGBoost | Average precision 99.5%; ROC AUC 99.9%; precision 94.8%; recall 98.5% at threshold 0.5 |

These are measurements of the generator's synthetic patterns, not estimates of production performance. The generated labels are intentionally available only to the training/evaluation pipeline and are never inferred from the repository's fixture scenarios.

An LSTM is deferred: no independently labelled real sequential incident history is available, so an LSTM trained on generated traces would add complexity without credible evidence of value.

## Inference and API

- `GET /api/v1/ml/status` reports model provenance, synthetic evaluation metrics, and cache configuration.
- Incident evaluation stores `root_cause_ml_advisory` alongside (but separate from) the deterministic incident result.
- `POST /api/v1/ml/failure-prediction` accepts bounded operator-supplied metric values and returns a 15-minute experimental risk score. It is not currently connected to an automatic Prometheus polling pipeline.
- The `/admin` page displays provenance and limitations and includes a small prediction form. It labels all submitted readings as operator-supplied and all model output as advisory.

## Redis cache

The HA Compose stack runs Redis on its private Compose network with no published host port. Both API replicas share model-prediction cache entries. Root-cause rankings use a 300-second TTL; failure predictions use a 60-second TTL. Cache keys include a model version and a hash of the normalized input.

Redis is optional. When `REDIS_URL` is unset, caching is disabled. If Redis reads or writes fail, the application logs the cache error and computes/returns the prediction without cache; Redis is never the source of truth and cannot alter evidence or safety decisions.

## Production-readiness requirements

Before any operational reliance, replace synthetic training rows with independently reviewed measured telemetry and incident labels, establish time- and service-separated evaluation, calibrate the probability/decision threshold against the intended use, assess drift and subgroup failure modes, and require an operator approval process. Keep deterministic evidence and safety controls authoritative throughout.
