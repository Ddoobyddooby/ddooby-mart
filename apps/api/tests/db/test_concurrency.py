"""동시성 (X1~X4). API 실행 역할 연결 2개가 Barrier로 동시에 커밋을 시도한다.

롤백 픽스처로는 볼 수 없어서 커밋한다. 만든 행은 고유 마트·상품에만 붙이고
끝에 migration 역할로 지운다.
각 시도는 쓰기 직후 잠깐 기다렸다 커밋해서 두 트랜잭션이 실제로 겹치게 한다.
"""

import threading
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
        if revoke_outcome is None:
            assert err.diag.constraint_name == "price_records_supersedes_not_revoked"
            assert row == (True, False)
            winners.add("revoke")
        else:
            assert err.diag.constraint_name == "price_records_revoke_not_superseded"
            assert row == (False, True)
            winners.add("correct")
    # 어느 쪽이 이기든 결과는 둘 중 하나뿐이다. 이긴 쪽 분포는 기록용.
    assert winners <= {"revoke", "correct"}
