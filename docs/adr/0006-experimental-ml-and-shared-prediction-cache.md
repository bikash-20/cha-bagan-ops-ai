# 0006 — Keep Experimental ML Advisory-Only and Cache Predictions in Redis

Status: accepted

## Context

The demo needs to show root-cause candidate ranking and short-horizon deterioration
prediction without allowing a synthetic-trained model to override evidence-based
incident decisions. The HA API replicas also benefit from sharing repeated prediction
results. These requirements are different from durable incident state, audit history,
or background-job delivery.

## Decision

- Train and evaluate the Random Forest/XGBoost candidate rankers and XGBoost
  deterioration predictor using the checked-in synthetic datasets and reproducible
  training command. Publish model provenance and limitations in the model card and
  Admin UI.
- Root-cause ML receives candidates already produced by the deterministic evidence
  pipeline and returns a separate advisory ranking. It cannot invent candidates,
  add evidence, change attribution/abstention, or bypass safety.
- Failure prediction accepts bounded operator-supplied metrics and returns a
  15-minute advisory. It is not automatically populated from Prometheus and cannot
  trigger remediation.
- Use optional Redis only as a shared, expiring cache for model predictions. Cache
  keys include model version and normalized-input digest; Redis is not a broker or
  source of truth. If Redis is unavailable, log the cache error and compute the
  prediction without cache.
- Keep Stage 8 R14 separate: explicit operator labels support calibration reporting,
  and explicit attribution corrections train the interpretable correction ranker.
  Synthetic ML labels are not treated as operator feedback.

## Consequences

- The demo can demonstrate model inference and shared caching while clearly
  distinguishing synthetic validation from production evidence.
- Loss of Redis does not affect incident records, safety decisions, or the ability to
  compute a prediction.
- Before operational use, models require independently reviewed measured data,
  time/service-separated evaluation, calibration, drift and subgroup analysis, and
  an approval process. Until then, they remain experimental.

See [`ml-experiments.md`](../ml-experiments.md),
[`architecture.md`](../architecture.md), and
[`db.md`](../db.md).
