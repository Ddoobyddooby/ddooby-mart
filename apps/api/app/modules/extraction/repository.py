"""AI 추출 SQL (T13). 트랜잭션은 서비스가 연다(autocommit 연결)."""

import uuid
from decimal import Decimal

from app.db.connection import Conn, Row
from app.modules.extraction.output import ExtractionOutput

EXTRACTION_SELECT = (
    "select c.id as collection_id, c.status, c.failure_reason, c.extraction_model,"
    " c.processing_started_at, c.processed_at, c.extracted_store_name, c.extracted_observed_at,"
    " c.extracted_promotion_start, c.extracted_promotion_end from app.collections c"
)
# 금액은 numeric으로 읽는다(API Won은 Decimal을 받는다)
ITEM_SELECT = (
    "select id, item_no, status, product_name, brand, quantity, quantity_unit, pack_count, barcode,"
    " price_type, sale_price::numeric as sale_price, regular_price::numeric as regular_price,"
    " buy_count, free_count, bundle_quantity, condition_description, evidence_images,"
    " uncertain_fields from app.collection_items"
)


def get_extraction(conn: Conn, collection_id: uuid.UUID) -> Row | None:
    return conn.execute(f"{EXTRACTION_SELECT} where c.id = %s", (collection_id,)).fetchone()


def items(conn: Conn, collection_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        f"{ITEM_SELECT} where collection_id = %s order by item_no", (collection_id,)
    ).fetchall()


def begin_processing(conn: Conn, collection_id: uuid.UUID) -> bool:
    """UPLOADED → PROCESSING 조건부 전이. 이미 다른 요청이 바꿨으면 False(행 잠금 뒤 재판정)."""
    cur = conn.execute(
        "update app.collections set status = 'PROCESSING', processing_started_at = now()"
        " where id = %s and status = 'UPLOADED'",
        (collection_id,),
    )
    return cur.rowcount == 1


def lock_processing(conn: Conn, collection_id: uuid.UUID) -> bool:
    row = conn.execute(
        "select 1 from app.collections where id = %s and status = 'PROCESSING' for update",
        (collection_id,),
    ).fetchone()
    return row is not None


def insert_items(conn: Conn, collection_id: uuid.UUID, output: ExtractionOutput) -> None:
    rows = [
        (
            collection_id,
            item_no,
            item.product_name,
            item.brand,
            None if item.quantity is None else Decimal(repr(item.quantity)),
            item.quantity_unit,
            item.pack_count,
            item.barcode,
            item.price_type,
            item.sale_price,
            item.regular_price,
            item.buy_count,
            item.free_count,
            item.bundle_quantity,
            item.condition_description,
            list(item.evidence_images),
            list(item.uncertain_fields),
        )
        for item_no, item in enumerate(output.items, start=1)
    ]
    with conn.cursor() as cur:
        cur.executemany(
            "insert into app.collection_items (collection_id, item_no, product_name, brand,"
            " quantity, quantity_unit, pack_count, barcode, price_type, sale_price, regular_price,"
            " buy_count, free_count, bundle_quantity, condition_description, evidence_images,"
            " uncertain_fields) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " %s, %s::smallint[], %s::text[])",
            rows,
        )


def mark_pending_review(
    conn: Conn, collection_id: uuid.UUID, output: ExtractionOutput, model: str
) -> None:
    doc = output.document
    conn.execute(
        "update app.collections set status = 'PENDING_REVIEW', processed_at = now(),"
        " extraction_model = %s, extracted_store_name = %s, extracted_observed_at = %s,"
        " extracted_promotion_start = %s, extracted_promotion_end = %s"
        " where id = %s and status = 'PROCESSING'",
        (
            model,
            doc.store_name,
            doc.observed_at,
            doc.promotion_start,
            doc.promotion_end,
            collection_id,
        ),
    )


def mark_failed(conn: Conn, collection_id: uuid.UUID, reason: str, model: str | None) -> bool:
    """PROCESSING → FAILED. 처리 중이 아니면(다른 요청·만료가 이미 바꿈) 덮어쓰지 않고 False."""
    cur = conn.execute(
        "update app.collections set status = 'FAILED', processed_at = now(), failure_reason = %s,"
        " extraction_model = %s where id = %s and status = 'PROCESSING'",
        (reason, model, collection_id),
    )
    return cur.rowcount == 1
