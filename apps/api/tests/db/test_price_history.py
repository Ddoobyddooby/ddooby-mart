"""정정·철회와 불변 이력 (R4, R5, BR-008). 철회는 최종 상태: 철회된 가격은 정정·재철회·복구 불가."""

import uuid
from typing import LiteralString

import pytest
from psycopg import sql

from tests.db.helpers import (
    CHECK,
    FK,
    INTEGRITY,
    PRIVILEGE,
    UNIQUE,
    Conn,
    World,
    accepted,
    build_world,
    insert_price,
    revoke,
    scalar,
    violates,
)


def test_correction_keeps_original_values(db: Conn, world: World) -> None:
    original = insert_price(db, world, sale_price=1290)
    insert_price(db, world, sale_price=1190, supersedes_id=original)
    price = scalar(db, "select sale_price from app.price_records where id = %s", (original,))
    assert price == 1290


def test_original_can_be_corrected_only_once(db: Conn, world: World) -> None:
    original = insert_price(db, world)
    insert_price(db, world, supersedes_id=original)
    with violates(db, UNIQUE, "price_records_supersedes_id_key"):
        insert_price(db, world, supersedes_id=original)


def test_correction_can_chain(db: Conn, world: World) -> None:
    first = insert_price(db, world)
    second = insert_price(db, world, supersedes_id=first)
    with accepted(db):
        insert_price(db, world, supersedes_id=second)


def test_correction_cannot_point_to_itself(db: Conn, world: World) -> None:
    own_id = uuid.uuid4()
    with violates(db, CHECK, "price_records_supersedes_not_self"):
        insert_price(db, world, id=own_id, supersedes_id=own_id)


def test_correction_must_stay_on_same_store_product(db: Conn, world: World) -> None:
    original = insert_price(db, world)
    with violates(db, FK, "price_records_supersedes_fkey"):
        insert_price(db, world, store_product_id=world.sp_a2, supersedes_id=original)


def test_correction_target_must_exist(db: Conn, world: World) -> None:
    with violates(db, FK, "price_records_supersedes_fkey"):
        insert_price(db, world, supersedes_id=uuid.uuid4())


def test_revoked_price_cannot_be_corrected(db: Conn, world: World) -> None:
    original = insert_price(db, world)
    revoke(db, world, original)
    with violates(db, INTEGRITY, "price_records_supersedes_not_revoked"):
        insert_price(db, world, supersedes_id=original)


def test_corrected_price_cannot_be_revoked(db: Conn, world: World) -> None:
    # 정정된 원본을 철회하면 "철회된 기록에 정정이 있는" 상태가 된다. 최신 정정본을 철회한다.
    original = insert_price(db, world)
    correction = insert_price(db, world, supersedes_id=original)
    with violates(db, INTEGRITY, "price_records_revoke_not_superseded"):
        revoke(db, world, original)
    with accepted(db):
        revoke(db, world, correction)


def test_revocation_is_final(db: Conn, world: World) -> None:
    price = insert_price(db, world)
    revoke(db, world, price)
    with violates(db, INTEGRITY, "price_records_revoked_is_final"):
        db.execute(
            "update app.price_records set revoked_at = null, revoked_by = null,"
            " revoke_reason = null where id = %s",
            (price,),
        )
    with violates(db, INTEGRITY, "price_records_revoked_is_final"):
        revoke(db, world, price, reason="다시 철회")


def test_revocation_needs_actor_and_reason(db: Conn, world: World) -> None:
    price = insert_price(db, world)
    with violates(db, CHECK, "price_records_revocation_complete"):
        db.execute("update app.price_records set revoked_at = now() where id = %s", (price,))
    with violates(db, CHECK, "price_records_revoke_reason_length"):
        revoke(db, world, price, reason="   ")


def test_new_price_cannot_start_revoked(mdb: Conn, mworld: World) -> None:
    with violates(mdb, INTEGRITY, "price_records_insert_not_revoked"):
        insert_price(
            mdb,
            mworld,
            revoked_at="2026-12-11T00:00:00Z",
            revoked_by=mworld.admin,
            revoke_reason="x",
        )


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("sale_price", 990),
        ("observed_at", "2026-01-01T00:00:00Z"),
        ("published_at", "2026-12-11T00:00:00Z"),
        ("idempotency_key", "changed-key-0001"),
    ],
)
def test_owner_cannot_rewrite_history(mdb: Conn, mworld: World, column: str, value: object) -> None:
    # migration 역할(소유자)에게도 트리거가 불변 열 수정을 막는다.
    price = insert_price(mdb, mworld)
    with violates(mdb, INTEGRITY, "price_records_immutable"):
        mdb.execute(
            sql.SQL("update app.price_records set {} = %s where id = %s").format(
                sql.Identifier(column)
            ),
            (value, price),
        )


def test_owner_cannot_move_correction_link(mdb: Conn, mworld: World) -> None:
    first = insert_price(mdb, mworld)
    second = insert_price(mdb, mworld, supersedes_id=first)
    third = insert_price(mdb, mworld)
    with violates(mdb, INTEGRITY, "price_records_immutable"):
        mdb.execute(
            "update app.price_records set supersedes_id = %s where id = %s", (third, second)
        )
    with violates(mdb, INTEGRITY, "price_records_immutable"):
        # 순환 시도: 원본이 자기 정정본을 가리키게 한다.
        mdb.execute(
            "update app.price_records set supersedes_id = %s where id = %s", (second, first)
        )


@pytest.mark.parametrize(
    "statement",
    [
        "update app.price_records set sale_price = 990 where id = %s",
        "update app.price_records set store_product_id = store_product_id where id = %s",
        "update app.price_records set supersedes_id = null where id = %s",
        "delete from app.price_records where id = %s",
    ],
)
def test_api_role_lacks_rewrite_privileges(
    adb: Conn, committed_admin: uuid.UUID, statement: LiteralString
) -> None:
    world = build_world(adb, committed_admin)
    price = insert_price(adb, world)
    with violates(adb, PRIVILEGE):
        adb.execute(statement, (price,))


def test_api_role_cannot_truncate_history(adb: Conn) -> None:
    with violates(adb, PRIVILEGE):
        adb.execute("truncate app.price_records")
