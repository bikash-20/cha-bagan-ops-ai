from __future__ import annotations

import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import average_precision_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit
from xgboost import XGBClassifier

from adapters.ml.features import (
    FAILURE_FEATURES,
    ROOT_CAUSE_FEATURES,
    failure_features,
    root_cause_features,
)

TRAINING_SEED = 20261205
ROOT_CAUSE_MODEL_VERSION = "root-cause-xgb-v1"
FAILURE_MODEL_VERSION = "failure-xgb-15m-v1"
ROOT_MODES = (
    "upstream_pool_or_queue_overflow",
    "mesh_local_rate_limit",
    "retry_amplification_or_exhaustion",
    "upstream_host_ejection",
    "upstream_application_or_dependency_error",
)
_FAMILY_FOR_MODE = {
    "upstream_pool_or_queue_overflow": "pool",
    "mesh_local_rate_limit": "rate_limit",
    "retry_amplification_or_exhaustion": "retry",
    "upstream_host_ejection": "outlier",
    "upstream_application_or_dependency_error": "upstream",
}
_FIELD_FOR_FAMILY = {
    "pool": "connectionPool.maxConnections",
    "rate_limit": "tokens_per_fill",
    "retry": "retries.attempts",
    "outlier": "outlierDetection.consecutive5xx",
    "upstream": "database.dependency",
    "other": "deployment.image",
}
_SOURCE_FOR_FAMILY = {
    "pool": ("git", "gitops", "k8s_audit"),
    "rate_limit": ("feature_flag", "k8s_audit"),
    "retry": ("git", "gitops"),
    "outlier": ("git", "k8s_audit"),
    "upstream": ("feature_flag", "k8s_audit", "gitops"),
    "other": ("git", "gitops", "feature_flag", "k8s_audit"),
}
_FAILURE_THRESHOLDS = {
    "p99_latency_ms": 1000.0,
    "error_rate_pct": 2.5,
    "cpu_pct": 90.0,
    "memory_pct": 90.0,
}


def generate_root_cause_rows(
    incident_groups: int = 800,
    candidates_per_group: int = 5,
    seed: int = TRAINING_SEED,
) -> list[dict[str, Any]]:
    """Generate an independent synthetic candidate dataset; fixture scenarios are not labels."""
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    families = tuple(_FAMILY_FOR_MODE.values())

    for group_index in range(incident_groups):
        mode = rng.choice(ROOT_MODES)
        correct_family = _FAMILY_FOR_MODE[mode]
        candidate_families = [correct_family]
        decoy_families = [family for family in families if family != correct_family] + ["other"]
        while len(candidate_families) < candidates_per_group:
            candidate_families.append(rng.choice(decoy_families))
        rng.shuffle(candidate_families)
        preferred_index = candidate_families.index(correct_family)
        if rng.random() < 0.85:
            correct_index = preferred_index
        else:
            correct_index = rng.choice(
                [index for index in range(candidates_per_group) if index != preferred_index]
            )

        for candidate_index, family in enumerate(candidate_families):
            label = int(candidate_index == correct_index)
            source_options = _SOURCE_FOR_FAMILY[family]
            source = rng.choice(source_options)
            is_correct = bool(label)
            score = rng.randint(65, 125) if is_correct else rng.randint(-35, 95)
            if rng.random() < 0.08:
                score = rng.randint(20, 115)
            support_count = rng.randint(1, 4) if is_correct else rng.randint(0, 3)
            contradiction_count = rng.randint(0, 1) if is_correct else rng.randint(0, 4)
            numeric_drop = int(family in ("pool", "rate_limit", "retry") and rng.random() < 0.78)
            if is_correct and family in ("pool", "rate_limit", "retry") and rng.random() < 0.9:
                numeric_drop = 1
            previous_value = "200" if numeric_drop else "100"
            current_value = "20" if numeric_drop else "120"
            candidate = {
                "source": source,
                "field_path": _FIELD_FOR_FAMILY[family],
                "object_label": _FIELD_FOR_FAMILY[family],
                "previous_value": previous_value,
                "current_value": current_value,
                "score": score,
                "supporting_signals": [f"synthetic-evidence-{i}" for i in range(support_count)],
                "contradicting_signals": [f"synthetic-conflict-{i}" for i in range(contradiction_count)],
            }
            row = {
                "incident_group": f"SIM-INC-{group_index:05d}",
                "candidate_index": candidate_index,
                "data_origin": "SIMULATED",
                "label": label,
                **dict(zip(ROOT_CAUSE_FEATURES, root_cause_features(candidate, (mode,)), strict=True)),
            }
            rows.append(row)

    return rows


