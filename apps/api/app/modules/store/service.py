import uuid
from collections import defaultdict
from datetime import UTC, datetime

from app.core.cursor import decode_cursor, invalid_cursor
from app.core.errors import AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import integrity_errors
from app.modules.comparison.engine import FUTURE_SKEW, STALE_AFTER
from app.modules.product import search
from app.modules.region.service import not_found
from app.modules.store import repository
from app.modules.store.schemas import StoreCreate, StoreUpdate

PUBLIC_CURSOR = "stores"
ADMIN_CURSOR = "admin-stores"


def _after(cursor: str | None, kind: str) -> tuple[str, uuid.UUID] | None:
    if not cursor:
        return None
    name, store_id = decode_cursor(cursor, kind, ["str", "uuid"])
    assert isinstance(name, str) and isinstance(store_id, uuid.UUID)
    return name, store_id


def _key(row: Row) -> list[object]:
    return [row["name"], row["id"]]


def list_public(
    conn: Conn, region_code: str | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = _after(cursor, PUBLIC_CURSOR)
    rows = repository.list_public(conn, region_code, after, limit + 1)
    return page(rows, limit, PUBLIC_CURSOR, _key)


def get_public(conn: Conn, store_id: uuid.UUID) -> Row:
    row = repository.get_public(conn, store_id)
    if row is None:
        raise not_found()
    return row


def list_admin(
    conn: Conn, active: bool | None, region_id: uuid.UUID | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = _after(cursor, ADMIN_CURSOR)
    rows = repository.list_admin(conn, active, region_id, after, limit + 1)
    return page(rows, limit, ADMIN_CURSOR, _key)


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


# ──────────────────────── 마트 일반가(T26, contract 5.19절 (3)) ────────────────────────

PRICES_CURSOR = "store-prices"


def _price_key(row: Row) -> tuple[int, str, str, uuid.UUID]:
    """카테고리 sort_order → 카테고리 이름 → 상품 이름 → 상품 id. 가격 순위가 아니다."""
    return (
        row["category_sort_order"],
        row["category_name"],
        row["product_name"],
        row["product_id"],
    )


def _prices_after(
    cursor: str | None, store_id: uuid.UUID
) -> tuple[int, str, str, uuid.UUID] | None:
    if not cursor:
        return None
    issued, order, category, name, product_id = decode_cursor(
        cursor, PRICES_CURSOR, ["uuid", "sort_order", "str", "str", "uuid"]
    )
    if issued != store_id:  # 다른 마트의 커서
        raise invalid_cursor()
    assert isinstance(order, int) and isinstance(category, str)
    assert isinstance(name, str) and isinstance(product_id, uuid.UUID)
    return order, category, name, product_id


def regular_prices(
    conn: Conn, store_id: uuid.UUID, now: datetime, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    """상품마다 이 마트의 5.4 EXACT·REGULAR 대표가 1건.

    대표는 마트 안에서만 정해지므로(5.4 D1) 이 마트의 기록만으로 `compare`를 돌린 값이 5.17 REGULAR
    묶음의 이 마트 가격과 같다. 요약은 5.16 `regular_summary`를 그대로 쓴다(1곳이라 최저 = 대표).
    쿼리: 마트 1 + 기록 1.
    """
    after = _prices_after(cursor, store_id)
    if repository.get_public(conn, store_id) is None:
        raise not_found()
    utc_now = now.astimezone(UTC)
    rows = repository.regular_records(conn, store_id, utc_now - STALE_AFTER, utc_now + FUTURE_SKEW)
    by_product: dict[uuid.UUID, list[Row]] = defaultdict(list)
    for r in rows:
        by_product[r["product_id"]].append(r)
    items: list[Row] = []
    for product_id, own in by_product.items():
        first = own[0]
        product = search.product_info(
            {
                **first,
                "id": product_id,
                "quantity": first["product_quantity"],
                "quantity_unit": first["product_quantity_unit"],
                "pack_count": first["product_pack_count"],
            }
        )
        records = [search.price_record(r) for r in own]
        regular = search.regular_summary(
            product, records, {r["id"]: r["source_type"] for r in own}, now
        )
        if regular is None:  # 비교 값을 낼 수 있는 현재 일반가가 없다
            continue
        record = regular.record
        assert regular.refresh_at is not None  # 일반가는 관측 168시간 경계가 늘 있다
        items.append(
            {
                **first,
                "price_id": record.id,
                "sale_price": regular.summary["sale_price"],
                "unit_price": regular.summary["unit_price"],
                "observed_at": record.observed_at,
                "display_until": regular.refresh_at,
                "source_type": regular.summary["source_type"],
                "product": {
                    "id": product_id,
                    "name": first["product_name"],
                    "brand": first["brand"],
                    "origin": first["origin"],
                    "category_code": first["category_code"],
                    "quantity": record.quantity,
                    "quantity_unit": record.quantity_unit,
                    "pack_count": record.pack_count,
                },
            }
        )
    items.sort(key=_price_key)
    if after is not None:
        items = [r for r in items if _price_key(r) > after]
    return page(items, limit, PRICES_CURSOR, lambda r: [store_id, *_price_key(r)])
