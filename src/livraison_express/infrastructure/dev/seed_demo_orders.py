"""Remplit la collection `orders` avec des commandes de DÉMONSTRATION (outil de développement).

La vraie base du cours (alimentée par l'ETL) n'est pas toujours disponible. Cet outil
fabrique des documents du même format à partir du générateur du notebook, pour vérifier
de bout en bout l'entraînement, l'API et les contrôles qualité.

Ce ne sont PAS de vraies données, et l'outil le garantit :

- chaque document porte `"source": "demo"` ;
- l'outil ne supprime que les documents `"source": "demo"` et refuse d'écrire dans une
  collection qui contient autre chose (on n'abîme jamais de vraies données).

Usage (la base est lue dans le DSN, par défaut celui de ORDER_STORE_DSN) :

    python -m livraison_express.infrastructure.dev.seed_demo_orders \\
        --dsn mongodb://localhost:27017/livraison_express --problems warnings

`--problems` choisit ce que les données contiennent, pour voir le contrôle qualité réagir :
`none` (propres), `warnings` (une valeur manquante, un doublon : l'entraînement continue),
`blocking` (une heure de 25 h, une zone inconnue : l'entraînement doit refuser).
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

from pymongo import MongoClient

from ...domain.entities import FEATURE_COLUMNS, TARGET_COLUMN
from ...domain.exceptions import OrderStoreUnavailableError
from ..mongo.connection import database_name, unavailable_as_domain_error
from .synthetic_orders import generate_labeled_orders

DEMO_SOURCE = "demo"
MIN_ROWS = 10


def _native(value: Any) -> Any:
    """MongoDB cannot store numpy numbers: convert them to plain Python values."""
    return value.item() if hasattr(value, "item") else value


def _warning_rows(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    first, second = documents[0], documents[1]
    return [
        {**second, "_id": "DEMO-MISSING", "distance_km": None},
        {**first, "_id": "DEMO-DUPLICATE", "order_id": first["_id"]},
    ]


def _blocking_rows(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {**documents[2], "_id": "DEMO-BAD-HOUR", "hour": 25},
        {**documents[3], "_id": "DEMO-BAD-ZONE", "delivery_zone": "mars"},
    ]


def build_demo_documents(
    n_rows: int = 6000, random_state: int = 42, problems: str = "none"
) -> list[dict[str, Any]]:
    """Build demo documents shaped like the ETL's, optionally with data problems."""
    if n_rows < MIN_ROWS:
        raise ValueError(f"Il faut au moins {MIN_ROWS} commandes de démonstration")
    documents = []
    for item in generate_labeled_orders(n_rows, random_state):
        document: dict[str, Any] = {"_id": item.order.order_id}
        document.update({name: _native(getattr(item.order, name)) for name in FEATURE_COLUMNS})
        document[TARGET_COLUMN] = int(item.express_eligible)
        document["source"] = DEMO_SOURCE
        documents.append(document)
    if problems in ("warnings", "blocking"):
        documents += _warning_rows(documents)
    if problems == "blocking":
        documents += _blocking_rows(documents)
    return documents


def seed_collection(collection: Any, documents: list[dict[str, Any]]) -> int:
    """Replace the previous demo documents; refuse a collection holding anything else."""
    foreign = collection.count_documents({"source": {"$ne": DEMO_SOURCE}})
    if foreign:
        raise ValueError(
            f"La collection contient {foreign} document(s) qui ne sont pas de démonstration : "
            "on n'y écrit pas"
        )
    collection.delete_many({"source": DEMO_SOURCE})
    collection.insert_many(documents)
    return len(documents)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Écrit des commandes de DÉMONSTRATION dans MongoDB."
    )
    parser.add_argument("--dsn", default=os.environ.get("ORDER_STORE_DSN"))
    parser.add_argument("--collection", default="orders")
    parser.add_argument("--rows", type=int, default=6000)
    parser.add_argument("--problems", choices=("none", "warnings", "blocking"), default="none")
    parser.add_argument("--timeout-ms", type=int, default=3000)
    args = parser.parse_args(argv)
    if not args.dsn:
        parser.error("indique --dsn ou la variable ORDER_STORE_DSN")

    try:
        documents = build_demo_documents(args.rows, problems=args.problems)
        database = database_name(args.dsn)
        client = MongoClient(args.dsn, serverSelectionTimeoutMS=args.timeout_ms)
        with unavailable_as_domain_error():
            count = seed_collection(client[database][args.collection], documents)
    except (ValueError, OrderStoreUnavailableError) as error:
        print(f"Échec : {error}", file=sys.stderr)
        return 1
    print(f"{count} commandes de DÉMONSTRATION écrites dans {database}.{args.collection}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
