import uuid

from app.core.cursor import decode_cursor, invalid_cursor
from app.core.errors import AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.modules.region.service import not_found
from app.modules.store import repository
from app.modules.store.schemas import StoreCreate, StoreUpdate

PUBLIC_CURSOR = "stores"
ADMIN_CURSOR = "admin-stores"


def _after(conn: Conn, cursor: str | None, kind: str) -> tuple[str, uuid.UUID] | None:
    if not cursor:
        return None
    after = repository.sort_key(conn, decode_cursor(cursor, kind))
    if after is None:
        raise invalid_cursor()
    return after


def list_public(
    conn: Conn, region_code: str | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = _after(conn, cursor, PUBLIC_CURSOR)
    rows = repository.list_public(conn, region_code, after, limit + 1)
    return page(rows, limit, PUBLIC_CURSOR)


def get_public(conn: Conn, store_id: uuid.UUID) -> Row:
    row = repository.get_public(conn, store_id)
    if row is None:
        raise not_found()
    return row


def list_admin(
    conn: Conn, active: bool | None, region_id: uuid.UUID | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = _after(conn, cursor, ADMIN_CURSOR)
    rows = repository.list_admin(conn, active, region_id, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR)


def create(conn: Conn, body: StoreCreate) -> Row:
    if not repository.lock_active_region(conn, body.region_id):
        detail = ErrorDetail(
            loc=["body", "region_id"],
            message="존재하지 않거나 비활성인 지역입니다.",
            type="inactive_region",
        )
        raise AppError(422, "VALIDATION_ERROR", "입력값이 올바르지 않습니다.", [detail])
    with integrity_errors():
        store_id = repository.insert(conn, body.region_id, body.name, body.address)
    row = repository.get_admin(conn, store_id)
    assert row is not None
    return row


def update(conn: Conn, store_id: uuid.UUID, body: StoreUpdate) -> Row:
    changes = body.changes()
    if changes:
        with integrity_errors():
            found = repository.update(conn, store_id, changes)
        if not found:
            raise not_found()
    row = repository.get_admin(conn, store_id)
    if row is None:
        raise not_found()
    return row
