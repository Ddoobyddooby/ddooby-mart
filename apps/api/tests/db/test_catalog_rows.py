"""상품·바코드·매핑·관리자·FK 동작과 시각 (R9~R13, R15, R18)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.db.schema import PRODUCT_TYPES, QUANTITY_UNITS
from tests.db.helpers import (
    CHECK,
    FK,
    UNIQUE,
    Conn,
    World,
    accepted,
    insert,
    insert_price,
    product_values,
    scalar,
    violates,
)

# ── 상품 (E3, E4, C7) ──


def test_unknown_product_type_rejected(db: Conn, world: World) -> None:
    with violates(db, CHECK, "products_product_type_allowed"):
        insert(db, "products", product_values(world.group, product_type="OTHER"))


@pytest.mark.parametrize("product_type", PRODUCT_TYPES)
def test_each_product_type_accepted(db: Conn, world: World, product_type: str) -> None:
    with accepted(db):
        insert(db, "products", product_values(world.group, product_type=product_type))


# 실효 기준 단위와 맞는 단위만 받는다(T07 products_unit_compatible). 단·망·팩은 신선식품만(T07)
_COMPATIBLE_BASE = {"g": "g", "kg": "g", "mL": "mL", "L": "mL", "ea": "ea"}


@pytest.mark.parametrize("unit", QUANTITY_UNITS)
def test_each_quantity_unit_accepted(db: Conn, world: World, unit: str) -> None:
    base = _COMPATIBLE_BASE.get(unit)
    override = {"base_quantity": Decimal(1), "base_unit": base} if base else {}
    values = product_values(world.group, product_type="FRESH", quantity_unit=unit, **override)
    with accepted(db):
        insert(db, "products", values)


def test_unknown_product_unit_rejected(db: Conn, world: World) -> None:
    with violates(db, CHECK, "products_quantity_unit_allowed"):
        insert(db, "products", product_values(world.group, quantity_unit="근"))


@pytest.mark.parametrize("quantity", [Decimal(0), Decimal(-1), Decimal("NaN")])
def test_product_quantity_must_be_positive(db: Conn, world: World, quantity: Decimal) -> None:
    with violates(db, CHECK, "products_quantity_positive"):
        insert(db, "products", product_values(world.group, quantity=quantity))


def test_standard_product_needs_quantity_fresh_may_omit(db: Conn, world: World) -> None:
    no_quantity = {"quantity": None, "quantity_unit": None}
    with violates(db, CHECK, "products_standard_has_quantity"):
        insert(db, "products", product_values(world.group, **no_quantity))
    with accepted(db):
        insert(db, "products", product_values(world.group, product_type="FRESH", **no_quantity))


def test_quantity_and_unit_come_together(db: Conn, world: World) -> None:
    with violates(db, CHECK, "products_quantity_pair"):
        insert(db, "products", product_values(world.group, quantity_unit=None))


def test_base_unit_override_is_paired_and_limited(db: Conn, world: World) -> None:
    with violates(db, CHECK, "products_base_pair"):
        insert(db, "products", product_values(world.group, base_quantity=Decimal(100)))
    with violates(db, CHECK, "products_base_unit_allowed"):
        insert(
            db, "products", product_values(world.group, base_quantity=Decimal(1), base_unit="kg")
        )
    with accepted(db):
        insert(
            db, "products", product_values(world.group, base_quantity=Decimal(100), base_unit="g")
        )


@pytest.mark.parametrize("value", [[], "x", None])
def test_product_attributes_must_be_object(db: Conn, world: World, value: object) -> None:
    with violates(db, CHECK, "products_attributes_object"):
        insert(db, "products", product_values(world.group, attributes=Jsonb(value)))


def test_category_base_quantity_rejects_nan(db: Conn, world: World) -> None:
    values: dict[str, object] = {
        "code": "nan-test",
        "name": "x",
        "base_quantity": Decimal("NaN"),
        "base_unit": "g",
    }
    with violates(db, CHECK, "categories_base_quantity_positive"):
        insert(db, "categories", values)


# ── 바코드 (B1~B8) ──


def add_barcode(db: Conn, product: uuid.UUID, raw: str) -> uuid.UUID:
    return insert(db, "product_barcodes", {"product_id": product, "raw_code": raw})


def test_barcode_keeps_leading_zeros_and_normalizes_to_gtin14(db: Conn, world: World) -> None:
    barcode = add_barcode(db, world.product, "0012345678905")
    row = db.execute(
        "select raw_code, gtin from app.product_barcodes where id = %s", (barcode,)
    ).fetchone()
    assert row == ("0012345678905", "00012345678905")


@pytest.mark.parametrize(
    "raw",
    [
        "12345-678",
        " 8801043014830",
        "8801043014830 ",
        "\uff18\uff18\uff10\uff11\uff10\uff14\uff13\uff10\uff11\uff14\uff18\uff13\uff10",
        "1234567",  # 7자리
        "123456789012345",  # 15자리
        "1234567890",  # 10자리
        "",
    ],
)
def test_barcode_format_rejected(db: Conn, world: World, raw: str) -> None:
    with violates(db, CHECK, "product_barcodes_raw_code_format"):
        add_barcode(db, world.product, raw)


def test_barcode_check_digit_rejected(db: Conn, world: World) -> None:
    with violates(db, CHECK, "product_barcodes_gtin_check_digit"):
        add_barcode(db, world.product, "012345678906")


def test_same_gtin_twice_rejected(db: Conn, world: World) -> None:
    add_barcode(db, world.product, "8801043014830")
    with violates(db, UNIQUE, "product_barcodes_gtin_key"):
        add_barcode(db, world.product2, "8801043014830")


def test_upc_a_and_ean13_of_same_item_collide(db: Conn, world: World) -> None:
    add_barcode(db, world.product, "012345678905")  # UPC-A
    with violates(db, UNIQUE, "product_barcodes_gtin_key"):
        add_barcode(db, world.product2, "0012345678905")  # 같은 상품의 EAN-13 표기


def test_product_may_have_several_barcodes(db: Conn, world: World) -> None:
    add_barcode(db, world.product, "8801043014830")
    add_barcode(db, world.product, "4006381333931")
    count = scalar(
        db, "select count(*) from app.product_barcodes where product_id = %s", (world.product,)
    )
    assert count == 2


def test_ean8_stored_and_normalized(db: Conn, world: World) -> None:
    barcode = add_barcode(db, world.product, "96385074")
    gtin = scalar(db, "select gtin from app.product_barcodes where id = %s", (barcode,))
    assert gtin == "00000096385074"


def test_gtin_cannot_be_written_directly(db: Conn, world: World) -> None:
    with violates(db, "428C9"):  # generated column
        insert(
            db,
            "product_barcodes",
            {"product_id": world.product, "raw_code": "96385074", "gtin": "00000000000000"},
        )


# ── unique·관리자 (U1, A1~A3) ──


def test_store_product_mapping_unique(db: Conn, world: World) -> None:
    with violates(db, UNIQUE, "store_products_store_id_product_id_key"):
        insert(db, "store_products", {"store_id": world.store_a, "product_id": world.product})


def test_alias_unique_per_product(db: Conn, world: World) -> None:
    insert(db, "product_aliases", {"product_id": world.product, "alias": "신라면 120g"})
    with violates(db, UNIQUE, "product_aliases_product_id_alias_key"):
        insert(db, "product_aliases", {"product_id": world.product, "alias": "신라면 120g"})


def test_admin_mapping_unique_and_requires_auth_user(mdb: Conn) -> None:
    user_id = uuid.uuid4()
    mdb.execute(
        "insert into auth.users (id, aud, role, email) values"
        " (%s, 'authenticated', 'authenticated', %s)",
        (user_id, f"a-{user_id.hex[:8]}@example.invalid"),
    )
    insert(mdb, "admin_users", {"user_id": user_id})
    with violates(mdb, UNIQUE, "admin_users_user_id_key"):
        insert(mdb, "admin_users", {"user_id": user_id})
    with violates(mdb, FK, "admin_users_user_id_fkey"):
        insert(mdb, "admin_users", {"user_id": uuid.uuid4()})
    # A3: 매핑이 있는 auth 사용자는 지울 수 없다(RESTRICT). 매핑을 먼저 정리한다.
    with violates(mdb, FK, "admin_users_user_id_fkey"):
        mdb.execute("delete from auth.users where id = %s", (user_id,))


# ── FK 삭제 동작 (F1, F2) ──


def test_referenced_rows_cannot_be_deleted(mdb: Conn, mworld: World) -> None:
    # 삭제 권한이 있는 migration 역할로도 RESTRICT가 막는다.
    insert_price(mdb, mworld)
    cases = [
        ("store_products", mworld.sp_a, "price_records_store_product_fkey"),
        ("product_groups", mworld.group, "products_group_id_fkey"),
        ("regions", mworld.region, "stores_region_id_fkey"),
        ("categories", mworld.category, "product_groups_category_id_fkey"),
        ("price_sources", mworld.source, "promotions_source_id_fkey"),
    ]
    for table, row_id, constraint in cases:
        with violates(mdb, FK, constraint):
            mdb.execute(
                sql.SQL("delete from app.{} where id = %s").format(sql.Identifier(table)),
                (row_id,),
            )


# ── 시각 (D5~D7) ──

KST_END = "2026-12-14 00:00:00+09"  # "13일까지"의 종료(제외) 시각


def test_timestamptz_keeps_instant_across_session_timezones(mdb: Conn, mworld: World) -> None:
    mdb.execute("set local timezone = 'UTC'")
    price_id = insert_price(mdb, mworld, valid_until=datetime(2026, 12, 13, 15, 0, tzinfo=UTC))
    mdb.execute("set local timezone = 'Asia/Seoul'")
    same = scalar(
        mdb,
        "select valid_until = %s::timestamptz from app.price_records where id = %s",
        (KST_END, price_id),
    )
    text = scalar(mdb, "select valid_until::text from app.price_records where id = %s", (price_id,))
    assert same is True
    assert text == "2026-12-14 00:00:00+09"


def test_period_boundary_includes_start_excludes_end(mdb: Conn, mworld: World) -> None:
    start = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)  # 12-08 00:00 KST
    end = datetime(2026, 12, 13, 15, 0, tzinfo=UTC)  # 12-14 00:00 KST
    price_id = insert_price(mdb, mworld, valid_from=start, valid_until=end)
    query = (
        "select valid_from <= %s::timestamptz and %s::timestamptz < valid_until"
        " from app.price_records where id = %s"
    )

    def active_at(moment: datetime) -> object:
        return scalar(mdb, query, (moment, moment, price_id))

    assert active_at(start) is True
    assert active_at(end - timedelta(microseconds=1)) is True
    assert active_at(end) is False
    assert active_at(start - timedelta(microseconds=1)) is False


def test_promotion_period_order(db: Conn, world: World) -> None:
    start = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)
    values: dict[str, object] = {
        "store_id": world.store_a,
        "source_id": world.source,
        "title": "기간 테스트",
        "valid_from": start,
        "valid_until": start,
    }
    with violates(db, CHECK, "promotions_valid_range"):
        insert(db, "promotions", values)
