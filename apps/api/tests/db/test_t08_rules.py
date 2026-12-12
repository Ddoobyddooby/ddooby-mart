"""T08 migration의 DB 규칙을 API를 거치지 않고 확인한다(migration 역할·API 실행 역할 양쪽).

API 동작은 test_price_api.py가 본다. 여기서는 API 밖 쓰기(직접 SQL)도 같은 규칙에 막히는지 본다.
"""

from datetime import datetime, timedelta, timezone

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from tests.db.helpers import (
    CHECK,
    INTEGRITY,
    UNIQUE,
    Conn,
    World,
    accepted,
    insert,
    insert_price,
    revoke,
    scalar,
    violates,
)

KST = timezone(timedelta(hours=9))
SAME_DAY = datetime(2026, 12, 11, 9, 0, tzinfo=KST)


# ── 정규형 CHECK ──


@pytest.mark.parametrize("label", [" 전단지", "전단지 ", "전단  지", "", "x" * 201])
def test_source_label_must_be_canonical(db: Conn, world: World, label: str) -> None:
    with violates(db, CHECK, "price_sources_label_canonical"):
        insert(
            db,
            "price_sources",
            {"source_type": "MANUAL", "label": label, "created_by": world.admin},
        )


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("title", " 특가", "promotions_title_canonical"),
        ("title", "x" * 201, "promotions_title_canonical"),
        ("description", "설명 ", "promotions_description_canonical"),
        ("description", "x" * 1001, "promotions_description_canonical"),
    ],
)
def test_promotion_text_must_be_canonical(
    db: Conn, world: World, column: str, value: str, constraint: str
) -> None:
    values: dict[str, object] = {"store_id": world.store_a, "source_id": world.source}
    values["title"] = "특가"
    values[column] = value
    with violates(db, CHECK, constraint):
        insert(db, "promotions", values)


def test_revoke_reason_must_be_canonical(db: Conn, world: World) -> None:
    price = insert_price(db, world)
    for reason in (" 오입력", "오입력 ", "오  입력", "x" * 501):
        with violates(db, CHECK, "price_records_revoke_reason_canonical"):
            revoke(db, world, price, reason=reason)


# ── 값 범위·조건 ──


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        (
            {"observed_at": datetime(2019, 12, 31, 23, 59, tzinfo=KST)},
            "price_records_observed_at_min",
        ),
        (
            {"price_type": "MULTIBUY", "buy_count": 100, "free_count": 1},
            "price_records_buy_free_max",
        ),
        ({"pack_count": 1000}, "price_records_pack_count_range"),
        ({"conditions": Jsonb({"color": "red"})}, "price_records_conditions_allowed"),
        ({"conditions": Jsonb({"purchase_limit": "2"})}, "price_records_conditions_allowed"),
        ({"conditions": Jsonb({"description": " 조건"})}, "price_records_conditions_allowed"),
        ({"price_type": "MEMBER"}, "price_records_conditions_by_type"),
        ({"conditions": Jsonb({"description": "조건"})}, "price_records_conditions_by_type"),
        (
            {"price_type": "BULK", "conditions": Jsonb({"description": "묶음"})},
            "price_records_conditions_by_type",
        ),
        (
            {
                "price_type": "MEMBER",
                "conditions": Jsonb({"description": "회원", "card_issuer": "OO"}),
            },
            "price_records_conditions_by_type",
        ),
    ],
)
def test_price_value_rules(
    db: Conn, world: World, overrides: dict[str, object], constraint: str
) -> None:
    with violates(db, CHECK, constraint):
        insert_price(db, world, **overrides)


def test_observed_at_lower_bound_is_kst_2020(db: Conn, world: World) -> None:
    with accepted(db):
        insert_price(db, world, observed_at=datetime(2020, 1, 1, tzinfo=KST))


# ── 같은 관측일 중복 ──


def test_duplicate_current_rejected_with_existing_id(db: Conn, world: World) -> None:
    first = insert_price(db, world, quantity=7, observed_at=SAME_DAY)
    with violates(db, UNIQUE, "price_records_duplicate_current"):
        insert_price(db, world, quantity=7, observed_at=SAME_DAY + timedelta(hours=14))
    with pytest.raises(Exception) as caught, db.transaction():
        insert_price(db, world, quantity=7, observed_at=SAME_DAY + timedelta(hours=1))
    assert f"existing_price_id={first}" in str(caught.value)
    with accepted(db):  # 다음 KST 날짜
        insert_price(db, world, quantity=7, observed_at=SAME_DAY + timedelta(hours=15))


def test_duplicate_nulls_compare_equal(db: Conn, world: World) -> None:
    insert_price(db, world, quantity=8, observed_at=SAME_DAY, regular_price=None)
    with violates(db, UNIQUE, "price_records_duplicate_current"):
        insert_price(db, world, quantity=8, observed_at=SAME_DAY, regular_price=None)
    with accepted(db):
        insert_price(db, world, quantity=8, observed_at=SAME_DAY, regular_price=1500)


