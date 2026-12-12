"""정정·철회와 불변 이력 (R4, R5, BR-008). 철회는 최종 상태: 철회된 가격은 정정·재철회·복구 불가."""

import time
import uuid
from datetime import UTC, datetime
from typing import LiteralString

import pytest
from psycopg import sql

from tests.db.conftest import Connect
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
    cleanup,
    insert_many,
    insert_price,
    price_values,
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
    # 공백뿐인 사유는 T08 정규형 CHECK가 먼저 잡는다(CHECK는 이름순으로 평가된다)
    with violates(db, CHECK, "price_records_revoke_reason_canonical"):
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


# ── 리뷰 1차: 한 문장 정정 순환, 정정 표시, 서버 시각 ──


def test_single_statement_mutual_corrections_rejected(db: Conn, world: World) -> None:
    # 두 행이 서로를 정정 대상으로 가리키면 순환이 되고 최신 행이 0개가 된다(codex S1).
    original = insert_price(db, world)
    first, second = uuid.uuid4(), uuid.uuid4()
    rows = [
        price_values(world, id=first, supersedes_id=second),
        price_values(world, id=second, supersedes_id=first),
    ]
    with violates(db, FK, "price_records_supersedes_fkey"):
        insert_many(db, "price_records", rows)
    # 이미 있는 원본을 정정하는 정상 경로는 그대로 된다.
    with accepted(db):
        insert_price(db, world, supersedes_id=original)


def test_single_statement_chain_on_existing_original_accepted(db: Conn, world: World) -> None:
    # 대상이 그 행보다 먼저 존재하면(같은 문장의 앞 행 포함) 순서가 생겨 순환할 수 없다.
    original = insert_price(db, world)
    first, second = uuid.uuid4(), uuid.uuid4()
    rows = [
        price_values(world, id=first, supersedes_id=original),
        price_values(world, id=second, supersedes_id=first),
    ]
    with accepted(db):
        insert_many(db, "price_records", rows)


def test_correction_marks_original_superseded(db: Conn, world: World) -> None:
    # 원본의 정정 표시 시각은 정정본의 공개 시각과 같은 사건 시각이다.
    original = insert_price(db, world)
    assert (
        scalar(db, "select superseded_at from app.price_records where id = %s", (original,)) is None
    )
    correction = insert_price(db, world, supersedes_id=original)
    same = scalar(
        db,
        "select o.superseded_at = c.published_at from app.price_records o, app.price_records c"
        " where o.id = %s and c.id = %s",
        (original, correction),
    )
    assert same is True


def test_superseded_mark_requires_a_correction(mdb: Conn, mworld: World) -> None:
    price = insert_price(mdb, mworld)
    with violates(mdb, INTEGRITY, "price_records_superseded_requires_correction"):
        mdb.execute("update app.price_records set superseded_at = now() where id = %s", (price,))


def test_new_price_cannot_start_superseded(mdb: Conn, mworld: World) -> None:
    with violates(mdb, INTEGRITY, "price_records_insert_not_superseded"):
        insert_price(mdb, mworld, superseded_at=datetime.now(UTC))


SERVER_TIME_COLUMNS = ["created_at", "published_at", "superseded_at", "revoked_at"]


@pytest.mark.parametrize("column", SERVER_TIME_COLUMNS)
def test_api_role_cannot_supply_server_times(adb: Conn, aworld: World, column: str) -> None:
    # 시각 열은 실행 역할의 INSERT 열 권한에 없다(서버가 정한다, 리뷰 S2·재리뷰 S2).
    with violates(adb, PRIVILEGE):
        insert_price(adb, aworld, **{column: datetime(2000, 1, 1, tzinfo=UTC)})


@pytest.mark.parametrize("column", ["created_at", "published_at"])
@pytest.mark.parametrize(
    "value", [datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC), None]
)
def test_owner_supplied_insert_times_are_overwritten(
    mdb: Conn, mworld: World, column: str, value: datetime | None
) -> None:
    before = scalar(mdb, "select clock_timestamp()")
    price = insert_price(mdb, mworld, **{column: value})
    row = mdb.execute(
        "select created_at, published_at from app.price_records where id = %s", (price,)
    ).fetchone()
    after = scalar(mdb, "select clock_timestamp()")
    assert row is not None
    assert isinstance(before, datetime) and isinstance(after, datetime)
    assert row[0] == row[1]
    assert isinstance(row[0], datetime) and before <= row[0] <= after


def test_revoked_at_is_server_time(db: Conn, world: World) -> None:
    # 철회는 revoked_at에 아무 값이나 넣어 요청하고, 서버가 잠금 뒤 시각으로 덮어쓴다.
    price = insert_price(db, world)
    db.execute(
        "update app.price_records set revoked_at = '1999-01-01Z', revoked_by = %s,"
        " revoke_reason = '소급 시도' where id = %s",
        (world.admin, price),
    )
    ok = scalar(
        db,
        "select revoked_at >= published_at and revoked_at > '2026-01-01Z'"
        " from app.price_records where id = %s",
        (price,),
    )
    assert ok is True


def test_published_at_is_required(mdb: Conn) -> None:
    nullable = scalar(
        mdb,
        "select is_nullable from information_schema.columns where table_schema = 'app'"
        " and table_name = 'price_records' and column_name = 'published_at'",
    )
    assert nullable == "NO"


# ── 재리뷰 1 S2: 먼저 시작한 트랜잭션이 늦게 커밋된 원본을 정정·철회해도 시간이 역전되지 않는다 ──


def test_correction_and_revocation_never_precede_original(
    migration_connect: Connect, api_connect: Connect, committed_admin: uuid.UUID
) -> None:
    setup = migration_connect()
    with setup.transaction():
        world = build_world(setup, committed_admin)
    late = api_connect()  # READ COMMITTED
    try:
        with late.transaction():
            late.execute("select 1")  # 트랜잭션 시작: now()가 여기서 고정된다
            time.sleep(0.05)
            with setup.transaction():
                first = insert_price(setup, world)
                second = insert_price(setup, world)
            correction = insert_price(late, world, supersedes_id=first)
            revoke(late, world, second)
        row = setup.execute(
            "select o.published_at <= c.published_at, o.published_at <= o.superseded_at,"
            " o.superseded_at = c.published_at, r.published_at <= r.revoked_at,"
            " o.created_at <= c.created_at"
            " from app.price_records o, app.price_records c, app.price_records r"
            " where o.id = %s and c.id = %s and r.id = %s",
            (first, correction, second),
        ).fetchone()
        setup.commit()
        assert row == (True, True, True, True, True)
    finally:
        late.close()
        cleanup(setup, world)
        setup.close()