def generate_failure_rows(
    service_count: int = 240,
    intervals: int = 48,
    horizon_steps: int = 3,
    seed: int = TRAINING_SEED,
) -> list[dict[str, Any]]:
    """Generate synthetic 5-minute telemetry windows labelled by a breach in the next 15 minutes."""
    rng = random.Random(seed + 1)
    rows: list[dict[str, Any]] = []

    for service_index in range(service_count):
        base = {
            "p99_latency_ms": rng.uniform(150, 500),
            "error_rate_pct": rng.uniform(0.05, 0.8),
            "cpu_pct": rng.uniform(20, 58),
            "memory_pct": rng.uniform(30, 72),
        }
        incident_start = rng.randint(13, intervals - 12) if rng.random() < 0.62 else None
        slopes = {
            "p99_latency_ms": rng.uniform(35, 100),
            "error_rate_pct": rng.uniform(0.15, 0.65),
            "cpu_pct": rng.uniform(2.0, 6.5),
            "memory_pct": rng.uniform(1.0, 3.5),
        }
        active_metric = rng.choice(tuple(slopes)) if incident_start is not None else None
        series: list[dict[str, float]] = []

        for interval in range(intervals):
            ramp = max(0, interval - (incident_start - 7)) if incident_start is not None else 0
            values = {
                "p99_latency_ms": max(20.0, base["p99_latency_ms"] + rng.gauss(0, 18)),
                "error_rate_pct": max(0.0, base["error_rate_pct"] + rng.gauss(0, 0.08)),
                "cpu_pct": min(100.0, max(0.0, base["cpu_pct"] + rng.gauss(0, 1.5))),
                "memory_pct": min(100.0, max(0.0, base["memory_pct"] + rng.gauss(0, 1.0))),
            }
            if active_metric is not None:
                values[active_metric] += ramp * slopes[active_metric]
            if incident_start is not None and active_metric != "p99_latency_ms":
                values["p99_latency_ms"] += max(0, ramp - 2) * slopes["p99_latency_ms"] * 0.25
            if incident_start is not None and active_metric != "error_rate_pct":
                values["error_rate_pct"] += max(0, ramp - 2) * slopes["error_rate_pct"] * 0.2
            values["cpu_pct"] = min(100.0, values["cpu_pct"])
            values["memory_pct"] = min(100.0, values["memory_pct"])
            series.append(values)

        for interval in range(1, intervals - horizon_steps):
            current = series[interval]
            previous = series[interval - 1]
            future = series[interval + 1 : interval + horizon_steps + 1]
            label = int(
                any(
                    any(point[metric] >= threshold for metric, threshold in _FAILURE_THRESHOLDS.items())
                    for point in future
                )
            )
            observation = {
                "p99_latency_ms": current["p99_latency_ms"],
                "p99_delta_5m": current["p99_latency_ms"] - previous["p99_latency_ms"],
                "error_rate_pct": current["error_rate_pct"],
                "error_delta_5m": current["error_rate_pct"] - previous["error_rate_pct"],
                "cpu_pct": current["cpu_pct"],
                "cpu_delta_5m": current["cpu_pct"] - previous["cpu_pct"],
                "memory_pct": current["memory_pct"],
                "memory_delta_5m": current["memory_pct"] - previous["memory_pct"],
                "traffic_growth_pct": rng.uniform(-5.0, 35.0) + (5.0 if incident_start is not None and interval >= incident_start - 7 else 0.0),
                "retry_rate_pct": max(
                    0.0,
                    rng.uniform(0.0, 2.0)
                    + (current["error_rate_pct"] * 0.45 if incident_start is not None else 0.0),
                ),
            }
            rows.append(
                {
                    "service_group": f"SIM-SVC-{service_index:04d}",
                    "interval_index": interval,
                    "data_origin": "SIMULATED",
                    "label": label,
                    **dict(zip(FAILURE_FEATURES, failure_features(observation), strict=True)),
                }
            )

    return rows


