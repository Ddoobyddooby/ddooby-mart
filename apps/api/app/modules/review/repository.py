"""검수 SQL (T16). 버전·처리 시각·품목 이력은 DB 트리거가 쓴다(schema.md 5.7절)."""

import uuid

from psycopg import sql

from app.db.connection import Conn


def update_items(
    conn: Conn, item_ids: list[uuid.UUID], admin: uuid.UUID, changes: dict[str, object]
) -> None:
    values = {**changes, "reviewed_by": admin}
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in values
    )
    conn.execute(
        sql.SQL("update app.collection_items set {} where id = any(%(ids)s)").format(assignments),
        {**values, "ids": item_ids},
    )


def select_products(
    conn: Conn, admin: uuid.UUID, choices: list[tuple[uuid.UUID, uuid.UUID]]
) -> None:
    """(품목, 상품) 확정. 상태 변경과는 다른 UPDATE여야 한다(DB 규칙·이력이 둘을 나눈다)."""
    conn.execute(
        "update app.collection_items i set matched_product_id = t.product_id, reviewed_by = %s"
        " from unnest(%s::uuid[], %s::uuid[]) as t(item_id, product_id) where i.id = t.item_id",
        (admin, [item for item, _ in choices], [product for _, product in choices]),
    )


def reject_collection(conn: Conn, collection_id: uuid.UUID, admin: uuid.UUID) -> None:
    conn.execute(
        "update app.collections set status = 'REJECTED'"
        " where id = %s and status = 'PENDING_REVIEW'",
        (collection_id,),
    )
    conn.execute(
        "insert into app.review_logs (collection_id, admin_id, action, before_values, after_values)"
        " values (%s, %s, 'COLLECTION_REJECT', '{\"status\": \"PENDING_REVIEW\"}',"
        ' \'{"status": "REJECTED"}\')',
        (collection_id, admin),
    )
