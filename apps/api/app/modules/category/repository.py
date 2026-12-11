import uuid
from decimal import Decimal

from psycopg import sql

from app.db.connection import Conn, Row

ADMIN_COLUMNS = sql.SQL(
    "id, code, name, base_quantity, base_unit, sort_order, active, created_at, updated_at"
)


def list_public(conn: Conn) -> list[Row]:
    return conn.execute(
        "select id, code, name, base_quantity, base_unit, sort_order from app.categories"
        " where active order by sort_order, name, id"
    ).fetchall()


def sort_key(conn: Conn, category_id: uuid.UUID) -> tuple[int, str, uuid.UUID] | None:
    row = conn.execute(
        "select sort_order, name, id from app.categories where id = %s", (category_id,)
    ).fetchone()
    return (row["sort_order"], row["name"], row["id"]) if row else None


def list_admin(
    conn: Conn, active: bool | None, after: tuple[int, str, uuid.UUID] | None, limit: int
) -> list[Row]:
    query = sql.SQL(
        "select {cols} from app.categories"
        " where (%(active)s::boolean is null or active = %(active)s)"
        " and (%(after_order)s::integer is null"
        "      or (sort_order, name, id) > (%(after_order)s, %(after_name)s, %(after_id)s))"
        " order by sort_order, name, id limit %(limit)s"
    ).format(cols=ADMIN_COLUMNS)
    return conn.execute(
        query,
        {
            "active": active,
            "after_order": after[0] if after else None,
            "after_name": after[1] if after else None,
            "after_id": after[2] if after else None,
            "limit": limit,
        },
    ).fetchall()


def insert(
    conn: Conn, code: str, name: str, base_quantity: Decimal, base_unit: str, sort_order: int
) -> Row:
    row = conn.execute(
        sql.SQL(
            "insert into app.categories (code, name, base_quantity, base_unit, sort_order)"
            " values (%s, %s, %s, %s, %s) returning {cols}"
        ).format(cols=ADMIN_COLUMNS),
        (code, name, base_quantity, base_unit, sort_order),
    ).fetchone()
    assert row is not None
    return row


def update(conn: Conn, category_id: uuid.UUID, changes: dict[str, object]) -> Row | None:
    if not changes:
        return conn.execute(
            sql.SQL("select {cols} from app.categories where id = %s").format(cols=ADMIN_COLUMNS),
            (category_id,),
        ).fetchone()
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    return conn.execute(
        sql.SQL("update app.categories set {sets} where id = %(id)s returning {cols}").format(
            sets=assignments, cols=ADMIN_COLUMNS
        ),
        {**changes, "id": category_id},
    ).fetchone()