def _write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _grouped_top_k(
    groups: np.ndarray,
    labels: np.ndarray,
    probabilities: np.ndarray,
) -> dict[str, float]:
    grouped: defaultdict[str, list[tuple[float, int]]] = defaultdict(list)
    for group, label, probability in zip(groups, labels, probabilities, strict=True):
        grouped[str(group)].append((float(probability), int(label)))
    top_one = []
    top_three = []
    for candidates in grouped.values():
        ranked = sorted(candidates, key=lambda candidate: candidate[0], reverse=True)
        top_one.append(float(ranked[0][1] == 1))
        top_three.append(float(any(label == 1 for _, label in ranked[:3])))
    return {
        "incident_groups": float(len(grouped)),
        "top_1_accuracy": float(np.mean(top_one)),
        "top_3_recall": float(np.mean(top_three)),
    }


def _classifier_metrics(labels: np.ndarray, probabilities: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    predictions = probabilities >= threshold
    return {
        "average_precision": float(average_precision_score(labels, probabilities)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "precision_at_0_5": float(precision_score(labels, predictions, zero_division=0)),
        "recall_at_0_5": float(recall_score(labels, predictions, zero_division=0)),
        "threshold": threshold,
    }


def train_and_save(
    project_root: Path,
    seed: int = TRAINING_SEED,
    incident_groups: int = 800,
    service_count: int = 240,
) -> dict[str, Any]:
    dataset_dir = project_root / "datasets" / "ml"
    model_dir = project_root / "models"
    model_dir.mkdir(parents=True, exist_ok=True)

    root_rows = generate_root_cause_rows(incident_groups=incident_groups, seed=seed)
    failure_rows = generate_failure_rows(service_count=service_count, seed=seed)
    _write_rows(dataset_dir / "root_cause_candidates_synthetic.csv", root_rows)
    _write_rows(dataset_dir / "failure_windows_synthetic.csv", failure_rows)

    root_x = np.asarray([[row[name] for name in ROOT_CAUSE_FEATURES] for row in root_rows], dtype=np.float32)
    root_y = np.asarray([row["label"] for row in root_rows], dtype=np.int32)
    root_groups = np.asarray([row["incident_group"] for row in root_rows])
    root_split = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
    root_train, root_test = next(root_split.split(root_x, root_y, groups=root_groups))

    random_forest = RandomForestClassifier(
        n_estimators=180,
        max_depth=8,
        min_samples_leaf=2,
        class_weight="balanced_subsample",
        random_state=seed,
        n_jobs=1,
    )
    random_forest.fit(root_x[root_train], root_y[root_train])
    forest_probabilities = random_forest.predict_proba(root_x[root_test])[:, 1]
    forest_metrics = _classifier_metrics(root_y[root_test], forest_probabilities) | _grouped_top_k(
        root_groups[root_test], root_y[root_test], forest_probabilities
    )
    joblib.dump(random_forest, model_dir / "root_cause_random_forest.joblib")

    root_xgb = XGBClassifier(
        n_estimators=140,
        max_depth=4,
        learning_rate=0.07,
        min_child_weight=2,
        subsample=0.9,
        colsample_bytree=0.9,
        reg_lambda=2.0,
        eval_metric="logloss",
        tree_method="hist",
        n_jobs=1,
        random_state=seed,
    )
    root_xgb.fit(root_x[root_train], root_y[root_train])
    xgb_probabilities = root_xgb.predict_proba(root_x[root_test])[:, 1]
    xgb_metrics = _classifier_metrics(root_y[root_test], xgb_probabilities) | _grouped_top_k(
        root_groups[root_test], root_y[root_test], xgb_probabilities
    )
    root_xgb.save_model(model_dir / "root_cause_xgboost.json")
    selected_root_model = (
        "xgboost"
        if (xgb_metrics["top_1_accuracy"], xgb_metrics["top_3_recall"])
        >= (forest_metrics["top_1_accuracy"], forest_metrics["top_3_recall"])
        else "random_forest"
    )

    failure_x = np.asarray(
        [[row[name] for name in FAILURE_FEATURES] for row in failure_rows],
        dtype=np.float32,
    )
    failure_y = np.asarray([row["label"] for row in failure_rows], dtype=np.int32)
    failure_groups = np.asarray([row["service_group"] for row in failure_rows])
    failure_split = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
    failure_train, failure_test = next(failure_split.split(failure_x, failure_y, groups=failure_groups))
    failure_model = XGBClassifier(
        n_estimators=160,
        max_depth=4,
        learning_rate=0.06,
        min_child_weight=3,
        subsample=0.9,
        colsample_bytree=0.9,
        reg_lambda=2.0,
        eval_metric="logloss",
        tree_method="hist",
        n_jobs=1,
        random_state=seed,
    )
    failure_model.fit(failure_x[failure_train], failure_y[failure_train])
    failure_probabilities = failure_model.predict_proba(failure_x[failure_test])[:, 1]
    failure_metrics = _classifier_metrics(failure_y[failure_test], failure_probabilities)
    failure_model.save_model(model_dir / "failure_prediction_xgboost.json")

    card: dict[str, Any] = {
        "training_data_origin": "SIMULATED",
        "production_validated": False,
        "seed": seed,
        "generator": "adapters.ml.training",
        "root_cause": {
            "model_version": ROOT_CAUSE_MODEL_VERSION,
            "selected_model": selected_root_model,
            "candidate_rows": len(root_rows),
            "incident_groups": incident_groups,
            "positive_candidate_rows": int(root_y.sum()),
            "feature_names": list(ROOT_CAUSE_FEATURES),
            "holdout_group_count": len(set(root_groups[root_test])),
            "random_forest_metrics": forest_metrics,
            "xgboost_metrics": xgb_metrics,
        },
        "failure_prediction": {
            "model_version": FAILURE_MODEL_VERSION,
            "model": "XGBoost",
            "horizon_minutes": 15,
            "service_groups": service_count,
            "window_rows": len(failure_rows),
            "positive_windows": int(failure_y.sum()),
            "feature_names": list(FAILURE_FEATURES),
            "holdout_group_count": len(set(failure_groups[failure_test])),
            "metrics": failure_metrics,
        },
        "lstm": {
            "status": "deferred",
            "reason": "No independently labelled real sequential incident history is available; synthetic-only LSTM results would not establish production value.",
        },
        "limitations": [
            "All training and holdout rows are generated and labelled synthetically.",
            "Metrics describe a synthetic holdout only and must not be interpreted as production accuracy.",
            "Root-cause ML is advisory and only reorders candidates already produced from correlated change evidence.",
            "Failure predictions are advisory and do not trigger remediation.",
        ],
    }
    (model_dir / "model_card.json").write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
    return card


def main() -> None:
    parser = argparse.ArgumentParser(description="Train experimental models on explicitly synthetic datasets.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--seed", type=int, default=TRAINING_SEED)
    parser.add_argument("--incident-groups", type=int, default=800)
    parser.add_argument("--service-count", type=int, default=240)
    args = parser.parse_args()
    report = train_and_save(
        args.root,
        seed=args.seed,
        incident_groups=args.incident_groups,
        service_count=args.service_count,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
