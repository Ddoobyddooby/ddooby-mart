"""T18 참고 시세 수집·조회 (docs/api/contract.md 5.11절) — 실제 DB에서 확인.

외부 호출은 하지 않는다: 출처는 `MockSource`(스크립트)를 의존성으로 주입한다. 실제 API 로그인 역할로
접속하고 관리자 인증만 테스트 관리자로 바꾼다. 같은 DB를 쓰는 다른 테스트와 겹치지 않게 mock origin
행만 만들고 테스트 앞뒤로 지운다(실자료 live 행은 건드리지 않는다).
"""

import uuid
from collections.abc import Callable, Iterator, Sequence
from datetime import date, datetime
from typing import Any, LiteralString, cast

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import DictRow, dict_row
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser
from app.modules.reference import router as reference_router
from app.modules.reference.provider import MockSource, Observation, ReferenceFailure
from app.modules.reference.service import Registry
from tests.db.conftest import ApiLogin, Connect

ADMIN = "/api/v1/admin"
SYNC = f"{ADMIN}/sources/{{}}/sync"
LOGS = f"{ADMIN}/sources/sync-logs"
ITEMS = f"{ADMIN}/reference-items"
D1, D2 = date(2026, 12, 11), date(2026, 12, 18)  # 둘 다 금요일


def obs(
    key: str = "a", price: int = 1000, scope: str = "retail", day: date = D2, unit: str = "1kg"
) -> Observation:
    return Observation(key, f"[Mock] {key}", scope, scope, day, price, unit)


def purge(migration_connect: Connect) -> None:
    with migration_connect() as conn:
        conn.execute("delete from app.reference_prices where origin = 'mock'")
        conn.execute("delete from app.reference_items where origin = 'mock'")
        conn.execute("delete from app.source_sync_logs where origin = 'mock'")


@pytest.fixture(scope="session")
def ref_admin(migration_connect: Connect) -> Iterator[uuid.UUID]:
    user_id = uuid.uuid4()
    with migration_connect() as conn:
        conn.execute(
            "insert into auth.users (id, aud, role, email) values (%s, 'authenticated',"
            " 'authenticated', %s)",
            (user_id, f"t18-{user_id.hex[:12]}@example.invalid"),
        )
        conn.execute(
            "insert into app.admin_users (user_id, display_name) values (%s, '수집 담당')",
            (user_id,),
        )
    try:
        yield user_id
    finally:
        purge(migration_connect)
        with migration_connect() as conn:
            conn.execute("delete from app.admin_users where user_id = %s", (user_id,))
            conn.execute("delete from auth.users where id = %s", (user_id,))


@pytest.fixture(autouse=True)
def clean(migration_connect: Connect, ref_admin: uuid.UUID) -> Iterator[None]:
    purge(migration_connect)
    yield
    purge(migration_connect)


MakeClient = Callable[..., TestClient]


@pytest.fixture
def make_client(api_login: ApiLogin, ref_admin: uuid.UUID) -> Iterator[MakeClient]:
    clients: list[TestClient] = []

    def make(
        provider: str = "mock", sources: dict[str, MockSource] | None = None, **extra: str
    ) -> TestClient:
        settings = Settings.model_validate(
            {
                "database_url": SecretStr(api_login.url),
                "cors_allowed_origins": "",
                "reference_provider": provider,
                **extra,
            }
        )
        app = create_app(settings)
        app.dependency_overrides[require_admin] = lambda: AdminUser(ref_admin, "수집 담당")
        if sources is not None:
            registry = Registry("mock", sources)  # pyright: ignore[reportArgumentType]
            app.dependency_overrides[reference_router.get_registry] = lambda: registry
        client = TestClient(app)
        clients.append(client)
        return client

    yield make
    for c in clients:
        c.close()


def kamis(*steps: Sequence[Observation] | ReferenceFailure) -> dict[str, MockSource]:
    return {"KAMIS": MockSource("KAMIS", steps)}


