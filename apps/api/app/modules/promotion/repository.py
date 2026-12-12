import uuid
from datetime import datetime
from typing import Any

from psycopg import sql

from app.db.connection import Conn, Row

ADMIN_SELECT = sql.SQL(
    "select pm.id, pm.store_id, s.name as store_name, pm.source_id, ps.source_type,"
    " ps.label as source_label, pm.title, pm.description, pm.valid_from, pm.valid_until,"
    " pm.active, pm.replaces_id,"
    " (select r.id from app.promotions r where r.replaces_id = pm.id) as replaced_by_id,"
    " (select count(*) from app.price_records pr where pr.promotion_id = pm.id"
    "    and pr.revoked_at is null and pr.superseded_at is null)::int as current_price_count,"
    " pm.created_at, pm.updated_at"
    " from app.promotions pm"
    " join app.stores s on s.id = pm.store_id"
    " join app.price_sources ps on ps.id = pm.source_id"
)


def list_admin(
    conn: Conn,
    store_id: uuid.UUID | None,
    active: bool | None,
    current: bool,
    after: tuple[datetime | None, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    # 정렬: valid_from desc nulls last, id. 기간 불명(둘 다 null)은 current에서 뺀다(보완 1-2)
    query = sql.SQL(
        "{select} where (%(store_id)s::uuid is null or pm.store_id = %(store_id)s)"
        " and (%(active)s::boolean is null or pm.active = %(active)s)"
        " and (not %(current)s or ("
        "      (pm.valid_from is not null or pm.valid_until is not null)"
        "      and (pm.valid_from is null or pm.valid_from <= now())"
        "      and (pm.valid_until is null or now() < pm.valid_until)))"
        " and (not %(paged)s"
        "      or (%(after_at)s::timestamptz is not null"
        "          and (pm.valid_from < %(after_at)s"
        "               or (pm.valid_from = %(after_at)s and pm.id > %(after_id)s)"
        "               or pm.valid_from is null))"
        "      or (%(after_at)s::timestamptz is null"
        "          and pm.valid_from is null and pm.id > %(after_id)s))"
        " order by pm.valid_from desc nulls last, pm.id limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            "store_id": store_id,
            "active": active,
            "current": current,
            "paged": after is not None,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, promotion_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where pm.id = %s").format(select=ADMIN_SELECT), (promotion_id,)
    ).fetchone()


def get_raw(conn: Conn, promotion_id: uuid.UUID) -> Row | None:
    return conn.execute(
        "select id, store_id, source_id, title, description, valid_from, valid_until, active,"
        " replaces_id, confirm_key from app.promotions where id = %s",
        (promotion_id,),
    ).fetchone()


def by_confirm_key(conn: Conn, key: str) -> Row | None:
    return conn.execute(
        "select id, replaces_id, valid_from, valid_until from app.promotions"
        " where confirm_key = %s",
        (key,),
    ).fetchone()


def replaced_by(conn: Conn, promotion_id: uuid.UUID) -> uuid.UUID | None:
    row = conn.execute(
        "select id from app.promotions where replaces_id = %s", (promotion_id,)
    ).fetchone()
    found = row["id"] if row else None
    return found if isinstance(found, uuid.UUID) else None


def insert(conn: Conn, values: dict[str, Any]) -> uuid.UUID:
    query = sql.SQL("insert into app.promotions ({cols}) values ({vals}) returning id").format(
        cols=sql.SQL(", ").join(sql.Identifier(k) for k in values),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in values),
    )
    row = conn.execute(query, values).fetchone()
    assert row is not None
    new_id = row["id"]
    assert isinstance(new_id, uuid.UUID)
    return new_id


def update(conn: Conn, promotion_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.promotions set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": promotion_id},
    )
    return cur.rowcount == 1


def corrected_count(conn: Conn, new_id: uuid.UUID, old_id: uuid.UUID) -> int:
    """새 행사로 옮겨 온 정정 기록 수(기존 행사의 기록을 정정한 것)."""
    row = conn.execute(
        "select count(*)::int as n from app.price_records n"
        " join app.price_records o on o.id = n.supersedes_id"
        " where n.promotion_id = %s and o.promotion_id = %s",
        (new_id, old_id),
    ).fetchone()
    assert row is not None
    n = row["n"]
    assert isinstance(n, int)
    return n
