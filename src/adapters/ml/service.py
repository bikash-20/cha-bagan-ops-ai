from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from xgboost import XGBClassifier

from adapters.ml.cache import PredictionCache, create_prediction_cache, prediction_cache_key
from adapters.ml.features import (
    FAILURE_FEATURES,
    ROOT_CAUSE_FEATURES,
    failure_features,
    root_cause_features,
)

ROOT_CAUSE_CACHE_TTL_SECONDS = 300
FAILURE_CACHE_TTL_SECONDS = 60


class MLModelService:
    def __init__(
        self,
        model_dir: Path,
        redis_url: str | None = None,
        cache: PredictionCache | None = None,
    ) -> None:
        self.model_dir = model_dir
        self._cache = cache or create_prediction_cache(redis_url)
        card_path = model_dir / "model_card.json"
        self._model_card = json.loads(card_path.read_text(encoding="utf-8")) if card_path.exists() else None
        self._root_model: Any | None = None
        self._failure_model: XGBClassifier | None = None

        if self._model_card is not None:
            root_metadata = self._model_card["root_cause"]
            if root_metadata["selected_model"] == "random_forest":
                self._root_model = joblib.load(model_dir / "root_cause_random_forest.joblib")
            elif root_metadata["selected_model"] == "xgboost":
                self._root_model = XGBClassifier()
                self._root_model.load_model(model_dir / "root_cause_xgboost.json")
            else:
                raise ValueError(f"Unsupported root-cause model: {root_metadata['selected_model']}")
            self._failure_model = XGBClassifier()
            self._failure_model.load_model(model_dir / "failure_prediction_xgboost.json")

    def status(self) -> dict[str, Any]:
        return {
            "available": self._model_card is not None,
            "training_data_origin": (
                self._model_card.get("training_data_origin") if self._model_card else None
            ),
            "production_validated": (
                bool(self._model_card.get("production_validated")) if self._model_card else False
            ),
            "root_cause": self._model_card.get("root_cause") if self._model_card else None,
            "failure_prediction": (
                self._model_card.get("failure_prediction") if self._model_card else None
            ),
            "lstm": self._model_card.get("lstm") if self._model_card else None,
            "limitations": self._model_card.get("limitations", []) if self._model_card else [],
            "cache": self._cache.status(),
        }

    def rank_root_causes(
        self,
        candidates: Sequence[Mapping[str, Any]],
        modes: Sequence[str],
    ) -> dict[str, Any]:
        if not candidates:
            return {
                "status": "no_evidence_backed_candidates",
                "advisory_only": True,
                "ranked_candidates": [],
            }
        if self._root_model is None or self._model_card is None:
            return {
                "status": "model_unavailable",
                "advisory_only": True,
                "ranked_candidates": [],
            }

        model_info = self._model_card["root_cause"]
        payload = {"modes": list(modes), "candidates": list(candidates)}
        cache_key = prediction_cache_key("root-cause", model_info["model_version"], payload)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        feature_rows = np.asarray(
            [root_cause_features(candidate, modes) for candidate in candidates],
            dtype=np.float32,
        ).reshape((-1, len(ROOT_CAUSE_FEATURES)))
        probabilities = self._root_model.predict_proba(feature_rows)[:, 1]
        ranked = sorted(
            enumerate(candidates),
            key=lambda item: (-float(probabilities[item[0]]), item[0]),
        )
        result = {
            "status": "ranked",
            "advisory_only": True,
            "training_data_origin": "SIMULATED",
            "model": model_info["selected_model"],
            "model_version": model_info["model_version"],
            "ranked_candidates": [
                {
                    "candidate_id": candidate.get("change_id"),
                    "source": candidate.get("source"),
                    "object_label": candidate.get("object_label"),
                    "field_path": candidate.get("field_path"),
                    "rule_score": candidate.get("score"),
                    "original_rank": index + 1,
                    "model_rank": rank + 1,
                    "model_probability": round(float(probabilities[index]), 6),
                    "supporting_signals": list(candidate.get("supporting_signals") or []),
                }
                for rank, (index, candidate) in enumerate(ranked)
            ],
        }
        self._cache.put(cache_key, result, ROOT_CAUSE_CACHE_TTL_SECONDS)
        return result

    def predict_failure(self, observation: Mapping[str, Any]) -> dict[str, Any]:
        if self._failure_model is None or self._model_card is None:
            return {
                "status": "model_unavailable",
                "advisory_only": True,
                "training_data_origin": "SIMULATED",
            }

        model_info = self._model_card["failure_prediction"]
        payload = {name: float(observation[name]) for name in FAILURE_FEATURES}
        cache_key = prediction_cache_key("failure", model_info["model_version"], payload)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        feature_row = np.asarray([failure_features(payload)], dtype=np.float32)
        probability = float(self._failure_model.predict_proba(feature_row)[0, 1])
        threshold = float(model_info["metrics"]["threshold"])
        result = {
            "status": "predicted",
            "advisory_only": True,
            "training_data_origin": "SIMULATED",
            "model": model_info["model"],
            "model_version": model_info["model_version"],
            "horizon_minutes": model_info["horizon_minutes"],
            "probability": round(probability, 6),
            "threshold": threshold,
            "risk": "elevated" if probability >= threshold else "not_elevated",
            "input_features": payload,
        }
        self._cache.put(cache_key, result, FAILURE_CACHE_TTL_SECONDS)
        return result
