"""Interpretable online correction ranker for Stage 8 (R14)."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


def _features(
    *,
    service_id: str,
    signal_signature: str,
    object_kind: str | None,
    object_name: str | None,
    field: str | None,
) -> tuple[str, ...]:
    normalized_field = str(field or "").strip()
    normalized_object = str(object_name or "").strip()
    normalized_kind = str(object_kind or "").strip()
    return tuple(
        feature
        for feature in (
            f"service={service_id}",
            f"signal={signal_signature}",
            f"kind={normalized_kind}" if normalized_kind else "",
            f"object={normalized_object}" if normalized_object else "",
            f"field={normalized_field}" if normalized_field else "",
            f"signal_field={signal_signature}|{normalized_field}" if normalized_field else "",
            f"service_field={service_id}|{normalized_field}" if normalized_field else "",
        )
        if feature
    )


def _field(record: dict[str, Any]) -> str | None:
    value = record.get("field") or record.get("field_path")
    return str(value) if value else None


@dataclass(frozen=True, slots=True)
class LearningScore:
    """Model output plus enough provenance to explain its use."""

    logit: float
    adjustment: int
    correction_ids: tuple[str, ...]


class OperatorCorrectionRanker:
    """Pairwise logistic ranker trained only from explicit human corrections."""

    def __init__(
        self,
        weights: dict[str, float],
        example_count: int,
        correction_ids: tuple[str, ...],
    ) -> None:
        self._weights = weights
        self.example_count = example_count
        self.correction_ids = correction_ids

    @classmethod
    def train(cls, corrections: list[dict[str, Any]]) -> OperatorCorrectionRanker:
        weights: defaultdict[str, float] = defaultdict(float)
        examples: list[tuple[tuple[str, ...], float]] = []
        used_ids: list[str] = []

        for correction in corrections:
            if correction.get("correction_type", "attribution") != "attribution":
                continue
            original = correction.get("original_json") or {}
            corrected = correction.get("corrected_json") or {}
            service_id = str(correction.get("service_id") or "")
            signature = str(correction.get("signal_signature") or "")
            original_field = _field(original)
            corrected_field = _field(corrected)
            if not service_id or not signature or not corrected_field:
                continue
            corrected_features = _features(
                service_id=service_id,
                signal_signature=signature,
                object_kind=corrected.get("object_kind") or original.get("object_kind"),
                object_name=corrected.get("object_name"),
                field=corrected_field,
            )
            examples.append((corrected_features, 1.0))

            if original_field and (
                original_field != corrected_field
                or original.get("object_name") != corrected.get("object_name")
            ):
                original_features = _features(
                    service_id=service_id,
                    signal_signature=signature,
                    object_kind=original.get("object_kind"),
                    object_name=original.get("object_name"),
                    field=original_field,
                )
                examples.append((original_features, 0.0))
            if correction.get("correction_id"):
                used_ids.append(str(correction["correction_id"]))

        if not examples:
            return cls({}, 0, ())

        learning_rate = 0.15
        regularization = 0.01
        for _ in range(120):
            for features, label in examples:
                logit = sum(weights[feature] for feature in features)
                probability = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, logit))))
                error = label - probability
                for feature in features:
                    weights[feature] += learning_rate * (error - regularization * weights[feature])

        return cls(dict(weights), len(examples), tuple(dict.fromkeys(used_ids)))

    def score(
        self,
        *,
        service_id: str,
        signal_signature: str,
        object_kind: str | None,
        object_name: str | None,
        field: str | None,
    ) -> LearningScore:
        if not self._weights or not field:
            return LearningScore(0.0, 0, ())
        features = _features(
            service_id=service_id,
            signal_signature=signal_signature,
            object_kind=object_kind,
            object_name=object_name,
            field=field,
        )
        logit = sum(self._weights.get(feature, 0.0) for feature in features)
        adjustment = max(-25, min(25, round(logit * 8)))
        return LearningScore(
            logit=round(logit, 4),
            adjustment=adjustment,
            correction_ids=self.correction_ids if adjustment else (),
        )
