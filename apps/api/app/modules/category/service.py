import uuid

from app.core.cursor import decode_cursor, invalid_cursor
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.modules.category import repository
from app.modules.category.schemas import CategoryCreate, CategoryUpdate
from app.modules.region.service import not_found

ADMIN_CURSOR = "admin-categories"


def list_public(conn: Conn) -> list[Row]:
    return repository.list_public(conn)


def list_admin(
    conn: Conn, active: bool | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        after = repository.sort_key(conn, decode_cursor(cursor, ADMIN_CURSOR))
        if after is None:
            raise invalid_cursor()
    rows = repository.list_admin(conn, active, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR)


def create(conn: Conn, body: CategoryCreate) -> Row:
    with integrity_errors():
        return repository.insert(
            conn, body.code, body.name, body.base_quantity, body.base_unit, body.sort_order
        )


def update(conn: Conn, category_id: uuid.UUID, body: CategoryUpdate) -> Row:
    with integrity_errors():
        row = repository.update(conn, category_id, body.changes())
    if row is None:
        raise not_found()
    return row
