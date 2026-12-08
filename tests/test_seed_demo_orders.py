"""L'outil de démonstration : des données plausibles, étiquetées, et jamais dangereuses."""

from __future__ import annotations

from typing import Any

import pytest

from livraison_express.domain.quality import InvalidTrainingDataError
from livraison_express.infrastructure.dev.seed_demo_orders import (
    DEMO_SOURCE,
    build_demo_documents,
    main,
    seed_collection,
)
from livraison_express.infrastructure.mongo.mongo_labeled_orders import (
    labeled_orders_from_documents,
)


class FakeCollection:
    """Just enough of a MongoDB collection for the two filters the tool uses."""

    def __init__(self, documents: list[dict[str, Any]] | None = None) -> None:
        self.documents = list(documents or [])

    def count_documents(self, query: dict[str, Any]) -> int:
        assert query == {"source": {"$ne": DEMO_SOURCE}}
        return sum(1 for d in self.documents if d.get("source") != DEMO_SOURCE)

    def delete_many(self, query: dict[str, Any]) -> None:
        assert query == {"source": DEMO_SOURCE}
        self.documents = [d for d in self.documents if d.get("source") != DEMO_SOURCE]

    def insert_many(self, documents: list[dict[str, Any]]) -> None:
        self.documents.extend(documents)


def test_every_demo_document_says_it_is_a_demo() -> None:
    documents = build_demo_documents(50)

    assert len(documents) == 50
    assert {document["source"] for document in documents} == {DEMO_SOURCE}


def test_clean_demo_data_passes_the_quality_check() -> None:
    orders = labeled_orders_from_documents(build_demo_documents(300))

    assert len(orders) == 300


def test_warning_problems_are_reported_but_do_not_stop_training(
    caplog: pytest.LogCaptureFixture,
) -> None:
    documents = build_demo_documents(300, problems="warnings")

    with caplog.at_level("WARNING"):
        orders = labeled_orders_from_documents(documents)

    assert len(orders) == 301  # 300 + the row with a missing value; the duplicate is dropped
    assert "missing_feature_value" in caplog.text
    assert "duplicate_order_id" in caplog.text


def test_blocking_problems_make_training_refuse_the_data() -> None:
    documents = build_demo_documents(300, problems="blocking")

    with pytest.raises(InvalidTrainingDataError) as refused:
        labeled_orders_from_documents(documents)

    assert "hour_out_of_range" in str(refused.value)
    assert "delivery_zone_not_allowed" in str(refused.value)


def test_too_few_rows_are_refused() -> None:
    with pytest.raises(ValueError):
        build_demo_documents(3)


def test_seeding_replaces_the_previous_demo_documents() -> None:
    collection = FakeCollection(build_demo_documents(20))

    written = seed_collection(collection, build_demo_documents(30))

    assert written == 30
    assert len(collection.documents) == 30


def test_seeding_refuses_a_collection_holding_real_documents() -> None:
    real = {"_id": "CMD-REAL", "hour": 10}
    collection = FakeCollection([real])

    with pytest.raises(ValueError, match="pas de démonstration"):
        seed_collection(collection, build_demo_documents(20))

    assert collection.documents == [real]  # untouched


def test_the_command_reports_an_unreachable_server(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--dsn", "mongodb://localhost:1/livraison_express", "--timeout-ms", "200"])

    assert code == 1
    assert "Échec" in capsys.readouterr().err


def test_the_command_needs_a_database_name(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--dsn", "mongodb://localhost:27017"])

    assert code == 1
    assert "nommer la base" in capsys.readouterr().err
