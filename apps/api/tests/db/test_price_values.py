"""가격 기록 값 제약: 금액·수량·타입·조건·출처·마트 일치·멱등성 키·기간.

위험 R3, R6~R8, R10, R13, R14.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg.types.json import Jsonb

from app.db.schema import MAX_PRICE_WON, PRICE_TYPES
from tests.db.helpers import (
    CHECK,
    FK,
    NOT_NULL,
    UNIQUE,
    Conn,
    World,
    accepted,
    insert_price,
    scalar,
    violates,
)

# ── 금액 (C1~C6, C9) ──


@pytest.mark.parametrize("price", [0, -1])
def test_sale_price_must_be_positive(db: Conn, world: World, price: int) -> None:
    with violates(db, CHECK, "price_records_sale_price_positive"):
        insert_price(db, world, sale_price=price)


@pytest.mark.parametrize("price", [1, MAX_PRICE_WON])
def test_sale_price_boundaries_inside_are_accepted(db: Conn, world: World, price: int) -> None:
    with accepted(db):
        insert_price(db, world, sale_price=price)


def test_sale_price_above_max_rejected(db: Conn, world: World) -> None:
    assert MAX_PRICE_WON == 99_999_999
    with violates(db, CHECK, "price_records_sale_price_max"):
        insert_price(db, world, sale_price=MAX_PRICE_WON + 1)


def test_regular_price_null_is_unknown(db: Conn, world: World) -> None:
    with accepted(db):
        insert_price(db, world, regular_price=None)


@pytest.mark.parametrize("price", [0, -1])
def test_regular_price_zero_or_negative_rejected(db: Conn, world: World, price: int) -> None:
    # 판매가가 1 이상이므로 "정상가 >= 판매가"가 정상가 0·음수를 함께 막는다.
    with violates(db, CHECK, "price_records_regular_not_below_sale"):
        insert_price(db, world, regular_price=price, sale_price=1)


def test_regular_price_above_max_rejected(db: Conn, world: World) -> None:
    with violates(db, CHECK, "price_records_regular_price_max"):
        insert_price(db, world, regular_price=MAX_PRICE_WON + 1)


def test_regular_price_must_not_be_below_sale_price(db: Conn, world: World) -> None:
    with violates(db, CHECK, "price_records_regular_not_below_sale"):
        insert_price(db, world, sale_price=1290, regular_price=1289)
    with accepted(db):
        insert_price(db, world, sale_price=1290, regular_price=1290)


def test_fractional_won_is_rounded_by_integer_column(db: Conn, world: World) -> None:
    # C9 특성 기록: integer 열은 소수 금액을 오류 없이 반올림한다.
    # 소수 거부는 API Won 타입 책임이다.
    price_id = insert_price(db, world, sale_price=Decimal("1290.5"))
    stored = scalar(db, "select sale_price from app.price_records where id = %s", (price_id,))
    assert stored == 1291


# ── 수량 (C7, C8) ──


@pytest.mark.parametrize("quantity", [Decimal(0), Decimal("-0.001"), Decimal("NaN")])
def test_quantity_must_be_positive_and_not_nan(db: Conn, world: World, quantity: Decimal) -> None:
    with violates(db, CHECK, "price_records_quantity_positive"):
        insert_price(db, world, quantity=quantity)


def test_smallest_quantity_accepted(db: Conn, world: World) -> None:
    with accepted(db):
        insert_price(db, world, quantity=Decimal("0.001"))


def test_pack_count_must_be_positive(db: Conn, world: World) -> None:
    with violates(db, CHECK, "price_records_pack_count_positive"):
        insert_price(db, world, pack_count=0)


# ── 타입·단위·조건 (E1~E5) ──


@pytest.mark.parametrize("price_type", ["SALE", "regular", ""])
def test_unknown_price_type_rejected(db: Conn, world: World, price_type: str) -> None:
    with violates(db, CHECK, "price_records_price_type_allowed"):
        insert_price(db, world, price_type=price_type)


@pytest.mark.parametrize("price_type", PRICE_TYPES)
def test_each_price_type_accepted(db: Conn, world: World, price_type: str) -> None:
    extra: dict[str, object] = {}
    if price_type == "PROMOTION":
        extra["promotion_id"] = world.promo_a
    if price_type == "MULTIBUY":
        extra.update(buy_count=1, free_count=1)
    # T08 유형별 조건(price_records_conditions_by_type)
    if price_type in ("MEMBER", "CARD"):
        extra["conditions"] = Jsonb({"description": "회원 전용"})
    if price_type == "BULK":
        extra["conditions"] = Jsonb({"bundle_quantity": 2})
    with accepted(db):
        insert_price(db, world, price_type=price_type, **extra)


@pytest.mark.parametrize("unit", ["근", "G", "kilogram", "개"])
def test_unknown_quantity_unit_rejected(db: Conn, world: World, unit: str) -> None:
    with violates(db, CHECK, "price_records_quantity_unit_allowed"):
        insert_price(db, world, quantity_unit=unit)


def test_multibuy_requires_counts(db: Conn, world: World) -> None:
    with violates(db, CHECK, "price_records_multibuy_counts"):
        insert_price(db, world, price_type="MULTIBUY")
    with violates(db, CHECK, "price_records_multibuy_counts"):
        insert_price(db, world, price_type="REGULAR", buy_count=1, free_count=1)
    with violates(db, CHECK, "price_records_free_count_positive"):
        insert_price(db, world, price_type="MULTIBUY", buy_count=2, free_count=0)


def test_promotion_type_requires_promotion(db: Conn, world: World) -> None:
    # T08 price_records_promotion_iff_type가 이름순으로 먼저 평가되어 같은 위반을 잡는다
    with violates(db, CHECK, "price_records_promotion_iff_type"):
        insert_price(db, world, price_type="PROMOTION")
    # 비행사가에 행사 연결도 거부(T08 리뷰 1차 codex S2-2)
    with violates(db, CHECK, "price_records_promotion_iff_type"):
        insert_price(db, world, price_type="REGULAR", promotion_id=world.promo_a)


@pytest.mark.parametrize("value", [[], "x", None, 1])
def test_conditions_must_be_object(db: Conn, world: World, value: object) -> None:
    with violates(db, CHECK, "price_records_conditions_object"):
        insert_price(db, world, conditions=Jsonb(value))


def test_conditions_empty_object_accepted(db: Conn, world: World) -> None:
    with accepted(db):
        insert_price(db, world, conditions=Jsonb({}))


def test_created_at_defaults_to_server_time(db: Conn, world: World) -> None:
    price_id = insert_price(db, world)
    assert scalar(db, "select created_at from app.price_records where id = %s", (price_id,))


# ── 출처·마트 일치 (C10~C13) ──


def test_source_is_required(db: Conn, world: World) -> None:
    with violates(db, NOT_NULL, column="source_id"):
        insert_price(db, world, source_id=None)


def test_source_must_exist(db: Conn, world: World) -> None:
    with violates(db, FK, "price_records_source_id_fkey"):
        insert_price(db, world, source_id=world.region)


def test_promotion_from_another_store_rejected(db: Conn, world: World) -> None:
    with violates(db, FK, "price_records_promotion_fkey"):
        insert_price(db, world, price_type="PROMOTION", promotion_id=world.promo_b)
    with accepted(db):
        insert_price(db, world, price_type="PROMOTION", promotion_id=world.promo_a)


def test_store_id_must_match_store_product(db: Conn, world: World) -> None:
    with violates(db, FK, "price_records_store_product_fkey"):
        insert_price(db, world, store_id=world.store_b, store_product_id=world.sp_a)


def test_regular_price_without_promotion_accepted(db: Conn, world: World) -> None:
    with accepted(db):
        insert_price(db, world, promotion_id=None)


# ── 멱등성 키 (C14, C15) ──


def test_duplicate_idempotency_key_rejected(db: Conn, world: World) -> None:
    insert_price(db, world, idempotency_key="collect:item-0001")
    with violates(db, UNIQUE, "price_records_idempotency_key_key"):
        insert_price(db, world, idempotency_key="collect:item-0001")


def test_idempotency_key_is_case_sensitive_and_has_no_spaces(db: Conn, world: World) -> None:
    # 정책: 키는 그대로 비교한다(대소문자 구분). 공백·허용 밖 문자는 형식 CHECK로 거부한다.
    insert_price(db, world, idempotency_key="abcdefgh")
    with accepted(db):
        insert_price(db, world, idempotency_key="ABCDEFGH")
    for key in ["abcdefgh ", " abcdefgh", "short", "a" * 129, "키키키키키키키키"]:
        with violates(db, CHECK, "price_records_idempotency_key_format"):
            insert_price(db, world, idempotency_key=key)


# ── 기간 (D1~D4) ──

START = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)  # 2026-12-08 00:00 KST


def test_valid_range_must_be_ordered(db: Conn, world: World) -> None:
    for until in [START, START - timedelta(seconds=1)]:
        with violates(db, CHECK, "price_records_valid_range"):
            insert_price(db, world, valid_from=START, valid_until=until)
    with accepted(db):
        insert_price(db, world, valid_from=START, valid_until=START + timedelta(microseconds=1))


@pytest.mark.parametrize(
    ("valid_from", "valid_until"), [(None, None), (START, None), (None, START)]
)
def test_open_or_unknown_period_allowed(
    db: Conn, world: World, valid_from: datetime | None, valid_until: datetime | None
) -> None:
    with accepted(db):
        insert_price(db, world, valid_from=valid_from, valid_until=valid_until)
