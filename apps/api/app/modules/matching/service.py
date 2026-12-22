"""매칭 추천 조회 (T15, docs/api/contract.md 5.10절). 한 스냅샷(REPEATABLE READ, 읽기 전용)."""

import uuid
from collections import defaultdict
from typing import cast

from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.db.connection import Conn, Row
from app.db.integrity import transient_errors
from app.modules.matching import repository
from app.modules.matching.rules import Product, Signal, Spec, barcode_gtin, decide


def _product(row: Row) -> Product:
    spec = Spec(row["quantity"], row["quantity_unit"], row["pack_count"])
    return Product(row["id"], spec, row["active"] is True, row["store_product_active"])


def _candidate(row: Row, signals: tuple[Signal, ...], spec: str) -> dict[str, object]:
    store_product = (
        None
        if row["store_product_id"] is None
        else {"id": row["store_product_id"], "active": row["store_product_active"] is True}
    )
    return {
        "product_id": row["id"],
        "name": row["name"],
        "brand": row["brand"],
        "quantity": row["quantity"],
        "quantity_unit": row["quantity_unit"],
        "pack_count": row["pack_count"],
        "active": row["active"] is True,
        "store_product": store_product,
        "signals": list(signals),
        "spec": spec,
    }


def matches(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    with transient_errors(), conn.transaction():
        conn.execute("set transaction isolation level repeatable read, read only")
        collection = repository.get_collection(conn, collection_id)
        if collection is None:
            raise AppError(404, "NOT_FOUND", DEFAULT_MESSAGES[404])
        if collection["status"] != "PENDING_REVIEW":
            detail = ErrorDetail(
                loc=["path", "id"],
                message="검수 대기(PENDING_REVIEW) 수집만 매칭 추천을 볼 수 있습니다.",
                type="not_reviewable",
            )
            raise AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], [detail])
        store_id = cast(uuid.UUID, collection["store_id"])
        rows = repository.items(conn, collection_id)
        barcodes = [barcode_gtin(r["barcode"]) for r in rows]
        found: dict[uuid.UUID, dict[uuid.UUID, set[Signal]]] = defaultdict(dict)
        for s in repository.signals(
            conn,
            store_id,
            [r["id"] for r in rows],
            [r["product_name"] for r in rows],
            [gtin for gtin, _ in barcodes],
        ):
            found[s["item_id"]].setdefault(s["product_id"], set()).add(s["signal"])
        ids = sorted({p for per_item in found.values() for p in per_item})
        details = {r["id"]: r for r in repository.products(conn, store_id, ids)}

    products = {pid: _product(row) for pid, row in details.items()}
    results: list[dict[str, object]] = []
    for row, (_, excluded) in zip(rows, barcodes, strict=True):
        spec = Spec(row["quantity"], row["quantity_unit"], row["pack_count"])
        per_item = found.get(row["id"], {})
        result = decide(
            spec,
            bool(row["product_name"] and str(row["product_name"]).strip()),
            ((products[pid], signals) for pid, signals in per_item.items()),
            frozenset(row["uncertain_fields"]),
        )
        results.append(
            {
                "item_id": row["id"],
                "item_no": row["item_no"],
                "item_version": row["version"],
                "decision": result.decision,
                "preselected_product_id": result.preselected,
                "hold_reasons": list(result.hold_reasons),
                "barcode_excluded": excluded,
                "candidates": [
                    _candidate(details[c.product.id], c.signals, c.spec) for c in result.candidates
                ],
            }
        )
    return {"collection_id": collection_id, "items": results}
