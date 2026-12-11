import uuid

from app.core.cursor import decode_cursor
from app.core.errors import AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.modules.region.service import not_found
from app.modules.store_product import repository
from app.modules.store_product.schemas import StoreProductCreate, StoreProductUpdate

# 정렬이 다르므로 커서 종류도 다르다(다른 정렬의 커서는 400)
BY_STORE_CURSOR = "admin-store-products-by-store"
BY_PRODUCT_CURSOR = "admin-store-products-by-product"


def _invalid(where: str, field: str, message: str, kind: str) -> AppError:
    detail = ErrorDetail(loc=[where, field], message=message, type=kind)
    return AppError(422, "VALIDATION_ERROR", "입력값이 올바르지 않습니다.", [detail])


def list_admin(
    conn: Conn,
    store_id: uuid.UUID | None,
    product_id: uuid.UUID | None,
    active: bool | None,
    cursor: str | None,
    limit: int,
) -> tuple[list[Row], str | None]:
    if store_id is None and product_id is None:
        raise _invalid("query", "store_id", "store_id 또는 product_id가 필요합니다.", "missing")
    order: repository.Order = "product" if store_id is not None else "store"
    kind = BY_STORE_CURSOR if order == "product" else BY_PRODUCT_CURSOR
    after = None
    if cursor:
        name, sp_id = decode_cursor(cursor, kind, ["str", "uuid"])
        assert isinstance(name, str) and isinstance(sp_id, uuid.UUID)
        after = (name, sp_id)
    rows = repository.list_admin(conn, store_id, product_id, active, order, after, limit + 1)
    sort_key = "product_name" if order == "product" else "store_name"
    return page(rows, limit, kind, lambda r: [r[sort_key], r["id"]])


def create(conn: Conn, body: StoreProductCreate) -> Row:
    # 부모 잠금 순서: 마트(→지역) 다음 상품(→상품군→카테고리).
    # 비활성화 UPDATE와의 경합은 T06과 같이 잠금으로 막는다
    if not repository.lock_store(conn, body.store_id):
        raise _invalid(
            "body", "store_id", "존재하지 않거나 비활성인 마트(또는 지역)입니다.", "inactive_store"
        )
    if not repository.lock_product(conn, body.product_id):
        raise _invalid(
            "body",
            "product_id",
            "존재하지 않거나 비활성인 상품(또는 상품군·카테고리)입니다.",
            "inactive_product",
        )
    with integrity_errors():
        new_id = repository.insert(conn, body.store_id, body.product_id, body.store_label)
    row = repository.get_admin(conn, new_id)
    assert row is not None
    return row


def update(conn: Conn, store_product_id: uuid.UUID, body: StoreProductUpdate) -> Row:
    changes = body.changes()
    if changes:
        with integrity_errors():
            found = repository.update(conn, store_product_id, changes)
        if not found:
            raise not_found()
    row = repository.get_admin(conn, store_product_id)
    if row is None:
        raise not_found()
    return row
