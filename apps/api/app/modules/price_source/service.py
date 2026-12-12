import uuid
from datetime import datetime

from app.core.cursor import decode_cursor
from app.core.errors import AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.db.locks import lock_store
from app.modules.price_source import repository
from app.modules.price_source.schemas import STORE_REQUIRED_TYPES, PriceSourceCreate

ADMIN_CURSOR = "admin-price-sources"
VALIDATION_MESSAGE = "입력값이 올바르지 않습니다."


def invalid(loc: list[str | int], message: str, kind: str) -> AppError:
    return AppError(
        422,
        "VALIDATION_ERROR",
        VALIDATION_MESSAGE,
        [ErrorDetail(loc=loc, message=message, type=kind)],
    )


def inactive_store(field: str = "store_id") -> AppError:
    return invalid(["body", field], "존재하지 않거나 비활성인 마트(또는 지역)입니다.", "inactive")


def list_admin(
    conn: Conn,
    store_id: uuid.UUID | None,
    include_shared: bool,
    source_type: str | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        at, source_id = decode_cursor(cursor, ADMIN_CURSOR, ["timestamp", "uuid"])
        assert isinstance(at, datetime) and isinstance(source_id, uuid.UUID)
        after = (at, source_id)
    rows = repository.list_admin(conn, store_id, include_shared, source_type, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR, lambda r: [r["created_at"], r["id"]])


def get(conn: Conn, source_id: uuid.UUID) -> Row | None:
    return repository.get_admin(conn, source_id)


def create(conn: Conn, body: PriceSourceCreate, created_by: uuid.UUID) -> Row:
    if body.source_type in STORE_REQUIRED_TYPES and body.store_id is None:
        raise invalid(
            ["body", "store_id"], "전단지·영수증·가격표 출처는 마트가 필요합니다.", "missing"
        )
    # 같은 마트·유형·라벨 중복은 허용한다(보완 1-11)
    if body.store_id is not None and lock_store(conn, body.store_id) is not True:
        raise inactive_store()
    with integrity_errors():
        new_id = repository.insert(conn, body.source_type, body.label, body.store_id, created_by)
    row = repository.get_admin(conn, new_id)
    assert row is not None
    return row
