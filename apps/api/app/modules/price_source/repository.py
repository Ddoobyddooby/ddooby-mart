import uuid
from datetime import datetime

from psycopg import sql

from app.db.connection import Conn, Row

ADMIN_SELECT = sql.SQL(
    "select ps.id, ps.source_type, ps.label, ps.store_id, s.name as store_name,"
    " a.display_name as created_by_name, ps.created_at"
    " from app.price_sources ps"
    " left join app.stores s on s.id = ps.store_id"
    " join app.admin_users a on a.id = ps.created_by"
)


def list_admin(
    conn: Conn,
    store_id: uuid.UUID | None,
    include_shared: bool,
    source_type: str | None,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        # include_shared: 마트 출처 + 공유 출처(store_id null).
        # store_id 없이 true면 공유 출처만(보완 3)
        "{select} where ((not %(shared)s and (%(store_id)s::uuid is null"
        "                                      or ps.store_id = %(store_id)s))"
        "       or (%(shared)s and (ps.store_id is null or ps.store_id = %(store_id)s)))"
        " and (%(source_type)s::text is null or ps.source_type = %(source_type)s)"
        " and (%(after_at)s::timestamptz is null"
        "      or (ps.created_at, ps.id) < (%(after_at)s, %(after_id)s))"
        " order by ps.created_at desc, ps.id desc limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            "store_id": store_id,
            "shared": include_shared,
            "source_type": source_type,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, source_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where ps.id = %s").format(select=ADMIN_SELECT), (source_id,)
    ).fetchone()


def insert(
    conn: Conn, source_type: str, label: str, store_id: uuid.UUID | None, created_by: uuid.UUID
) -> uuid.UUID:
    row = conn.execute(
        "insert into app.price_sources (source_type, label, store_id, created_by)"
        " values (%s, %s, %s, %s) returning id",
        (source_type, label, store_id, created_by),
    ).fetchone()
    assert row is not None
    new_id = row["id"]
    assert isinstance(new_id, uuid.UUID)
    return new_id


def source_store(conn: Conn, source_id: uuid.UUID) -> tuple[bool, uuid.UUID | None]:
    """(있는지, 출처 마트). 출처의 마트·유형은 불변이라 잠그지 않는다(app/db/locks.py)."""
    row = conn.execute(
        "select store_id from app.price_sources where id = %s", (source_id,)
    ).fetchone()
    if row is None:
        return False, None
    store = row["store_id"]
    return True, store if isinstance(store, uuid.UUID) else None
