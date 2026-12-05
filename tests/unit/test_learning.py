from domain_core.learning import OperatorCorrectionRanker


def test_ranker_learns_reviewed_correction_from_synthetic_labeled_examples() -> None:
    corrections = [
        {
            "correction_id": f"COR-{index}",
            "service_id": "payments-api",
            "signal_signature": "UO:payments-api",
            "original_json": {
                "object_kind": "DestinationRule",
                "object_name": "ledger-service",
                "field_path": "connectionPool.maxConnections",
            },
            "corrected_json": {
                "object_kind": "DestinationRule",
                "object_name": "ledger-service",
                "field": "connectionPool.http1MaxPendingRequests",
            },
        }
        for index in range(3)
    ]

    ranker = OperatorCorrectionRanker.train(corrections)
    corrected = ranker.score(
        service_id="payments-api",
        signal_signature="UO:payments-api",
        object_kind="DestinationRule",
        object_name="ledger-service",
        field="connectionPool.http1MaxPendingRequests",
    )
    previous_prediction = ranker.score(
        service_id="payments-api",
        signal_signature="UO:payments-api",
        object_kind="DestinationRule",
        object_name="ledger-service",
        field="connectionPool.maxConnections",
    )

    assert ranker.example_count == 6
    assert corrected.adjustment > previous_prediction.adjustment
    assert corrected.correction_ids == ("COR-0", "COR-1", "COR-2")


def test_ranker_does_not_adjust_candidates_without_reviewed_corrections() -> None:
    ranker = OperatorCorrectionRanker.train([])

    score = ranker.score(
        service_id="payments-api",
        signal_signature="UO:payments-api",
        object_kind="DestinationRule",
        object_name="ledger-service",
        field="connectionPool.maxConnections",
    )

    assert score.adjustment == 0
    assert score.correction_ids == ()
