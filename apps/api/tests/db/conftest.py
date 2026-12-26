"""DB 스키마 테스트 공통 픽스처.

규칙(docs/DEVELOPMENT.md):
* TEST_DATABASE_URL(migration 역할, 로컬은 postgres)이 없으면 이 디렉터리를 건너뛴다.
  값이 있으면 반드시 실행하고 접속 실패는 실패다.
* API 실행 역할 검증은 실제 로그인으로 한다. 세션 시작 때 migration 역할로 임의 이름·임의
  비밀번호의 로그인 역할을 만들어 app_api를 부여하고, 끝나면 지운다.
  비밀번호는 어디에도 남기지 않는다.
* 테스트 데이터는 트랜잭션 롤백으로 남기지 않는다. 커밋이 필요한 동시성 테스트만 고유 행을
  만들고 끝에 migration 역할로 지운다.
"""

import os
import secrets
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.db.schema import API_GROUP_ROLE
from tests.db.helpers import World, build_world

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

_HERE = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if TEST_DATABASE_URL:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL 없음: DB 스키마 테스트 건너뜀")
    for item in items:
        if item.path.is_relative_to(_HERE):
            item.add_marker(skip)


Connect = Callable[[], psycopg.Connection[tuple[object, ...]]]


def _migration_url() -> str:
    assert TEST_DATABASE_URL
    return TEST_DATABASE_URL


@dataclass(frozen=True)
class ApiLogin:
    role: str
    url: str


@pytest.fixture(scope="session")
def migration_connect() -> Connect:
    def connect() -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(_migration_url(), connect_timeout=5)

    return connect


@pytest.fixture(scope="session")
def api_login(migration_connect: Connect) -> Iterator[ApiLogin]:
    role = f"ddooby_api_test_{secrets.token_hex(6)}"
    password = secrets.token_urlsafe(24)
    with migration_connect() as conn:
        conn.execute(
            sql.SQL("create role {} login inherit password {}").format(
                sql.Identifier(role), sql.Literal(password)
            )
        )
        conn.execute(
            sql.SQL("grant {} to {}").format(sql.Identifier(API_GROUP_ROLE), sql.Identifier(role))
        )
    params = conninfo_to_dict(_migration_url())
    params.update(user=role, password=password)
    try:
        yield ApiLogin(role=role, url=make_conninfo(**params))  # pyright: ignore[reportArgumentType]
    finally:
        with migration_connect() as conn:
            conn.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(role)))


@pytest.fixture(scope="session")
def api_connect(api_login: ApiLogin) -> Connect:
    def connect() -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(api_login.url, connect_timeout=5)

    return connect


@pytest.fixture
def clean_stats(migration_connect: Connect) -> None:
    """가격 조회 테이블에서 앞 테스트가 남긴 죽은 쪽과 통계를 치운다(속도 테스트용).

    롤백된 행의 쪽만 남은 테이블이 ANALYZE되면(autovacuum) reltuples=0, relpages>0이 되어 새로 넣은
    행도 1행으로 추정하고 느린 중첩 루프를 고른다(PR #56 CI에서 8초). VACUUM은 빈 쪽을 잘라 낸다.
    테스트 연결이 트랜잭션을 열기 전에 끝나야 하므로 인자가 아니라 `usefixtures`로 쓴다.
    """
    with migration_connect() as conn:
        conn.autocommit = True
        # autovacuum 등이 잠깐 잡고 있으면 VACUUM이 빈 쪽을 못 자른다(PR #60 CI). 몇 번 더 한다
        left: list[tuple[object, ...]] = []
        for attempt in range(5):
            if attempt:
                time.sleep(1)
            conn.execute(
                "vacuum (analyze) app.regions, app.stores, app.categories, app.product_groups,"
                " app.products, app.store_products, app.price_sources, app.promotions,"
                " app.price_records"
            )
            left = conn.execute(
                "select relname from pg_class where relnamespace = 'app'::regnamespace"
                " and relkind = 'r' and reltuples = 0 and relpages > 0 and relname = any(%s)",
                (["products", "store_products", "price_records", "stores"],),
            ).fetchall()
            if not left:
                break
    # 계속 잡혀 있으면 빈 쪽이 남는다. 속도 실패로 보이기 전에 알린다
    if os.environ.get("CI") == "true":  # 시간 상한도 CI에서만 강제한다(helpers.check_speed)
        assert not left, f"다른 DB 세션 때문에 죽은 쪽이 남았다(혼자 다시 실행): {left}"


@pytest.fixture
def mdb(migration_connect: Connect) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """migration 역할 연결. 테스트 끝에 롤백한다."""
    with migration_connect() as conn, conn.transaction(force_rollback=True):
        yield conn


@pytest.fixture
def adb(api_connect: Connect) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """API 실행 역할(실제 로그인) 연결. 테스트 끝에 롤백한다."""
    with api_connect() as conn, conn.transaction(force_rollback=True):
        yield conn


@pytest.fixture(scope="session")
def committed_admin(migration_connect: Connect) -> Iterator[uuid.UUID]:
    """auth.users + admin_users 1건을 커밋해 둔다. API 역할은 관리자 매핑을 쓸 수 없어서다."""
    user_id = uuid.uuid4()
    with migration_connect() as conn:
        conn.execute(
            "insert into auth.users (id, aud, role, email) values (%s, 'authenticated',"
            " 'authenticated', %s)",
            (user_id, f"t04-{user_id.hex[:12]}@example.invalid"),
        )
        row = conn.execute(
            "insert into app.admin_users (user_id) values (%s) returning id", (user_id,)
        ).fetchone()
    assert row
    admin_id = row[0]
    assert isinstance(admin_id, uuid.UUID)
    try:
        yield admin_id
    finally:
        with migration_connect() as conn:
            conn.execute("delete from app.admin_users where id = %s", (admin_id,))
            conn.execute("delete from auth.users where id = %s", (user_id,))


@pytest.fixture(params=["migration", "api"])
def db(
    request: pytest.FixtureRequest, committed_admin: uuid.UUID
) -> psycopg.Connection[tuple[object, ...]]:
    """무결성 케이스를 migration 역할과 API 실행 역할 양쪽에서 같은 결과로 확인한다."""
    name = "mdb" if request.param == "migration" else "adb"
    conn: psycopg.Connection[tuple[object, ...]] = request.getfixturevalue(name)
    return conn


@pytest.fixture
def world(db: psycopg.Connection[tuple[object, ...]], committed_admin: uuid.UUID) -> World:
    return build_world(db, committed_admin)


@pytest.fixture
def mworld(mdb: psycopg.Connection[tuple[object, ...]], committed_admin: uuid.UUID) -> World:
    """migration 역할 전용 테스트의 기준 행."""
    return build_world(mdb, committed_admin)


@pytest.fixture
def aworld(adb: psycopg.Connection[tuple[object, ...]], committed_admin: uuid.UUID) -> World:
    """API 실행 역할 전용 테스트의 기준 행."""
    return build_world(adb, committed_admin)
