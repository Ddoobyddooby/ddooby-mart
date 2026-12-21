"""수집 SQL (T11·T12). 트랜잭션은 서비스가 연다(app/db/connection.py `get_db_autocommit`)."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from psycopg import sql
from psycopg.types.json import Jsonb

from app.db.connection import Conn, Row

SUMMARY_SELECT = sql.SQL(
    "select c.id, c.collection_type, c.store_id, s.name as store_name, c.status, c.image_count,"
    " (select count(*) from app.collection_images ci"
    "   where ci.collection_id = c.id and ci.status = 'VERIFIED')::int as verified_count,"
    " a.display_name as created_by_name, c.created_at, c.updated_at, c.uploaded_at,"
    " c.cancelled_at, c.review_completed_at, c.originals_delete_after,"
    " c.idempotency_key,"
    # 표시용(contract 5.6.3). 외부 전송 허용 판정은 ai_input.load_ai_inputs가 매번 다시 한다
    " c.collection_type = 'RECEIPT' as redaction_required,"
    " (c.status = 'UPLOADED' and not exists (select 1 from app.collection_images ci"
    "   where ci.collection_id = c.id and not (ci.status = 'VERIFIED' and ci.released_at is null"
    "   and (c.collection_type <> 'RECEIPT' or ci.redaction_id is not null)))) as ai_ready"
    " from app.collections c"
    " join app.stores s on s.id = c.store_id"
    " join app.admin_users a on a.id = c.created_by"
)

IMAGE_COLUMNS = (
    "id, collection_id, position, status, upload_id, original_path, display_path, format,"
    " byte_size, sha256, width, height, verified_at, last_rejection, released_at,"
    " redaction_id, redaction_path, redaction_boxes, redaction_no_pii, redaction_sha256,"
    " redacted_at, redacted_by"
)
# API 응답용: 이미지 열 + 수집 유형·가린 본 작성자 이름·ai_ready(contract 5.6.3)
IMAGE_SELECT = (
    "select ci.id, ci.collection_id, ci.position, ci.status, ci.upload_id, ci.original_path,"
    " ci.display_path, ci.format, ci.byte_size, ci.sha256, ci.width, ci.height, ci.verified_at,"
    " ci.last_rejection, ci.released_at, ci.redaction_id, ci.redaction_path, ci.redaction_boxes,"
    " ci.redaction_no_pii, ci.redaction_sha256, ci.redacted_at, ci.redacted_by,"
    " ci.original_deleted_at, ci.display_deleted_at, ci.redaction_deleted_at,"
    " c.collection_type, ra.display_name as redacted_by_name,"
    " (ci.status = 'VERIFIED' and ci.released_at is null"
    "  and (c.collection_type <> 'RECEIPT' or ci.redaction_id is not null)) as ai_ready"
    " from app.collection_images ci"
    " join app.collections c on c.id = ci.collection_id"
    " left join app.admin_users ra on ra.id = ci.redacted_by"
)


def original_path(collection_id: uuid.UUID, image_id: uuid.UUID, upload_id: uuid.UUID) -> str:
    return f"originals/{collection_id}/{image_id}/{upload_id}"


def display_path(collection_id: uuid.UUID, image_id: uuid.UUID, upload_id: uuid.UUID) -> str:
    return f"display/{collection_id}/{image_id}/{upload_id}.jpg"


def list_admin(
    conn: Conn,
    collection_type: str | None,
    store_id: uuid.UUID | None,
    status: str | None,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "{select} where (%(type)s::text is null or c.collection_type = %(type)s)"
        " and (%(store_id)s::uuid is null or c.store_id = %(store_id)s)"
        " and (%(status)s::text is null or c.status = %(status)s)"
        " and (%(after_at)s::timestamptz is null"
        "      or (c.created_at, c.id) < (%(after_at)s, %(after_id)s))"
        " order by c.created_at desc, c.id desc limit %(limit)s"
    ).format(select=SUMMARY_SELECT)
    return conn.execute(
        query,
        {
            "type": collection_type,
            "store_id": store_id,
            "status": status,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_summary(conn: Conn, collection_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where c.id = %s").format(select=SUMMARY_SELECT), (collection_id,)
    ).fetchone()


def get_by_key(conn: Conn, key: str) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where c.idempotency_key = %s").format(select=SUMMARY_SELECT), (key,)
    ).fetchone()


def lock_collection(conn: Conn, collection_id: uuid.UUID, mode: str) -> Row | None:
    """수집 행을 잠그고 상태를 읽는다. mode: 'update'(확정·취소) · 'share'(검증 반영)."""
    lock = sql.SQL("for update") if mode == "update" else sql.SQL("for share")
    return conn.execute(
        sql.SQL("select id, status, image_count from app.collections where id = %s {}").format(
            lock
        ),
        (collection_id,),
    ).fetchone()


def lock_image(conn: Conn, collection_id: uuid.UUID, image_id: uuid.UUID) -> Row | None:
    """같은 슬롯의 검증·거부·다시 올리기끼리 순서를 맞춘다."""
    return conn.execute(
        f"{IMAGE_SELECT} where ci.id = %s and ci.collection_id = %s for update of ci",
        (image_id, collection_id),
    ).fetchone()


def images(conn: Conn, collection_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        f"{IMAGE_SELECT} where ci.collection_id = %s order by ci.position", (collection_id,)
    ).fetchall()


def image(conn: Conn, collection_id: uuid.UUID, image_id: uuid.UUID) -> Row | None:
    return conn.execute(
        f"{IMAGE_SELECT} where ci.id = %s and ci.collection_id = %s", (image_id, collection_id)
    ).fetchone()


def insert_collection(
    conn: Conn,
    collection_id: uuid.UUID,
    collection_type: str,
    store_id: uuid.UUID,
    image_count: int,
    key: str,
    created_by: uuid.UUID,
) -> None:
    conn.execute(
        "insert into app.collections"
        " (id, collection_type, store_id, image_count, idempotency_key, created_by)"
        " values (%s, %s, %s, %s, %s, %s)",
        (collection_id, collection_type, store_id, image_count, key, created_by),
    )


def insert_images(conn: Conn, collection_id: uuid.UUID, count: int) -> None:
    rows: list[tuple[uuid.UUID, uuid.UUID, int, uuid.UUID, str]] = []
    for position in range(1, count + 1):
        image_id, upload_id = uuid.uuid4(), uuid.uuid4()
        rows.append(
            (
                image_id,
                collection_id,
                position,
                upload_id,
                original_path(collection_id, image_id, upload_id),
            )
        )
    with conn.cursor() as cur:
        cur.executemany(
            "insert into app.collection_images"
            " (id, collection_id, position, upload_id, original_path)"
            " values (%s, %s, %s, %s, %s)",
            rows,
        )


def rotate_upload(
    conn: Conn,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    old_upload_id: uuid.UUID,
    rejection: str | None,
) -> bool:
    """시도의 경로를 버리고 새 업로드 시도로 바꾼다(거부면 `rejection`, 다시 올리기면 None).
    이미 바뀌었거나 VERIFIED면 False."""
    new_upload_id = uuid.uuid4()
    cur = conn.execute(
        "update app.collection_images set upload_id = %s, original_path = %s,"
        " last_rejection = %s"
        " where id = %s and upload_id = %s and status = 'PENDING'",
        (
            new_upload_id,
            original_path(collection_id, image_id, new_upload_id),
            rejection,
            image_id,
            old_upload_id,
        ),
    )
    return cur.rowcount == 1


def mark_verified(
    conn: Conn,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    upload_id: uuid.UUID,
    values: dict[str, object],
) -> bool:
    cur = conn.execute(
        "update app.collection_images set status = 'VERIFIED', display_path = %(display_path)s,"
        " format = %(format)s, byte_size = %(byte_size)s, sha256 = %(sha256)s,"
        " width = %(width)s, height = %(height)s, verified_at = now(), last_rejection = null"
        " where id = %(id)s and upload_id = %(upload_id)s and status = 'PENDING'",
        {
            **values,
            "display_path": display_path(collection_id, image_id, upload_id),
            "id": image_id,
            "upload_id": upload_id,
        },
    )
    return cur.rowcount == 1


def holder_of(conn: Conn, sha256: str, except_image: uuid.UUID) -> Row | None:
    """같은 바이트를 가진, 취소되지 않은 다른 이미지."""
    return conn.execute(
        "select id, collection_id from app.collection_images"
        " where sha256 = %s and released_at is null and id <> %s",
        (sha256, except_image),
    ).fetchone()


def finalize(conn: Conn, collection_id: uuid.UUID) -> None:
    conn.execute(
        "update app.collections set status = 'UPLOADED', uploaded_at = now() where id = %s",
        (collection_id,),
    )


def cancel(conn: Conn, collection_id: uuid.UUID, admin_id: uuid.UUID) -> None:
    conn.execute(
        "update app.collections set status = 'CANCELLED', cancelled_at = now(), cancelled_by = %s"
        " where id = %s",
        (admin_id, collection_id),
    )
    # 이미지의 released_at(중복 판정 해제)은 DB 트리거 collections_release_images가 같은
    # 트랜잭션에서 채운다(취소 전이와 같은 규칙, T11 리뷰 S2-3)


def redaction_path(collection_id: uuid.UUID, image_id: uuid.UUID, redaction_id: uuid.UUID) -> str:
    return f"redacted/{collection_id}/{image_id}/{redaction_id}.jpg"


def set_redaction(
    conn: Conn,
    collection_id: uuid.UUID,
    image_id: uuid.UUID,
    redaction_id: uuid.UUID,
    boxes: list[dict[str, float]],
    sha256: str,
    admin_id: uuid.UUID,
) -> None:
    conn.execute(
        "update app.collection_images set redaction_id = %s, redaction_path = %s,"
        " redaction_boxes = %s, redaction_no_pii = %s, redaction_sha256 = %s,"
        " redacted_at = now(), redacted_by = %s where id = %s",
        (
            redaction_id,
            redaction_path(collection_id, image_id, redaction_id),
            Jsonb(boxes),
            not boxes,
            sha256,
            admin_id,
            image_id,
        ),
    )


def clear_redaction(conn: Conn, image_id: uuid.UUID) -> None:
    conn.execute(
        "update app.collection_images set redaction_id = null, redaction_path = null,"
        " redaction_boxes = null, redaction_no_pii = null, redaction_sha256 = null,"
        " redacted_at = null, redacted_by = null where id = %s",
        (image_id,),
    )


def object_paths(rows: Sequence[Row]) -> list[str]:
    paths: list[str] = []
    for row in rows:
        for key in ("original_path", "display_path", "redaction_path"):
            value = row[key]
            if isinstance(value, str):
                paths.append(value)
    return paths