def test_duplicate_ignores_revoked(db: Conn, world: World) -> None:
    first = insert_price(db, world, quantity=9, observed_at=SAME_DAY)
    revoke(db, world, first)
    with accepted(db):
        insert_price(db, world, quantity=9, observed_at=SAME_DAY)


@pytest.mark.parametrize("trigger_name", ["price_records_duplicate_current", "zz_duplicate"])
def test_duplicate_check_does_not_depend_on_trigger_order(
    mdb: Conn, mworld: World, trigger_name: str
) -> None:
    """같은 시점의 AFTER 트리거는 이름순으로 실행된다. 이름을 바꿔 mark_superseded보다
    먼저·나중 어느 쪽이어도, 원본과 같은 내용의 정정(출처만 바꿈)은 통과하고 다른 현재 행과의
    중복은 막혀야 한다(보완 2 Q1)."""
    if trigger_name != "price_records_duplicate_current":
        mdb.execute(
            "alter trigger price_records_duplicate_current on app.price_records"
            " rename to zz_duplicate"
        )
    names = [
        row[0]
        for row in mdb.execute(
            "select tgname from pg_trigger where tgrelid = 'app.price_records'::regclass"
            " and not tgisinternal and tgname in ('price_records_mark_superseded', %s)"
            " order by tgname",
            (trigger_name,),
        ).fetchall()
    ]
    assert len(names) == 2
    original = insert_price(mdb, mworld, quantity=11, observed_at=SAME_DAY)
    other_source = insert(
        mdb,
        "price_sources",
        {
            "source_type": "RECEIPT",
            "label": "영수증",
            "store_id": mworld.store_a,
            "created_by": mworld.admin,
        },
    )
    with accepted(mdb):
        insert_price(
            mdb,
            mworld,
            quantity=11,
            observed_at=SAME_DAY,
            source_id=other_source,
            supersedes_id=original,
        )
    # 다른 현재 행과 같은 내용의 정정은 막힌다
    insert_price(mdb, mworld, quantity=12, observed_at=SAME_DAY)
    with violates(mdb, UNIQUE, "price_records_duplicate_current"):
        insert_price(mdb, mworld, quantity=12, observed_at=SAME_DAY, supersedes_id=original)


# ── 행사 대체(기간 확정) ──


def test_promotion_replacement_columns(mdb: Conn, mworld: World) -> None:
    start = datetime(2026, 12, 8, tzinfo=KST)
    end = datetime(2026, 12, 14, tzinfo=KST)
    base: dict[str, object] = {
        "store_id": mworld.store_a,
        "source_id": mworld.source,
        "title": "확정 행사",
        "valid_from": start,
        "valid_until": end,
    }
    with violates(mdb, CHECK, "promotions_confirm_pair"):
        insert(mdb, "promotions", {**base, "replaces_id": mworld.promo_a})
    with violates(mdb, CHECK, "promotions_confirm_pair"):
        insert(
            mdb,
            "promotions",
            {**base, "valid_from": None, "replaces_id": mworld.promo_a, "confirm_key": "confirm-1"},
        )
    with violates(mdb, CHECK, "promotions_confirm_key_format"):
        insert(mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "short"})
    with violates(mdb, "23503", "promotions_replaces_fkey"):  # 다른 마트의 행사
        insert(
            mdb, "promotions", {**base, "replaces_id": mworld.promo_b, "confirm_key": "confirm-2"}
        )
    new = insert(
        mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "confirm-3"}
    )
    with violates(mdb, UNIQUE, "promotions_replaces_id_key"):
        insert(
            mdb, "promotions", {**base, "replaces_id": mworld.promo_a, "confirm_key": "confirm-4"}
        )
    with violates(mdb, UNIQUE, "promotions_confirm_key_key"):
        insert(mdb, "promotions", {**base, "replaces_id": new, "confirm_key": "confirm-3"})
    for column, value in (("replaces_id", None), ("confirm_key", "confirm-5")):
        with violates(mdb, INTEGRITY, "promotions_immutable_columns"):
            mdb.execute(
                sql.SQL("update app.promotions set {} = %s where id = %s").format(
                    sql.Identifier(column)
                ),
                (value, new),
            )
    assert (
        scalar(mdb, "select replaces_id from app.promotions where id = %s", (new,))
        == mworld.promo_a
    )


def test_api_role_cannot_call_duplicate_function_directly(adb: Conn) -> None:
    allowed = scalar(
        adb,
        "select has_function_privilege('app.price_records_reject_duplicate_current()', 'execute')",
    )
    assert allowed is False
