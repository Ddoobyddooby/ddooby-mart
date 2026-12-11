import uuid

from psycopg import sql

from app.db.connection import Conn, Row

PUBLIC_SELECT = sql.SQL(
    "select s.id, r.code as region_code, s.name, s.address"
    " from app.stores s join app.regions r on r.id = s.region_id"
)
ADMIN_SELECT = sql.SQL(
    "select s.id, s.region_id, r.code as region_code, s.name, s.address, s.active,"
    " s.created_at, s.updated_at from app.stores s join app.regions r on r.id = s.region_id"
)


def sort_key(conn: Conn, store_id: uuid.UUID) -> tuple[str, uuid.UUID] | None:
    """커서 위치. 활성 여부와 무관하게 읽는다(위치만 정하고 행은 목록 필터가 다시 거른다)."""
    row = conn.execute("select name, id from app.stores where id = %s", (store_id,)).fetchone()
    return (row["name"], row["id"]) if row else None


def list_public(
    conn: Conn, region_code: str | None, after: tuple[str, uuid.UUID] | None, limit: int
) -> list[Row]:
    # 비활성 마트와 비활성 지역의 마트는 소비자에게 보이지 않는다(2026-12-11 사용자 결정).
    query = sql.SQL(
        "{select} where s.active and r.active"
        " and (%(region)s::text is null or r.code = %(region)s)"
        " and (%(after_name)s::text is null or (s.name, s.id) > (%(after_name)s, %(after_id)s))"
        " order by s.name, s.id limit %(limit)s"
    ).format(select=PUBLIC_SELECT)
    return conn.execute(
        query,
        {
            "region": region_code,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_public(conn: Conn, store_id: uuid.UUID) -> Row | None:
    query = sql.SQL("{select} where s.id = %s and s.active and r.active").format(
        select=PUBLIC_SELECT
    )
    return conn.execute(query, (store_id,)).fetchone()


def list_admin(
    conn: Conn,
    active: bool | None,
    region_id: uuid.UUID | None,
    after: tuple[str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "{select} where (%(active)s::boolean is null or s.active = %(active)s)"
        " and (%(region_id)s::uuid is null or s.region_id = %(region_id)s)"
        " and (%(after_name)s::text is null or (s.name, s.id) > (%(after_name)s, %(after_id)s))"
        " order by s.name, s.id limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            "active": active,
            "region_id": region_id,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, store_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where s.id = %s").format(select=ADMIN_SELECT), (store_id,)
    ).fetchone()


def lock_active_region(conn: Conn, region_id: uuid.UUID) -> bool:
    """지역이 있고 활성이면 True.

    행을 FOR SHARE로 잠가 이 트랜잭션이 끝날 때까지 지역 비활성화(UPDATE)를 기다리게 한다.
    """
    row = conn.execute(
        "select active from app.regions where id = %s for share", (region_id,)
    ).fetchone()
    return row is not None and row["active"] is True


def insert(conn: Conn, region_id: uuid.UUID, name: str, address: str | None) -> uuid.UUID:
    row = conn.execute(
        "insert into app.stores (region_id, name, address) values (%s, %s, %s) returning id",
        (region_id, name, address),
    ).fetchone()
    assert row is not None
    store_id = row["id"]
    assert isinstance(store_id, uuid.UUID)
    return store_id


def update(conn: Conn, store_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.stores set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": store_id},
    )
    return cur.rowcount == 1
