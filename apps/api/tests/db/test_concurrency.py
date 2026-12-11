"""동시성 (X1~X4). API 실행 역할 연결 2개가 Barrier로 동시에 커밋을 시도한다.

롤백 픽스처로는 볼 수 없어서 커밋한다. 만든 행은 고유 마트·상품에만 붙이고
끝에 migration 역할로 지운다.
각 시도는 쓰기 직후 잠깐 기다렸다 커밋해서 두 트랜잭션이 실제로 겹치게 한다.
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator

import psycopg
import pytest

from tests.db.conftest import Connect
from tests.db.helpers import (
    INTEGRITY,
    UNIQUE,
    Conn,
    World,
    build_world,
    insert,
    insert_price,
    new_key,
    product_values,
    revoke,
    scalar,
)

ROUNDS = 20
Outcome = psycopg.Error | None
Action = Callable[[Conn], object]


@pytest.fixture
def committed_world(
    migration_connect: Connect, committed_admin: uuid.UUID
) -> Iterator[tuple[World, Conn]]:
    conn = migration_connect()
    with conn.transaction():
        world = build_world(conn, committed_admin)
    try:
        yield world, conn
    finally:
        cleanup(conn, world)
        conn.close()


def cleanup(conn: Conn, world: World) -> None:
    stores = [world.store_a, world.store_b]
    conn.rollback()  # 실패한 단언이 남긴 중단 트랜잭션을 정리한다
    with conn.transaction():
        # 정정 체인은 RESTRICT라 끝(정정되지 않은 행)부터 지운다.
        while True:
            cur = conn.execute(
                "delete from app.price_records p where p.store_id = any(%s) and not exists"
                " (select 1 from app.price_records c where c.supersedes_id = p.id)",
                (stores,),
            )
            if cur.rowcount == 0:
                break
        conn.execute("delete from app.promotions where store_id = any(%s)", (stores,))
        conn.execute("delete from app.store_products where store_id = any(%s)", (stores,))
        conn.execute("delete from app.price_sources where id = %s", (world.source,))
        conn.execute("delete from app.products where group_id = %s", (world.group,))
        conn.execute("delete from app.product_groups where id = %s", (world.group,))
        conn.execute("delete from app.categories where id = %s", (world.category,))
        conn.execute("delete from app.stores where id = any(%s)", (stores,))
        conn.execute("delete from app.regions where id = %s", (world.region,))


@pytest.fixture
def api_pair(api_connect: Connect) -> Iterator[tuple[Conn, Conn]]:
    first, second = api_connect(), api_connect()
    try:
        yield first, second
    finally:
        first.close()
        second.close()


def race(pair: tuple[Conn, Conn], first: Action, second: Action) -> tuple[Outcome, Outcome]:
    barrier = threading.Barrier(2, timeout=10)
    outcomes: list[Outcome] = [None, None]

    def run(index: int, conn: Conn, action: Action) -> None:
        barrier.wait()
        try:
            with conn.transaction():
                action(conn)
                conn.execute("select pg_sleep(0.02)")
        except psycopg.Error as err:
            outcomes[index] = err

    threads = [
        threading.Thread(target=run, args=(0, pair[0], first)),
        threading.Thread(target=run, args=(1, pair[1], second)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
        assert not t.is_alive()
    return outcomes[0], outcomes[1]


def single_failure(outcomes: tuple[Outcome, Outcome]) -> psycopg.Error:
    failures = [o for o in outcomes if o is not None]
    assert len(failures) == 1, outcomes
    return failures[0]


def test_x1_same_idempotency_key_commits_once(
    committed_world: tuple[World, Conn], api_pair: tuple[Conn, Conn]
) -> None:
    world, _ = committed_world
    for _ in range(ROUNDS):
        key = new_key()

        def attempt(conn: Conn, key: str = key) -> object:
            return insert_price(conn, world, idempotency_key=key)

        err = single_failure(race(api_pair, attempt, attempt))
        assert err.sqlstate == UNIQUE
        assert err.diag.constraint_name == "price_records_idempotency_key_key"


def test_x2_same_original_corrected_once(
    committed_world: tuple[World, Conn], api_pair: tuple[Conn, Conn]
) -> None:
    world, mconn = committed_world
    for _ in range(ROUNDS):
        with mconn.transaction():
            original = insert_price(mconn, world)

        def correct(conn: Conn, original: uuid.UUID = original) -> object:
            return insert_price(conn, world, supersedes_id=original)

        err = single_failure(race(api_pair, correct, correct))
        assert err.sqlstate == UNIQUE
        assert err.diag.constraint_name == "price_records_supersedes_id_key"
        count = scalar(
            mconn, "select count(*) from app.price_records where supersedes_id = %s", (original,)
        )
        mconn.commit()
        assert count == 1


def test_x3_same_store_product_mapped_once(
    committed_world: tuple[World, Conn], api_pair: tuple[Conn, Conn]
) -> None:
    world, mconn = committed_world
    for i in range(ROUNDS):
        with mconn.transaction():
            product = insert(mconn, "products", product_values(world.group, name=f"동시 {i}"))

        def map_product(conn: Conn, product: uuid.UUID = product) -> object:
            values: dict[str, object] = {"store_id": world.store_b, "product_id": product}
            return insert(conn, "store_products", values)

        err = single_failure(race(api_pair, map_product, map_product))
        assert err.sqlstate == UNIQUE
        assert err.diag.constraint_name == "store_products_store_id_product_id_key"


def test_x4_revoke_and_correct_race_leaves_one_outcome(
    committed_world: tuple[World, Conn], api_pair: tuple[Conn, Conn]
) -> None:
    world, mconn = committed_world
    winners: set[str] = set()
    for _ in range(ROUNDS):
        with mconn.transaction():
            original = insert_price(mconn, world)

        def do_revoke(conn: Conn, original: uuid.UUID = original) -> object:
            revoke(conn, world, original)
            return None

        def do_correct(conn: Conn, original: uuid.UUID = original) -> object:
            return insert_price(conn, world, supersedes_id=original)

        revoke_outcome, correct_outcome = race(api_pair, do_revoke, do_correct)
        err = single_failure((revoke_outcome, correct_outcome))
        assert err.sqlstate == INTEGRITY
        row = mconn.execute(
            "select revoked_at is not null,"
            " exists (select 1 from app.price_records c where c.supersedes_id = p.id)"
            " from app.price_records p where p.id = %s",
            (original,),
        ).fetchone()
        mconn.commit()
        assert row != (True, True)
        if revoke_outcome is None:
            assert err.diag.constraint_name == "price_records_supersedes_not_revoked"
            assert row == (True, False)
            winners.add("revoke")
        else:
            assert err.diag.constraint_name == "price_records_revoke_not_superseded"
            assert row == (False, True)
            winners.add("correct")
    assert winners  # 20회 중 최소 한쪽은 이겼다(분포는 무작위)


# ── X4 결정적 순서 (claude S3-2, codex S2) ──
# 순서를 고정하고 pg_stat_activity로 뒤 트랜잭션이 실제로 잠금을 기다리는지 확인한 뒤
# 앞 트랜잭션을 커밋한다. 세 격리 수준 모두 한쪽만 커밋된다.
# READ COMMITTED는 제약 이름, REPEATABLE READ·SERIALIZABLE은 40001로 진 쪽이 실패한다.

LEVELS = {
    "read_committed": psycopg.IsolationLevel.READ_COMMITTED,
    "repeatable_read": psycopg.IsolationLevel.REPEATABLE_READ,
    "serializable": psycopg.IsolationLevel.SERIALIZABLE,
}
SERIALIZATION = "40001"


def wait_until_blocked(observer: Conn, pid: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        row = observer.execute(
            "select wait_event_type from pg_stat_activity where pid = %s", (pid,)
        ).fetchone()
        observer.commit()
        if row is not None and row[0] == "Lock":
            return
        time.sleep(0.01)
    raise AssertionError("두 번째 트랜잭션이 잠금을 기다리지 않았다")


def run_in_thread(conn: Conn, action: Action) -> tuple[threading.Thread, list[Outcome]]:
    result: list[Outcome] = [None]

    def target() -> None:
        try:
            with conn.transaction():
                action(conn)
        except psycopg.Error as err:
            result[0] = err

    thread = threading.Thread(target=target)
    thread.start()
    return thread, result


def final_state(mconn: Conn, original: uuid.UUID) -> tuple[object, ...]:
    row = mconn.execute(
        "select revoked_at is not null, superseded_at is not null,"
        " exists (select 1 from app.price_records c where c.supersedes_id = p.id)"
        " from app.price_records p where p.id = %s",
        (original,),
    ).fetchone()
    mconn.commit()
    assert row is not None
    return tuple(row)


@pytest.fixture(params=list(LEVELS))
def level_pair(request: pytest.FixtureRequest, api_connect: Connect) -> Iterator[tuple[Conn, Conn]]:
    first, second = api_connect(), api_connect()
    for conn in (first, second):
        conn.isolation_level = LEVELS[request.param]
    try:
        yield first, second
    finally:
        first.close()
        second.close()


def expect_loser(err: Outcome, isolation: psycopg.IsolationLevel | None, constraint: str) -> None:
    assert err is not None
    if isolation == psycopg.IsolationLevel.READ_COMMITTED:
        assert (err.sqlstate, err.diag.constraint_name) == (INTEGRITY, constraint), str(err)
    else:
        assert err.sqlstate == SERIALIZATION, str(err)


@pytest.mark.parametrize("first", ["correct", "revoke"])
def test_x4_blocked_second_transaction_loses(
    committed_world: tuple[World, Conn], level_pair: tuple[Conn, Conn], first: str
) -> None:
    world, mconn = committed_world
    holder, waiter = level_pair
    with mconn.transaction():
        original = insert_price(mconn, world)

    def do_revoke(conn: Conn) -> object:
        revoke(conn, world, original)
        return None

    def do_correct(conn: Conn) -> object:
        return insert_price(conn, world, supersedes_id=original)

    hold, wait = (do_correct, do_revoke) if first == "correct" else (do_revoke, do_correct)
    pid = waiter.info.backend_pid
    with holder.transaction():
        hold(holder)
        thread, result = run_in_thread(waiter, wait)
        wait_until_blocked(mconn, pid)
    thread.join(timeout=10)
    assert not thread.is_alive()

    if first == "correct":
        expect_loser(result[0], waiter.isolation_level, "price_records_revoke_not_superseded")
        assert final_state(mconn, original) == (False, True, True)
    else:
        expect_loser(result[0], waiter.isolation_level, "price_records_supersedes_not_revoked")
        assert final_state(mconn, original) == (True, False, False)


@pytest.mark.parametrize("first", ["correct", "revoke"])
def test_x4_stale_snapshot_cannot_override(
    committed_world: tuple[World, Conn], level_pair: tuple[Conn, Conn], first: str
) -> None:
    # codex S2 재현: 늦게 쓰는 쪽이 먼저 원본을 읽어 스냅샷을 잡고, 다른 쪽이 커밋한 뒤 쓴다.
    world, mconn = committed_world
    early, late = level_pair
    with mconn.transaction():
        original = insert_price(mconn, world)

    outcome: Outcome = None
    try:
        with late.transaction():
            late.execute("select revoked_at from app.price_records where id = %s", (original,))
            with early.transaction():
                if first == "correct":
                    insert_price(early, world, supersedes_id=original)
                else:
                    revoke(early, world, original)
            if first == "correct":
                revoke(late, world, original)
            else:
                insert_price(late, world, supersedes_id=original)
    except psycopg.Error as err:
        outcome = err

    if first == "correct":
        expect_loser(outcome, late.isolation_level, "price_records_revoke_not_superseded")
        assert final_state(mconn, original) == (False, True, True)
    else:
        expect_loser(outcome, late.isolation_level, "price_records_supersedes_not_revoked")
        assert final_state(mconn, original) == (True, False, False)
