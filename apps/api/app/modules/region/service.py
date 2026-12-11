import uuid

from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.modules.region import repository
from app.modules.region.schemas import RegionCreate, RegionUpdate

ADMIN_CURSOR = "admin-regions"


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", DEFAULT_MESSAGES[404])


def list_public(conn: Conn) -> list[Row]:
    return repository.list_public(conn)


def list_admin(
    conn: Conn, active: bool | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        name, region_id = decode_cursor(cursor, ADMIN_CURSOR, ["str", "uuid"])
        assert isinstance(name, str) and isinstance(region_id, uuid.UUID)
        after = (name, region_id)
    rows = repository.list_admin(conn, active, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR, lambda r: [r["name"], r["id"]])


def create(conn: Conn, body: RegionCreate) -> Row:
    with integrity_errors():
        return repository.insert(conn, body.code, body.name)


def update(conn: Conn, region_id: uuid.UUID, body: RegionUpdate) -> Row:
    with integrity_errors():
        row = repository.update(conn, region_id, body.changes())
    if row is None:
        raise not_found()
    return row
