import uuid

from psycopg import sql

from app.db.connection import Conn, Row

ADMIN_COLUMNS = sql.SQL("id, code, name, active, created_at, updated_at")


def list_public(conn: Conn) -> list[Row]:
    return conn.execute(
        "select id, code, name from app.regions where active order by name, id"
    ).fetchall()


def sort_key(conn: Conn, region_id: uuid.UUID) -> tuple[str, uuid.UUID] | None:
    row = conn.execute("select name, id from app.regions where id = %s", (region_id,)).fetchone()
    return (row["name"], row["id"]) if row else None


def list_admin(
    conn: Conn, active: bool | None, after: tuple[str, uuid.UUID] | None, limit: int
) -> list[Row]:
    query = sql.SQL(
        "select {cols} from app.regions"
        " where (%(active)s::boolean is null or active = %(active)s)"
        " and (%(after_name)s::text is null or (name, id) > (%(after_name)s, %(after_id)s))"
        " order by name, id limit %(limit)s"
    ).format(cols=ADMIN_COLUMNS)
    return conn.execute(
        query,
        {
            "active": active,
            "after_name": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def insert(conn: Conn, code: str, name: str) -> Row:
    row = conn.execute(
        sql.SQL("insert into app.regions (code, name) values (%s, %s) returning {cols}").format(
            cols=ADMIN_COLUMNS
        ),
        (code, name),
    ).fetchone()
    assert row is not None
    return row


def update(conn: Conn, region_id: uuid.UUID, changes: dict[str, object]) -> Row | None:
    if not changes:
        return conn.execute(
            sql.SQL("select {cols} from app.regions where id = %s").format(cols=ADMIN_COLUMNS),
            (region_id,),
        ).fetchone()
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in changes
    )
    return conn.execute(
        sql.SQL("update app.regions set {sets} where id = %(id)s returning {cols}").format(
            sets=assignments, cols=ADMIN_COLUMNS
        ),
        {**changes, "id": region_id},
    ).fetchone()
