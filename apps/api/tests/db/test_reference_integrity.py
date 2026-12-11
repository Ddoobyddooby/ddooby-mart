"""가격이 가리키는 대상이 사후에 바뀌지 않는지, 출처가 같은 마트에만 붙는지 (리뷰 1차 S1·S2-1).

* 마트별 상품: store_id·product_id 불변. 실행 역할은 store_label·active만 수정한다.
  다른 상품이면 새 매핑을 만들고 기존 매핑을 비활성화한다.
* 행사: store_id·source_id·valid_from·valid_until 불변(가격 연결 여부와 무관하게 항상).
  실행 역할은 title·description·active만 수정한다. 기간 정정은 새 행사로 등록한다.
* 출처: RECEIPT·PRICE_TAG·FLYER는 마트 필수, 같은 마트의 가격·행사에만 붙는다.
  MANUAL·BULK_IMPORT는 마트를 비워 두면 어느 마트에나 붙는 공유 출처, 지정하면 그 마트 전용.
"""

from datetime import UTC, datetime

import pytest
from psycopg import sql

from tests.db.helpers import (
    CHECK,
    INTEGRITY,
    PRIVILEGE,
    Conn,
    World,
    accepted,
    add_source,
    insert,
    insert_price,
    product_values,
    scalar,
    violates,
)

LATER = datetime(2026, 12, 31, 15, 0, tzinfo=UTC)

# ── 마트별 상품 매핑 ──


@pytest.mark.parametrize("column", ["product_id", "store_id"])
def test_api_role_cannot_remap_store_product(adb: Conn, aworld: World, column: str) -> None:
    insert_price(adb, aworld)
    target = aworld.product2 if column == "product_id" else aworld.store_b
    with violates(adb, PRIVILEGE):
        adb.execute(
            sql.SQL("update app.store_products set {} = %s where id = %s").format(
                sql.Identifier(column)
            ),
            (target, aworld.sp_a),
        )


def test_api_role_can_relabel_and_deactivate_store_product(adb: Conn, aworld: World) -> None:
    adb.execute(
        "update app.store_products set store_label = '신라면(봉)', active = false where id = %s",
        (aworld.sp_a,),
    )
    assert (
        scalar(adb, "select active from app.store_products where id = %s", (aworld.sp_a,)) is False
    )


@pytest.mark.parametrize("column", ["product_id", "store_id"])
def test_owner_cannot_change_store_product_identity(mdb: Conn, mworld: World, column: str) -> None:
    other_product = insert(mdb, "products", product_values(mworld.group, name="다른 상품"))
    target = other_product if column == "product_id" else mworld.store_b
    with violates(mdb, INTEGRITY, "store_products_immutable_columns"):
        mdb.execute(
            sql.SQL("update app.store_products set {} = %s where id = %s").format(
                sql.Identifier(column)
            ),
            (target, mworld.sp_a2),
        )


# ── 행사 ──


@pytest.mark.parametrize("column", ["valid_until", "valid_from", "source_id", "store_id"])
def test_api_role_cannot_change_promotion_terms(adb: Conn, aworld: World, column: str) -> None:
    values: dict[str, object] = {
        "valid_until": LATER,
        "valid_from": LATER,
        "source_id": aworld.source,
        "store_id": aworld.store_b,
    }
    with violates(adb, PRIVILEGE):
        adb.execute(
            sql.SQL("update app.promotions set {} = %s where id = %s").format(
                sql.Identifier(column)
            ),
            (values[column], aworld.promo_a),
        )


def test_api_role_can_edit_promotion_text_and_active(adb: Conn, aworld: World) -> None:
    adb.execute(
        "update app.promotions set title = '연말 특가', description = '설명', active = false"
        " where id = %s",
        (aworld.promo_a,),
    )


@pytest.mark.parametrize("column", ["valid_until", "store_id", "source_id"])
def test_owner_cannot_change_promotion_terms(mdb: Conn, mworld: World, column: str) -> None:
    values: dict[str, object] = {"valid_until": LATER, "store_id": mworld.store_b}
    value = add_source(mdb, mworld, "MANUAL") if column == "source_id" else values[column]
    with violates(mdb, INTEGRITY, "promotions_immutable_columns"):
        mdb.execute(
            sql.SQL("update app.promotions set {} = %s where id = %s").format(
                sql.Identifier(column)
            ),
            (value, mworld.promo_a),
        )


# ── 출처의 마트 ──


@pytest.mark.parametrize("source_type", ["RECEIPT", "PRICE_TAG", "FLYER"])
def test_store_bound_source_types_need_store(db: Conn, world: World, source_type: str) -> None:
    with violates(db, CHECK, "price_sources_store_required"):
        add_source(db, world, source_type, store=None)


@pytest.mark.parametrize("source_type", ["MANUAL", "BULK_IMPORT"])
def test_shared_source_types_may_omit_store(db: Conn, world: World, source_type: str) -> None:
    with accepted(db):
        source = add_source(db, world, source_type, store=None)
        insert_price(db, world, source_id=source)
        insert_price(
            db, world, store_id=world.store_b, store_product_id=world.sp_b, source_id=source
        )


def test_price_cannot_use_another_stores_source(db: Conn, world: World) -> None:
    receipt_b = add_source(db, world, "RECEIPT", store=world.store_b)
    with violates(db, INTEGRITY, "price_records_source_store_match"):
        insert_price(db, world, source_id=receipt_b)
    with accepted(db):
        insert_price(
            db, world, store_id=world.store_b, store_product_id=world.sp_b, source_id=receipt_b
        )


def test_store_specific_manual_source_also_matches(db: Conn, world: World) -> None:
    manual_b = add_source(db, world, "MANUAL", store=world.store_b)
    with violates(db, INTEGRITY, "price_records_source_store_match"):
        insert_price(db, world, source_id=manual_b)


def test_promotion_cannot_use_another_stores_source(db: Conn, world: World) -> None:
    flyer_b = add_source(db, world, "FLYER", store=world.store_b)
    values: dict[str, object] = {"store_id": world.store_a, "source_id": flyer_b, "title": "A 특가"}
    with violates(db, INTEGRITY, "promotions_source_store_match"):
        insert(db, "promotions", values)
    with accepted(db):
        insert(db, "promotions", {**values, "store_id": world.store_b})


@pytest.mark.parametrize(("column", "value"), [("store_id", "store_b"), ("source_type", "FLYER")])
def test_source_store_binding_is_immutable(
    mdb: Conn, mworld: World, column: str, value: str
) -> None:
    # 이미 쓰인 출처의 마트·유형을 소유자가 바꾸면 가격·행사와 어긋난다(재리뷰 1 S1).
    receipt_a = add_source(mdb, mworld, "RECEIPT", store=mworld.store_a)
    insert_price(mdb, mworld, source_id=receipt_a)
    new_value: object = mworld.store_b if value == "store_b" else value
    with violates(mdb, INTEGRITY, "price_sources_immutable_columns"):
        mdb.execute(
            sql.SQL("update app.price_sources set {} = %s where id = %s").format(
                sql.Identifier(column)
            ),
            (new_value, receipt_a),
        )


def test_api_role_cannot_update_sources(adb: Conn, aworld: World) -> None:
    with violates(adb, PRIVILEGE):
        adb.execute(
            "update app.price_sources set store_id = %s where id = %s",
            (aworld.store_b, aworld.source),
        )
