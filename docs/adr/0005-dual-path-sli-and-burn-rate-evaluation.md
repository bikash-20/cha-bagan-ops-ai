# 0005 — Dual-Path SLI Calculation, Section 17 Errata, and Multi-Window Evaluation

Status: accepted

Naive error dashboards confuse internal pod/canary/rate-limit/retry counts with user-visible reliability (`Decision 1`) and use inconsistent Part I vs Envoy/Istio semantics (`Section 17 Errata`). We implemented a dual-path evaluator in [`src/domain_core/slo.py`](../../src/domain_core/slo.py) that computes indicators from raw request observations and metric series, surfaces counterfactual error rates per exclusion rule, reports Canary Health and Shed Rate separately, and supports explicit `objective`, `budgeting_method`, and `lookback_mode` configuration.

## Considered Options
- **Single-path metric-only query with hardcoded 5-minute `99.9%` threshold:** Rejected because R1 requires live recomputation from stored data on config change, dual-path verification, and explicit visibility into what each exclusion removed.

## Consequences
- On 5-minute Part I fixtures lacking 55 minutes of prior history (`Errata #5`), operators can toggle `lookback_mode` between `clean_prior_history` (`11.8x` 1h burn) and `steady_state_projection` (`142x`), while 72-hour Part II counters evaluate true rolling long/short windows across all 4 tiers, counter resets, scrape gaps (`No-Data` alert), `p99` latency SLIs, merchant `M-1007`, and the `/v1/payments/payout` low-traffic guard.
- Section 17 corrected numbers (`B`: `18/25,758 = 0.07%`, `D`: `11.1%` attempts / `1.08x` load amplification, `A/F/G`: `http1MaxPendingRequests` + `upstream_rq_pending_overflow`) are the default reading while Part I compatibility remains selectable per dataset.
