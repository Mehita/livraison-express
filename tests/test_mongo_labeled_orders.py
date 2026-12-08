"""Le lecteur de l'entraînement : il contrôle les données avant de les livrer."""

from __future__ import annotations

import math
from typing import Any

import pytest

from livraison_express.domain.exceptions import OrderStoreUnavailableError
from livraison_express.domain.quality import InvalidTrainingDataError
from livraison_express.infrastructure.mongo.mongo_labeled_orders import (
    MongoLabeledOrders,
    labeled_orders_from_documents,
)


def _document(**overrides: Any) -> dict[str, Any]:
    document = {
        "_id": "CMD-000001",
        "order_date": "2025-03-01",  # champ de l'ETL que le modèle n'utilise pas
        "hour": 14,
        "day_of_week": 2,
        "weekend": 0,
        "distance_km": 3.5,
        "order_value_eur": 89.9,
        "weight_kg": 2.4,
        "stock_available": 1,
        "preparation_time_min": 18.0,
        "carrier_capacity": 0.85,
        "weather": "normal",
        "delivery_zone": "centre",
        "customer_type": "standard",
        "express_eligible": 1,
    }
    document.update(overrides)
    return document


def _documents(*extra: dict[str, Any]) -> list[dict[str, Any]]:
    """Two valid documents with both outcomes, plus the ones under test."""
    return [
        _document(_id="CMD-A", express_eligible=1),
        _document(_id="CMD-B", express_eligible=0),
        *extra,
    ]


def test_documents_become_labeled_orders() -> None:
    orders = labeled_orders_from_documents(_documents())

    assert [item.order.order_id for item in orders] == ["CMD-A", "CMD-B"]
    assert [item.express_eligible for item in orders] == [True, False]
    assert orders[0].order.distance_km == 3.5
    assert orders[0].order.weather == "normal"


def test_order_id_field_wins_over_the_mongo_id() -> None:
    documents = _documents(_document(_id="507f1f77bcf86cd799439011", order_id="CMD-777"))

    orders = labeled_orders_from_documents(documents)

    assert orders[-1].order.order_id == "CMD-777"


def test_a_blocking_violation_refuses_the_data() -> None:
    with pytest.raises(InvalidTrainingDataError) as refused:
        labeled_orders_from_documents(_documents(_document(_id="CMD-C", hour=25)))

    assert "hour_out_of_range" in str(refused.value)
    assert refused.value.report.blocking[0].first_row == 2


def test_an_empty_collection_is_refused() -> None:
    with pytest.raises(InvalidTrainingDataError):
        labeled_orders_from_documents([])


def test_duplicates_are_dropped_keeping_the_first(caplog: pytest.LogCaptureFixture) -> None:
    documents = _documents(_document(_id="CMD-A", express_eligible=0))

    with caplog.at_level("WARNING"):
        orders = labeled_orders_from_documents(documents)

    assert [item.order.order_id for item in orders] == ["CMD-A", "CMD-B"]
    assert orders[0].express_eligible is True
    assert "duplicate_order_id" in caplog.text


def test_a_missing_feature_is_kept_for_the_model_to_impute() -> None:
    orders = labeled_orders_from_documents(_documents(_document(_id="CMD-C", distance_km=None)))

    assert orders[-1].order.distance_km is None or math.isnan(orders[-1].order.distance_km)


def test_an_unreachable_server_raises_a_domain_error() -> None:
    reader = MongoLabeledOrders("mongodb://localhost:1", "test", timeout_ms=200)

    with pytest.raises(OrderStoreUnavailableError):
        reader()


def test_from_dsn_reads_the_database_and_defaults_to_orders() -> None:
    reader = MongoLabeledOrders.from_dsn("mongodb://localhost:27017/livraison_express")

    assert reader._orders.database.name == "livraison_express"
    assert reader._orders.name == "orders"


def test_from_dsn_requires_a_database_name() -> None:
    with pytest.raises(ValueError):
        MongoLabeledOrders.from_dsn("mongodb://localhost:27017")
