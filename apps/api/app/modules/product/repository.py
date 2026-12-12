import uuid
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb

from app.db.connection import Conn, Row

_FROM = sql.SQL(
    " from app.products p join app.product_groups g on g.id = p.group_id"
    " join app.categories c on c.id = g.category_id"
)
ADMIN_SELECT = sql.SQL(
    "select p.id, p.group_id, g.name as group_name, g.category_id, c.code as category_code,"
    " p.product_type, p.name, p.brand, p.manufacturer, p.origin, p.quantity, p.quantity_unit,"
    " p.pack_count, p.base_quantity, p.base_unit,"
    " coalesce(p.base_quantity, c.base_quantity) as effective_base_quantity,"
    " coalesce(p.base_unit, c.base_unit) as effective_base_unit,"
    " p.attributes, p.active, p.created_at, p.updated_at{from_}"
).format(from_=_FROM)
# 공개 노출(실효 활성) = 상품·상품군·카테고리 모두 활성(2026-12-12 claude-main 공통 계약 A)
PUBLIC_SELECT = sql.SQL(
    "select p.id, p.group_id, g.name as group_name, c.code as category_code, p.product_type,"
    " p.name, p.brand, p.manufacturer, p.origin, p.quantity, p.quantity_unit, p.pack_count,"
    " coalesce(p.base_quantity, c.base_quantity) as base_quantity,"
    " coalesce(p.base_unit, c.base_unit) as base_unit, p.attributes,"
    " coalesce((select array_agg(b.gtin order by b.gtin) from app.product_barcodes b"
    "           where b.product_id = p.id), '{{}}') as barcodes{from_}"
    " where p.active and g.active and c.active"
).format(from_=_FROM)


def list_admin(
    conn: Conn,
    filters: dict[str, Any],
    after: tuple[str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    # q: 이름·브랜드의 비교 키(app.product_text_key, 공백 유무·대소문자·전각 무시) 부분 일치.
    # 관리자 찾기용
    query = sql.SQL(
        "{select} where (%(active)s::boolean is null or p.active = %(active)s)"
        " and (%(category_id)s::uuid is null or g.category_id = %(category_id)s)"
        " and (%(group_id)s::uuid is null or p.group_id = %(group_id)s)"
        " and (%(q)s::text is null"
        "      or strpos(app.product_text_key(p.name), app.product_text_key(%(q)s)) > 0"
        "      or strpos(app.product_text_key(p.brand), app.product_text_key(%(q)s)) > 0)"
        " and (%(after_name)s::text is null or (p.name, p.id) > (%(after_name)s, %(after_id)s))"
        " order by p.name, p.id limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            **filters,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, product_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where p.id = %s").format(select=ADMIN_SELECT), (product_id,)
    ).fetchone()


def barcodes_of(conn: Conn, product_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        "select id, raw_code, gtin, created_at from app.product_barcodes"
        " where product_id = %s order by created_at, id",
        (product_id,),
    ).fetchall()


def aliases_of(conn: Conn, product_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        "select id, alias, created_at from app.product_aliases"
        " where product_id = %s order by created_at, id",
        (product_id,),
    ).fetchall()


def get_public(conn: Conn, product_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} and p.id = %s").format(select=PUBLIC_SELECT), (product_id,)
    ).fetchone()


def get_public_by_gtin(conn: Conn, gtin: str) -> Row | None:
    query = sql.SQL(
        "{select} and p.id = (select b.product_id from app.product_barcodes b where b.gtin = %s)"
    ).format(select=PUBLIC_SELECT)
    return conn.execute(query, (gtin,)).fetchone()


def lock_group(conn: Conn, group_id: uuid.UUID) -> Row | None:
    """상품군과 카테고리를 FOR SHARE로 잠그고 실효 활성·카테고리·기준 단위를 돌려준다.

    잠금은 이 트랜잭션이 끝날 때까지 상품군·카테고리 비활성화(UPDATE)를 기다리게 한다(T06 방식).
    """
    return conn.execute(
        "select g.active and c.active as active, g.category_id, c.base_unit"
        " from app.product_groups g join app.categories c on c.id = g.category_id"
        " where g.id = %s for share",
        (group_id,),
    ).fetchone()


def category_of(conn: Conn, product_id: uuid.UUID) -> uuid.UUID | None:
    row = conn.execute(
        "select g.category_id from app.products p join app.product_groups g on g.id = p.group_id"
        " where p.id = %s",
        (product_id,),
    ).fetchone()
    if row is None:
        return None
    category_id = row["category_id"]
    assert isinstance(category_id, uuid.UUID)
    return category_id


def insert(conn: Conn, values: dict[str, object]) -> uuid.UUID:
    params = {k: Jsonb(v) if k == "attributes" else v for k, v in values.items()}
    query = sql.SQL("insert into app.products ({cols}) values ({vals}) returning id").format(
        cols=sql.SQL(", ").join(sql.Identifier(k) for k in params),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in params),
    )
    row = conn.execute(query, params).fetchone()
    assert row is not None
    product_id = row["id"]
    assert isinstance(product_id, uuid.UUID)
    return product_id


def update(conn: Conn, product_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.products set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": product_id},
    )
    return cur.rowcount == 1


def name_key_matches(conn: Conn, product_id: uuid.UUID, text: str) -> bool | None:
    """상품이 없으면 None. 있으면 이름 키가 text의 키와 같은지. 상품 행을 FOR SHARE로 잠근다."""
    row = conn.execute(
        "select app.product_text_key(name) = app.product_text_key(%s) as same"
        " from app.products where id = %s for share",
        (text, product_id),
    ).fetchone()
    return None if row is None else row["same"] is True


def product_exists(conn: Conn, product_id: uuid.UUID) -> bool:
    row = conn.execute(
        "select 1 from app.products where id = %s for share", (product_id,)
    ).fetchone()
    return row is not None


def insert_barcode(conn: Conn, product_id: uuid.UUID, raw_code: str) -> Row:
    row = conn.execute(
        "insert into app.product_barcodes (product_id, raw_code) values (%s, %s)"
        " returning id, raw_code, gtin, created_at",
        (product_id, raw_code),
    ).fetchone()
    assert row is not None
    return row


def barcode_owner(conn: Conn, gtin: str) -> uuid.UUID | None:
    row = conn.execute(
        "select product_id from app.product_barcodes where gtin = %s", (gtin,)
    ).fetchone()
    if row is None:
        return None
    owner = row["product_id"]
    assert isinstance(owner, uuid.UUID)
    return owner


def delete_barcode(conn: Conn, product_id: uuid.UUID, barcode_id: uuid.UUID) -> bool:
    cur = conn.execute(
        "delete from app.product_barcodes where id = %s and product_id = %s",
        (barcode_id, product_id),
    )
    return cur.rowcount == 1


def insert_alias(conn: Conn, product_id: uuid.UUID, alias: str) -> Row:
    row = conn.execute(
        "insert into app.product_aliases (product_id, alias) values (%s, %s)"
        " returning id, alias, created_at",
        (product_id, alias),
    ).fetchone()
    assert row is not None
    return row


def delete_alias(conn: Conn, product_id: uuid.UUID, alias_id: uuid.UUID) -> bool:
    cur = conn.execute(
        "delete from app.product_aliases where id = %s and product_id = %s",
        (alias_id, product_id),
    )
    return cur.rowcount == 1
