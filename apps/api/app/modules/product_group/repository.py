import uuid

from psycopg import sql

from app.db.connection import Conn, Row

ADMIN_SELECT = sql.SQL(
    "select g.id, g.category_id, c.code as category_code, c.name as category_name, g.name,"
    " g.active, g.created_at, g.updated_at"
    " from app.product_groups g join app.categories c on c.id = g.category_id"
)


def list_public(conn: Conn, category_code: str | None) -> list[Row]:
    # 실효 활성: 상품군과 카테고리가 모두 활성(2026-12-12 claude-main 공통 계약 A)
    return conn.execute(
        "select g.id, c.code as category_code, g.name"
        " from app.product_groups g join app.categories c on c.id = g.category_id"
        " where g.active and c.active and (%(code)s::text is null or c.code = %(code)s)"
        " order by c.sort_order, c.code, g.name, g.id",
        {"code": category_code},
    ).fetchall()


def list_admin(
    conn: Conn,
    category_id: uuid.UUID | None,
    active: bool | None,
    after: tuple[str, uuid.UUID] | None,
    limit: int,
) -> list[Row]:
    query = sql.SQL(
        "{select} where (%(active)s::boolean is null or g.active = %(active)s)"
        " and (%(category_id)s::uuid is null or g.category_id = %(category_id)s)"
        " and (%(after_name)s::text is null or (g.name, g.id) > (%(after_name)s, %(after_id)s))"
        " order by g.name, g.id limit %(limit)s"
    ).format(select=ADMIN_SELECT)
    return conn.execute(
        query,
        {
            "active": active,
            "category_id": category_id,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def get_admin(conn: Conn, group_id: uuid.UUID) -> Row | None:
    return conn.execute(
        sql.SQL("{select} where g.id = %s").format(select=ADMIN_SELECT), (group_id,)
    ).fetchone()


def lock_active_category(conn: Conn, category_id: uuid.UUID) -> bool:
    """카테고리가 있고 활성이면 True. FOR SHARE로 이 트랜잭션 동안 비활성화를 기다리게 한다."""
    row = conn.execute(
        "select active from app.categories where id = %s for share", (category_id,)
    ).fetchone()
    return row is not None and row["active"] is True


def insert(conn: Conn, category_id: uuid.UUID, name: str) -> uuid.UUID:
    row = conn.execute(
        "insert into app.product_groups (category_id, name) values (%s, %s) returning id",
        (category_id, name),
    ).fetchone()
    assert row is not None
    group_id = row["id"]
    assert isinstance(group_id, uuid.UUID)
    return group_id


def update(conn: Conn, group_id: uuid.UUID, changes: dict[str, object]) -> bool:
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    cur = conn.execute(
        sql.SQL("update app.product_groups set {sets} where id = %(id)s").format(sets=assignments),
        {**changes, "id": group_id},
    )
    return cur.rowcount == 1
