"""Lecteur des commandes passées, pour l'entraînement (collection alimentée par l'ETL).

C'est le `load_orders` que reçoit `TrainEligibilityModel`. Il est distinct de
`MongoOrderStore` : l'un *écrit* les commandes reçues par l'API (sans leur résultat),
l'autre *lit* l'historique avec son résultat réel, sans jamais écrire dedans (la base
analytique est en lecture seule pour nous, voir l'ADR-0004).

Il ne livre jamais de données à l'entraînement sans les avoir contrôlées : une violation
bloquante (voir `domain/quality.py`) lève `InvalidTrainingDataError` avant tout calcul.
Un document sans champ `order_id` est identifié par son `_id`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from pymongo import MongoClient

from ...domain.entities import FEATURE_COLUMNS, TARGET_COLUMN, LabeledOrder, OrderFeatures
from ...domain.quality import InvalidTrainingDataError, validate
from .connection import database_name, unavailable_as_domain_error

logger = logging.getLogger(__name__)


def _to_record(document: Mapping[str, Any]) -> dict[str, Any]:
    """Keep what the model needs; extra fields of the ETL (dates, ...) are ignored."""
    record = {name: document.get(name) for name in (*FEATURE_COLUMNS, TARGET_COLUMN)}
    order_id = document.get("order_id", document.get("_id"))
    record["order_id"] = None if order_id is None else str(order_id)
    return record


def _drop_duplicates(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the first row of each order_id (rows without an id are all kept)."""
    seen: set[str] = set()
    kept = []
    for record in records:
        order_id = record["order_id"]
        if order_id is not None:
            if order_id in seen:
                continue
            seen.add(order_id)
        kept.append(record)
    return kept


def _to_labeled_order(record: Mapping[str, Any]) -> LabeledOrder:
    features = {name: record[name] for name in FEATURE_COLUMNS}
    return LabeledOrder(
        order=OrderFeatures(order_id=record["order_id"], **features),
        express_eligible=bool(record[TARGET_COLUMN]),
    )


def labeled_orders_from_documents(documents: Iterable[Mapping[str, Any]]) -> list[LabeledOrder]:
    """Check the documents, then turn them into training examples.

    Raises InvalidTrainingDataError on a blocking violation. Warnings are logged:
    missing features stay missing (the model imputes them), duplicates are dropped.
    """
    records = [_to_record(document) for document in documents]
    report = validate(records)
    if report.violations:
        logger.warning("Contrôle qualité des données d'entraînement :\n%s", report.summary())
    if not report.valid:
        raise InvalidTrainingDataError(report)
    return [_to_labeled_order(record) for record in _drop_duplicates(records)]


class MongoLabeledOrders:
    """Callable that reads every past order with its outcome (the `load_orders` of training)."""

    def __init__(
        self, uri: str, database: str, collection: str = "orders", timeout_ms: int = 3000
    ) -> None:
        self._client = MongoClient(uri, serverSelectionTimeoutMS=timeout_ms)
        self._orders = self._client[database][collection]

    @classmethod
    def from_dsn(
        cls, dsn: str, collection: str = "orders", timeout_ms: int = 3000
    ) -> MongoLabeledOrders:
        """Build the reader from `mongodb://host:port/database` (the database is required)."""
        return cls(dsn, database_name(dsn), collection, timeout_ms)

    def __call__(self) -> list[LabeledOrder]:
        with unavailable_as_domain_error():
            documents = list(self._orders.find())
        return labeled_orders_from_documents(documents)