def sync(client: TestClient, source: str = "kamis", **body: Any) -> dict[str, Any]:
    res = client.post(SYNC.format(source), json=body or None)
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def count(migration_connect: Connect, table: str, where: str = "true") -> int:
    with migration_connect() as conn:
        query = cast(LiteralString, f"select count(*) from app.{table} where {where}")
        row = conn.execute(query).fetchone()
    assert row is not None
    assert isinstance(row[0], int)
    return row[0]


# ───────────────────────────── 성공·멱등 ─────────────────────────────


def test_sync_saves_items_and_prices_and_lists_them_with_source_and_date(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    client = make_client()

    log = sync(client)

    assert (log["status"], log["origin"], log["source"]) == ("SUCCEEDED", "mock", "KAMIS")
    assert (log["item_count"], log["inserted_count"], log["unchanged_count"]) == (2, 2, 0)
    assert log["requested_by_name"] == "수집 담당" and log["error_code"] is None
    items = client.get(ITEMS).json()["items"]
    assert len(items) == 1 and items[0]["source"] == "KAMIS"
    assert items[0]["latest_observed_on"] == "2026-12-18" and "KAMIS" in items[0]["attribution"]
    prices = client.get(f"{ITEMS}/{items[0]['id']}/prices").json()["items"]
    assert {(p["scope_code"], p["price"], p["observed_on"]) for p in prices} == {
        ("retail", "60000", "2026-12-18"),
        ("wholesale", "52000", "2026-12-18"),
    }
    assert all(p["unit"] == "20kg" and "지역 마트" in p["notice"] for p in prices)
    assert count(migration_connect, "reference_prices") == 2


def test_rerun_does_not_duplicate_and_changed_value_updates_in_place(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    client = make_client(
        sources=kamis([obs()], [obs()], [obs(price=1100)], [obs(price=1100, day=D1)])
    )
    first = sync(client)
    with migration_connect() as conn:
        collected = conn.execute("select collected_at from app.reference_prices").fetchone()

    second = sync(client)
    with migration_connect() as conn:
        again = conn.execute("select collected_at from app.reference_prices").fetchone()
    third = sync(client)
    fourth = sync(client)

    assert first["inserted_count"] == 1
    assert (second["inserted_count"], second["updated_count"], second["unchanged_count"]) == (
        0,
        0,
        1,
    )
    assert collected == again  # 값이 같으면 행을 건드리지 않는다
    assert (third["updated_count"], third["unchanged_count"]) == (1, 0)
    assert fourth["inserted_count"] == 1  # 다른 기준일은 새 행(이력)
    assert count(migration_connect, "reference_prices") == 2
    assert count(migration_connect, "reference_items") == 1


# ───────────────────────────── 장애 ─────────────────────────────


def test_external_failure_keeps_stored_values_and_records_safe_code(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    client = make_client(sources=kamis([obs()], ReferenceFailure("timeout")))
    sync(client)

    log = sync(client)

    assert (log["status"], log["error_code"]) == ("FAILED", "timeout")
    assert log["item_count"] is None and log["observed_on"] is None
    assert count(migration_connect, "reference_prices") == 1
    item = client.get(ITEMS).json()["items"][0]
    assert item["latest_observed_on"] == "2026-12-18"  # 마지막 성공 기준일 그대로
    logs = client.get(LOGS).json()["items"]
    assert [lg["status"] for lg in logs] == ["FAILED", "SUCCEEDED"]


def test_empty_state_before_any_success(make_client: MakeClient) -> None:
    client = make_client(sources=kamis(ReferenceFailure("empty_response")))

    log = sync(client)

    assert log["status"] == "FAILED"
    assert client.get(ITEMS).json() == {"items": [], "next_cursor": None}


def test_save_failure_rolls_back_the_whole_sync(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    # 두 번째 행이 DB 제약(price > 0)을 어긴다. 첫 행(품목 포함)도 남지 않아야 한다
    client = make_client(sources=kamis([obs("a"), obs("b", price=0)]))

    log = sync(client)

    assert (log["status"], log["error_code"]) == ("FAILED", "save_failed")
    assert count(migration_connect, "reference_prices") == 0
    assert count(migration_connect, "reference_items") == 0


def test_save_failure_keeps_previous_values(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    client = make_client(sources=kamis([obs("a")], [obs("a", price=2000), obs("b", price=0)]))
    sync(client)

    log = sync(client)

    assert log["error_code"] == "save_failed"
    with migration_connect() as conn:
        price = conn.execute("select price from app.reference_prices").fetchall()
    assert price == [(1000,)]


# ───────────────────────────── 동시 실행·만료 ─────────────────────────────


def test_late_finish_after_expiry_does_not_overwrite_prices(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    # 외부 호출이 끝나기 전에 다른 수집이 이 기록을 FAILED expired로 바꾼 상황(10분 만료 경합).
    # 늦게 끝난 저장은 전부 롤백되고, 만료 판정과 기존 값이 그대로 남아야 한다
    class ExpiredMeanwhile(MockSource):
        def fetch(self, params: Any) -> list[Observation]:
            with migration_connect() as conn:
                conn.execute(
                    "update app.source_sync_logs set status = 'FAILED', error_code = 'expired',"
                    " finished_at = now() where origin = 'mock' and status = 'RUNNING'"
                )
            return super().fetch(params)

    sync(make_client(sources=kamis([obs("a", price=1000)])))
    late = ExpiredMeanwhile("KAMIS", [[obs("a", price=2000), obs("b", price=3000)]])

    log = sync(make_client(sources={"KAMIS": late}))

    assert (log["status"], log["error_code"]) == ("FAILED", "expired")
    with migration_connect() as conn:
        prices = conn.execute("select price from app.reference_prices").fetchall()
    assert prices == [(1000,)]  # 갱신·새 품목 모두 롤백
    assert count(migration_connect, "reference_items") == 1


def running_log(
    migration_connect: Connect, ref_admin: uuid.UUID, age: str = "0 seconds"
) -> uuid.UUID:
    with migration_connect() as conn:
        row = conn.execute(
            "insert into app.source_sync_logs (source_type, origin, requested_by, started_at)"
            " select 'KAMIS', 'mock', id, now() - %s::interval from app.admin_users"
            " where user_id = %s returning id",
            (age, ref_admin),
        ).fetchone()
    assert row is not None
    log_id = row[0]
    assert isinstance(log_id, uuid.UUID)
    return log_id


def test_second_sync_while_running_is_409_and_does_not_call_the_source(
    make_client: MakeClient, migration_connect: Connect, ref_admin: uuid.UUID
) -> None:
    running_log(migration_connect, ref_admin)
    sources = kamis([obs()])
    client = make_client(sources=sources)

    res = client.post(SYNC.format("kamis"))

    assert res.status_code == 409
    assert res.json()["error"]["details"][0]["type"] == "sync_in_progress"
    assert sources["KAMIS"].calls == []
    assert count(migration_connect, "reference_prices") == 0


def test_other_source_is_not_blocked_by_a_running_one(
    make_client: MakeClient, migration_connect: Connect, ref_admin: uuid.UUID
) -> None:
    running_log(migration_connect, ref_admin)
    client = make_client()

    log = sync(client, "kca", inspect_day="2026-12-18", good_id="1")

    assert log["status"] == "SUCCEEDED" and log["source"] == "KCA"


def test_stale_running_log_expires_and_new_sync_proceeds(
    make_client: MakeClient, migration_connect: Connect, ref_admin: uuid.UUID
) -> None:
    old = running_log(migration_connect, ref_admin, "11 minutes")
    client = make_client(sources=kamis([obs()]))

    log = sync(client)

    assert log["status"] == "SUCCEEDED"
    with migration_connect() as conn:
        row = conn.execute(
            "select status, error_code from app.source_sync_logs where id = %s", (old,)
        ).fetchone()
    assert row == ("FAILED", "expired")


def test_concurrent_syncs_serialize_per_source(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    import threading

    gate = threading.Event()

    class Slow(MockSource):
        def fetch(self, params: Any) -> list[Observation]:
            gate.wait(5)
            return super().fetch(params)

    slow = Slow("KAMIS", [[obs()]])
    first_client = make_client(sources={"KAMIS": slow})
    second_client = make_client(sources=kamis([obs()]))
    result: dict[str, Any] = {}

    def first() -> None:
        result["first"] = first_client.post(SYNC.format("kamis"))

    thread = threading.Thread(target=first)
    thread.start()
    try:
        for _ in range(100):  # 첫 수집이 RUNNING 기록을 남길 때까지
            if count(migration_connect, "source_sync_logs", "status = 'RUNNING'") == 1:
                break
            threading.Event().wait(0.05)
        blocked = second_client.post(SYNC.format("kamis"))
    finally:
        gate.set()
        thread.join(10)

    assert blocked.status_code == 409
    assert result["first"].status_code == 200 and result["first"].json()["status"] == "SUCCEEDED"
    assert count(migration_connect, "reference_prices") == 1


# ───────────────────────────── 설정·권한 ─────────────────────────────


def test_disabled_provider_is_503_and_creates_no_log(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    client = make_client(provider="disabled")

    res = client.post(SYNC.format("kamis"))

    assert res.status_code == 503 and res.json()["error"]["code"] == "REFERENCE_UNAVAILABLE"
    assert count(migration_connect, "source_sync_logs", "origin = 'mock'") == 0


def test_mock_data_is_invisible_unless_provider_is_mock(make_client: MakeClient) -> None:
    sync(make_client())  # mock으로 저장

    live_view = make_client(provider="disabled")
    item_id = make_client().get(ITEMS).json()["items"][0]["id"]

    assert live_view.get(ITEMS).json()["items"] == []
    assert live_view.get(f"{ITEMS}/{item_id}/prices").status_code == 404


def test_unknown_item_is_404_and_bad_cursor_is_400(make_client: MakeClient) -> None:
    client = make_client()

    assert client.get(f"{ITEMS}/{uuid.uuid4()}/prices").status_code == 404
    assert client.get(ITEMS, params={"cursor": "x"}).status_code == 400
    assert client.get(LOGS, params={"cursor": "x"}).status_code == 400


# ───────────────────────────── 조회 ─────────────────────────────


def test_listings_paginate_in_stable_order(make_client: MakeClient) -> None:
    client = make_client(sources=kamis([obs(day=D1)], [obs(day=D2)], [obs(day=D2), obs("b")]))
    for _ in range(3):
        sync(client)

    first = client.get(LOGS, params={"limit": 2}).json()
    second = client.get(LOGS, params={"limit": 2, "cursor": first["next_cursor"]}).json()
    only_kca = client.get(LOGS, params={"source": "kca"}).json()
    item_id = client.get(ITEMS, params={"q": "[Mock] a"}).json()["items"][0]["id"]
    p1 = client.get(f"{ITEMS}/{item_id}/prices", params={"limit": 1}).json()
    p2 = client.get(
        f"{ITEMS}/{item_id}/prices", params={"limit": 1, "cursor": p1["next_cursor"]}
    ).json()

    assert len(first["items"]) == 2 and len(second["items"]) == 1 and second["next_cursor"] is None
    assert len({lg["id"] for lg in first["items"] + second["items"]}) == 3
    assert only_kca["items"] == []
    assert [p1["items"][0]["observed_on"], p2["items"][0]["observed_on"]] == [
        "2026-12-18",
        "2026-12-11",
    ]
    assert p2["next_cursor"] is None
    assert client.get(f"{ITEMS}/{item_id}/prices", params={"cursor": "x"}).status_code == 400


def test_item_search_escapes_like_wildcards(make_client: MakeClient) -> None:
    client = make_client(sources=kamis([obs("a")]))
    sync(client)

    assert client.get(ITEMS, params={"q": "%"}).json()["items"] == []
    assert client.get(ITEMS, params={"q": "_"}).json()["items"] == []
    assert len(client.get(ITEMS, params={"q": "mock"}).json()["items"]) == 1


# ───────────────────────────── 분리·제약(BR-010) ─────────────────────────────


def test_reference_tables_have_no_link_to_regional_price_tables(
    migration_connect: Connect,
) -> None:
    with migration_connect() as conn:
        rows = conn.execute(
            "select conrelid::regclass::text, confrelid::regclass::text from pg_constraint"
            " where contype = 'f' and connamespace = 'app'::regnamespace"
            " and (conrelid::regclass::text ~ '(reference_|source_sync_logs)'"
            "      or confrelid::regclass::text ~ '(reference_)')"
        ).fetchall()
    allowed = {
        ("app.reference_prices", "app.reference_items"),
        ("app.reference_prices", "app.source_sync_logs"),
        ("app.source_sync_logs", "app.admin_users"),
    }
    assert {(str(a), str(b)) for a, b in rows} == allowed


def test_sync_never_writes_regional_price_data(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    tables = ("price_records", "price_sources", "stores", "store_products", "products")
    before = [count(migration_connect, t) for t in tables]
    client = make_client()

    sync(client)
    sync(client, "kca", inspect_day="2026-12-18", good_id="9")

    assert [count(migration_connect, t) for t in tables] == before


def test_api_role_cannot_delete_or_rewrite_finished_logs(
    make_client: MakeClient, api_login: ApiLogin
) -> None:
    sync(make_client())
    with psycopg.Connection[DictRow].connect(
        api_login.url, autocommit=True, row_factory=dict_row
    ) as conn:
        for statement in (
            "delete from app.reference_prices",
            "delete from app.reference_items",
            "delete from app.source_sync_logs",
            "truncate app.reference_prices",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)  # pyright: ignore[reportArgumentType]
        with pytest.raises(psycopg.errors.IntegrityError) as info:
            conn.execute("update app.source_sync_logs set error_code = 'x_y' where origin = 'mock'")
        assert info.value.diag.constraint_name == "source_sync_logs_finished_fixed"


@pytest.mark.parametrize(
    "values",
    [
        "price = 0",
        "price = 100000001",
        "scope_code = 'Bad Scope'",
        "unit = ''",
        "on_discount = false, discount_start = observed_on",
        "on_discount = true, discount_start = observed_on + 2, discount_end = observed_on",
    ],
)
def test_price_constraints_hold_for_the_owner_too(
    make_client: MakeClient, migration_connect: Connect, values: str
) -> None:
    sync(make_client())
    with migration_connect() as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(cast(LiteralString, f"update app.reference_prices set {values}"))


def test_item_and_price_must_share_source_and_origin(
    make_client: MakeClient, migration_connect: Connect
) -> None:
    sync(make_client())
    with migration_connect() as conn, pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("update app.reference_prices set source = 'KCA'")


def test_sync_log_state_consistency(migration_connect: Connect, ref_admin: uuid.UUID) -> None:
    with migration_connect() as conn:
        admin = conn.execute("select id from app.admin_users where user_id = %s", (ref_admin,))
        admin_id = admin.fetchone()
    assert admin_id is not None
    bad = [
        "status = 'SUCCEEDED'",  # 건수 없음
        "status = 'FAILED'",  # 오류 코드 없음
        "finished_at = now()",  # RUNNING인데 끝난 시각
        "status = 'FAILED', error_code = 'Bad Code', finished_at = now()",
        "status = 'SUCCEEDED', item_count = 2, inserted_count = 1, updated_count = 0,"
        " unchanged_count = 0, finished_at = now()",  # 합계 불일치
    ]
    for change in bad:
        with migration_connect() as conn, pytest.raises(psycopg.errors.CheckViolation):
            log = conn.execute(
                "insert into app.source_sync_logs (source_type, origin, requested_by)"
                " values ('KAMIS', 'mock', %s) returning id",
                (admin_id[0],),
            ).fetchone()
            assert log is not None
            conn.execute(
                cast(LiteralString, f"update app.source_sync_logs set {change} where id = %s"),
                (log[0],),
            )
    assert isinstance(datetime.now(), datetime)


# ───────────────────────────── 수집 상태 (T19, 5.15) ─────────────────────────────

STATUS = f"{ADMIN}/sources/status"


def status(client: TestClient) -> dict[str, dict[str, Any]]:
    res = client.get(STATUS)
    assert res.status_code == 200, res.text
    items: list[dict[str, Any]] = res.json()["items"]
    assert [i["source"] for i in items] == ["KAMIS", "KCA"]  # 항상 2건
    return {i["source"]: i for i in items}


def test_status_without_any_log(make_client: MakeClient) -> None:
    got = status(make_client())
    for source in ("KAMIS", "KCA"):
        assert got[source]["enabled"] is True  # mock: 두 출처 모두
        assert got[source]["last_success"] is None and got[source]["last_attempt"] is None
    assert "KAMIS" in got["KAMIS"]["attribution"] and "참가격" in got["KCA"]["attribution"]


def test_status_keeps_last_success_after_a_failure(make_client: MakeClient) -> None:
    client = make_client(sources=kamis([obs()], ReferenceFailure("timeout")))
    ok = sync(client)
    failed = sync(client)

    got = status(client)

    assert got["KAMIS"]["last_success"] == ok
    assert got["KAMIS"]["last_attempt"] == failed
    assert (failed["status"], failed["error_code"]) == ("FAILED", "timeout")
    assert got["KCA"]["enabled"] is False  # 주입한 출처 목록에 없다
    assert got["KCA"]["last_attempt"] is None


def test_status_reads_only_the_current_origin(make_client: MakeClient) -> None:
    mock_log = sync(make_client())  # mock 성공
    for provider in ("live", "disabled"):
        got = status(make_client(provider=provider))
        for source in ("KAMIS", "KCA"):
            assert got[source]["enabled"] is False  # 키 없음·꺼짐
            for key in ("last_success", "last_attempt"):
                log = got[source][key]
                assert log is None or (log["origin"] == "live" and log["id"] != mock_log["id"])


def test_status_enabled_follows_keys_per_source(make_client: MakeClient) -> None:
    secret = "t19-kca-key-not-real"
    got = status(make_client(provider="live", kca_api_key=secret))
    assert (got["KAMIS"]["enabled"], got["KCA"]["enabled"]) == (False, True)
    res = make_client(provider="live", kca_api_key=secret).get(STATUS)
    assert secret not in res.text  # 키는 싣지 않는다
    only_key = status(make_client(provider="live", kamis_api_key="k"))
    assert only_key["KAMIS"]["enabled"] is False  # KAMIS는 키와 id가 모두 있어야 한다


def test_status_does_not_expire_a_stale_running_log(
    make_client: MakeClient, migration_connect: Connect, ref_admin: uuid.UUID
) -> None:
    """수집 요청이라면 만료(FAILED expired)로 바꿀 10분 넘은 RUNNING도 조회는 그대로 둔다."""
    stale = running_log(migration_connect, ref_admin, "11 minutes")

    got = status(make_client())

    assert got["KAMIS"]["last_attempt"]["id"] == str(stale)
    assert got["KAMIS"]["last_attempt"]["status"] == "RUNNING"
    assert got["KAMIS"]["last_success"] is None
    with migration_connect() as conn:
        row = conn.execute(
            "select status, finished_at from app.source_sync_logs where id = %s", (stale,)
        ).fetchone()
    assert row == ("RUNNING", None)  # 조회는 쓰지 않는다
