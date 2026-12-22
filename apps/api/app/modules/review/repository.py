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
