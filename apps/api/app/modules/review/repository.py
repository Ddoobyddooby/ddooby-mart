"""검수·공개 SQL (T16·T17). 버전·처리 시각·품목 이력은 DB 트리거가 쓴다(schema.md 5.7절)."""

import uuid
from datetime import datetime

from psycopg import sql
from psycopg.types.json import Jsonb

from app.db.connection import Conn, Row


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


def finish_collection(
    conn: Conn, collection_id: uuid.UUID, admin: uuid.UUID, status: str, action: str
) -> None:
    """PENDING_REVIEW → REJECTED·COMPLETED. 검수 완료 시각·보관 기한은 전이 트리거가 쓴다."""
    conn.execute(
        "update app.collections set status = %s where id = %s and status = 'PENDING_REVIEW'",
        (status, collection_id),
    )
    conn.execute(
        "insert into app.review_logs (collection_id, admin_id, action, before_values, after_values)"
        " values (%s, %s, %s, %s, %s)",
        (
            collection_id,
            admin,
            action,
            Jsonb({"status": "PENDING_REVIEW"}),
            Jsonb({"status": status}),
        ),
    )


# ───────────────────────────── 검수 이력 조회 (T19, 5.15) ─────────────────────────────


def collection_exists(conn: Conn, collection_id: uuid.UUID) -> bool:
    row = conn.execute("select 1 from app.collections where id = %s", (collection_id,)).fetchone()
    return row is not None


def list_logs(conn: Conn, collection_id: uuid.UUID, after_seq: int | None, limit: int) -> list[Row]:
    """`seq` 최신순(같은 시각의 이력도 일어난 순서대로). 품목·관리자 이름은 같은 쿼리로 붙인다."""
    return conn.execute(
        "select r.id, r.seq, r.item_id, i.item_no, i.product_name as item_name,"
        " a.display_name as admin_name, r.action, r.before_values, r.after_values, r.created_at"
        " from app.review_logs r"
        " join app.admin_users a on a.id = r.admin_id"
        " left join app.collection_items i on i.id = r.item_id"
        " where r.collection_id = %(cid)s"
        " and (%(after)s::bigint is null or r.seq < %(after)s)"
        " order by r.seq desc limit %(limit)s",
        {"cid": collection_id, "after": after_seq, "limit": limit},
    ).fetchall()


def product_names(conn: Conn, product_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    rows = conn.execute(
        "select id, name from app.products where id = any(%s)", (product_ids,)
    ).fetchall()
    return {row["id"]: row["name"] for row in rows}


# ───────────────────────────── 공개 (T17) ─────────────────────────────


def publication(conn: Conn, idempotency_key: str) -> Row | None:
    return conn.execute(
        "select collection_id, request from app.collection_publications where idempotency_key = %s",
        (idempotency_key,),
    ).fetchone()


def insert_publication(
    conn: Conn,
    collection_id: uuid.UUID,
    idempotency_key: str,
    request: dict[str, object],
    admin: uuid.UUID,
) -> None:
    conn.execute(
        "insert into app.collection_publications"
        " (collection_id, idempotency_key, request, created_by) values (%s, %s, %s, %s)",
        (collection_id, idempotency_key, Jsonb(request), admin),
    )


def collection_source(conn: Conn, collection_id: uuid.UUID, admin: uuid.UUID) -> Row:
    """수집의 가격 출처(BR-013, 수집마다 1개)와 마트. 없으면 만든다. 수집 행을 잠근 뒤 부른다."""
    conn.execute(
        "insert into app.price_sources (source_type, label, store_id, created_by, collection_id)"
        " select c.collection_type, case c.collection_type when 'FLYER' then '전단지'"
        "   when 'RECEIPT' then '영수증' else '가격표' end"
        "   || to_char(c.created_at at time zone 'Asia/Seoul', ' YYYY-MM-DD') || ' 수집',"
        "  c.store_id, %s, c.id from app.collections c where c.id = %s"
        " on conflict (collection_id) do nothing",
        (admin, collection_id),
    )
    row = conn.execute(
        "select id, store_id from app.price_sources where collection_id = %s", (collection_id,)
    ).fetchone()
    assert row is not None
    return row


def lock_store_products(
    conn: Conn, store_id: uuid.UUID, product_ids: list[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """상품 → 마트별 상품 id. 없는 연결은 만들고, 상품 id 순으로 잠근다(라벨 학습이 고친다)."""
    ids = sorted(product_ids)
    conn.execute(
        "insert into app.store_products (store_id, product_id)"
        " select %s, t.id from unnest(%s::uuid[]) with ordinality as t(id, n) order by t.n"
        " on conflict (store_id, product_id) do nothing",
        (store_id, ids),
    )
    rows = conn.execute(
        "select id, product_id from app.store_products"
        " where store_id = %s and product_id = any(%s) order by product_id for update",
        (store_id, ids),
    ).fetchall()
    return {row["product_id"]: row["id"] for row in rows}


def collection_promotion(
    conn: Conn, source: Row, title: str, valid_from: datetime, valid_until: datetime
) -> uuid.UUID | None:
    """이 수집의 같은 제목·기간 행사를 다시 쓴다(나눠 공개해도 행사가 늘지 않게). 없으면 만든다.

    꺼 둔 행사만 있으면 None(관리자가 숨긴 행사를 새 행사로 되살리지 않는다). 비활성화·이름 변경과
    겹치면 그 커밋을 기다린 뒤 바뀐 값으로 판정하고, 공개가 끝날 때까지 바뀌지 않게 잠근다.
    """
    values = (source["id"], title, valid_from, valid_until)
    found = conn.execute(
        "select id, active, created_at from app.promotions where source_id = %s and title = %s"
        " and valid_from = %s and valid_until = %s order by id for share",
        values,
    ).fetchall()
    active = [row for row in found if row["active"]]
    if active:
        new_id = min(active, key=lambda row: (row["created_at"], row["id"]))["id"]
    elif found:
        return None
    else:
        row = conn.execute(
            "insert into app.promotions (source_id, title, valid_from, valid_until, store_id)"
            " values (%s, %s, %s, %s, %s) returning id",
            (*values, source["store_id"]),
        ).fetchone()
        assert row is not None
        new_id = row["id"]
    assert isinstance(new_id, uuid.UUID)
    return new_id


def learn_label(conn: Conn, store_product_id: uuid.UUID, label: str) -> None:
    """마트 라벨이 비어 있고 그 마트의 다른 상품이 쓰지 않는 이름일 때만 저장한다(덮어쓰지 않는다).

    shortcut: 같은 마트의 다른 수집이 동시에 같은 이름을 다른 상품에 붙이면 둘 다 저장된다. 그러면
    추천이 미리 선택하지 않을 뿐이다(5.10). 실제로 생기면 마트별 유일 인덱스로 바꾼다.
    """
    conn.execute(
        "update app.store_products sp set store_label = %(label)s"
        " where sp.id = %(id)s and sp.store_label is null"
        " and app.product_text_key(%(label)s) <> '' and not exists ("
        "  select 1 from app.store_products o where o.store_id = sp.store_id and o.id <> sp.id"
        "   and app.product_text_key(o.store_label) = app.product_text_key(%(label)s))",
        {"id": store_product_id, "label": label},
    )
