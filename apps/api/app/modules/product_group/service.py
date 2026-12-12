import uuid

from app.core.cursor import decode_cursor
from app.core.errors import AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.modules.product_group import repository
from app.modules.product_group.schemas import ProductGroupCreate, ProductGroupUpdate
from app.modules.region.service import not_found

ADMIN_CURSOR = "admin-product-groups"


def invalid(field: str, message: str, kind: str) -> AppError:
    detail = ErrorDetail(loc=["body", field], message=message, type=kind)
    return AppError(422, "VALIDATION_ERROR", "입력값이 올바르지 않습니다.", [detail])


def list_public(conn: Conn, category_code: str | None) -> list[Row]:
    return repository.list_public(conn, category_code)


def list_admin(
    conn: Conn,
    category_id: uuid.UUID | None,
    active: bool | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        name, group_id = decode_cursor(cursor, ADMIN_CURSOR, ["str", "uuid"])
        assert isinstance(name, str) and isinstance(group_id, uuid.UUID)
        after = (name, group_id)
    rows = repository.list_admin(conn, category_id, active, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR, lambda r: [r["name"], r["id"]])


def create(conn: Conn, body: ProductGroupCreate) -> Row:
    if not repository.lock_active_category(conn, body.category_id):
        raise invalid(
            "category_id", "존재하지 않거나 비활성인 카테고리입니다.", "inactive_category"
        )
    with integrity_errors():
        group_id = repository.insert(conn, body.category_id, body.name)
    row = repository.get_admin(conn, group_id)
    assert row is not None
    return row


def update(conn: Conn, group_id: uuid.UUID, body: ProductGroupUpdate) -> Row:
    changes = body.changes()
    if changes:
        with integrity_errors():
            found = repository.update(conn, group_id, changes)
        if not found:
            raise not_found()
    row = repository.get_admin(conn, group_id)
    if row is None:
        raise not_found()
    return row
