"""참고 시세 수집 흐름·설정·요청 검사 (T18, docs/api/contract.md 5.11절).

DB 없이 서비스 순서를 확인한다: 저장소는 메모리 대역(upsert 의미만 같게)이라 롤백·제약·동시성은
검증하지 못한다 — 그쪽은 tests/db/test_reference_api.py(실제 DB)가 맡는다.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.errors import AppError
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser
from app.modules.reference import router as reference_router
from app.modules.reference import service
from app.modules.reference.provider import (
    FetchParams,
    MockSource,
    Observation,
    ReferenceFailure,
)
from app.modules.reference.schemas import SyncRequest
from tests.conftest import UNREACHABLE_DATABASE_URL, make_settings

DAY = date(2026, 12, 18)
ADMIN = AdminUser(uuid.uuid4(), "수집 담당")


def obs(key: str = "a", price: int = 1000, scope: str = "retail", day: date = DAY) -> Observation:
    return Observation(key, f"품목 {key}", scope, scope, day, price, "1kg")


@dataclass
class Store:
    """upsert 의미(같은 키 1행, 같은 값이면 무변경)만 같은 메모리 저장소."""

    logs: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict[uuid.UUID, dict[str, Any]])
    prices: dict[tuple[str, str, str, date], int] = field(
        default_factory=dict[tuple[str, str, str, date], int]
    )
    fail_save: Exception | None = None
    superseded: bool = False  # finish_ok가 0행(기록이 이미 만료됨)
    calls: list[str] = field(default_factory=list[str])


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    s = Store()
    repo = service.repository

    def insert_log(conn: Any, source: str, origin: str, by: uuid.UUID) -> uuid.UUID:
        s.calls.append("insert_log")
        log_id = uuid.uuid4()
        s.logs[log_id] = {
            "id": log_id,
            "source": source,
            "origin": origin,
            "status": "RUNNING",
            "observed_on": None,
            "item_count": None,
            "inserted_count": None,
            "updated_count": None,
            "unchanged_count": None,
            "error_code": None,
            "requested_by_name": "수집 담당",
            "started_at": datetime.now(UTC),
            "finished_at": None,
        }
        return log_id

    def upsert_item(conn: Any, source: str, origin: str, o: Observation) -> uuid.UUID:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"{source}/{origin}/{o.item_key}")

    def upsert_price(
        conn: Any, item_id: uuid.UUID, source: str, origin: str, o: Observation, log_id: uuid.UUID
    ) -> str:
        if s.fail_save is not None:
            raise s.fail_save
        key = (origin, str(item_id), o.scope_code, o.observed_on)
        old = s.prices.get(key)
        s.prices[key] = o.price
        return "inserted" if old is None else "unchanged" if old == o.price else "updated"

    def finish_ok(
        conn: Any, log_id: uuid.UUID, on: date, total: int, inserted: int, updated: int
    ) -> bool:
        if s.superseded:
            s.logs[log_id].update(status="FAILED", error_code="expired")
            return False
        s.logs[log_id].update(
            status="SUCCEEDED",
            observed_on=on,
            item_count=total,
            inserted_count=inserted,
            updated_count=updated,
            unchanged_count=total - inserted - updated,
            finished_at=datetime.now(UTC),
        )
        return True

    def finish_failed(conn: Any, log_id: uuid.UUID, code: str) -> None:
        s.calls.append("finish_failed")
        s.logs[log_id].update(status="FAILED", error_code=code, finished_at=datetime.now(UTC))

    def expire_stale(*args: object) -> None:
        return None

    def get_log(conn: Any, log_id: uuid.UUID) -> dict[str, Any]:
        return s.logs[log_id]

    def admin_id(conn: Any, admin: AdminUser) -> uuid.UUID:
        return uuid.uuid4()

    monkeypatch.setattr(repo, "expire_stale", expire_stale)
    monkeypatch.setattr(repo, "insert_log", insert_log)
    monkeypatch.setattr(repo, "upsert_item", upsert_item)
    monkeypatch.setattr(repo, "upsert_price", upsert_price)
    monkeypatch.setattr(repo, "finish_ok", finish_ok)
    monkeypatch.setattr(repo, "finish_failed", finish_failed)
    monkeypatch.setattr(repo, "get_log", get_log)
    monkeypatch.setattr(service, "admin_id", admin_id)
    return s


class FakeConn:
    def transaction(self) -> Any:
        return nullcontext()


def connect() -> Any:
    return nullcontext(FakeConn())


def run(
    source: str, adapter: MockSource | None, body: SyncRequest | None = None, origin: str = "mock"
) -> dict[str, Any]:
    sources = {} if adapter is None else {adapter.source: adapter}
    registry = service.Registry(origin, sources)  # pyright: ignore[reportArgumentType]
    row = service.sync(
        connect,  # pyright: ignore[reportArgumentType]
        registry,
        ADMIN,
        service.SOURCES[source],
        body or SyncRequest(),
    )
    return dict(row)


# ───────────────────────────── 수집 흐름 ─────────────────────────────


def test_success_saves_prices_and_records_counts_and_latest_date(store: Store) -> None:
    mock = MockSource("KAMIS", [[obs("a"), obs("b", 2000), obs("a", 900, "wholesale")]])

    log = run("kamis", mock)

    assert log["status"] == "SUCCEEDED" and log["error_code"] is None
    assert (log["item_count"], log["inserted_count"], log["updated_count"]) == (3, 3, 0)
    assert log["unchanged_count"] == 0 and log["observed_on"] == DAY
    assert len(store.prices) == 3


def test_rerun_is_idempotent_and_changed_value_counts_as_update(store: Store) -> None:
    same = [obs("a"), obs("b", 2000)]
    mock = MockSource("KAMIS", [same, same, [obs("a", 1100), obs("b", 2000)]])

    first, second, third = run("kamis", mock), run("kamis", mock), run("kamis", mock)

    assert (first["inserted_count"], first["unchanged_count"]) == (2, 0)
    assert (second["inserted_count"], second["updated_count"], second["unchanged_count"]) == (
        0,
        0,
        2,
    )
    assert (third["updated_count"], third["unchanged_count"]) == (1, 1)
    assert len(store.prices) == 2  # 재수집해도 행이 늘지 않는다


def test_external_failure_keeps_stored_values_and_logs_safe_code(store: Store) -> None:
    mock = MockSource("KAMIS", [[obs("a")], ReferenceFailure("timeout")])
    run("kamis", mock)
    before = dict(store.prices)

    log = run("kamis", mock)

    assert (log["status"], log["error_code"]) == ("FAILED", "timeout")
    assert log["item_count"] is None and log["observed_on"] is None
    assert store.prices == before  # 기존 기준일 값 유지
    assert len(mock.calls) == 2  # 호출당 1회, 자동 재시도 없음


@pytest.mark.parametrize("code", ["auth_error", "rate_limit", "invalid_response", "empty_response"])
def test_each_failure_code_is_recorded_without_touching_prices(store: Store, code: str) -> None:
    mock = MockSource("KCA", [ReferenceFailure(code)])  # pyright: ignore[reportArgumentType]

    log = run("kca", mock, SyncRequest(inspect_day=DAY, good_id="1"))

    assert (log["status"], log["error_code"]) == ("FAILED", code) and store.prices == {}


def test_adapter_crash_is_recorded_not_left_running_and_not_logged_verbatim(
    store: Store, caplog: pytest.LogCaptureFixture
) -> None:
    class Boom:
        source = "KAMIS"

        def fetch(self, params: FetchParams) -> list[Observation]:
            raise RuntimeError("https://x/?p_cert_key=SECRET")

    caplog.set_level(logging.DEBUG)
    registry = service.Registry("mock", {"KAMIS": Boom()})  # pyright: ignore[reportArgumentType]
    log = service.sync(connect, registry, ADMIN, "KAMIS", SyncRequest())  # pyright: ignore[reportArgumentType]

    assert (log["status"], log["error_code"]) == ("FAILED", "upstream_error")
    assert "SECRET" not in caplog.text and "RuntimeError" in caplog.text


def test_save_failure_marks_log_failed_with_save_failed(store: Store) -> None:
    store.fail_save = psycopg.errors.CheckViolation("price")

    log = run("kamis", MockSource("KAMIS", [[obs("a")]]))

    assert (log["status"], log["error_code"]) == ("FAILED", "save_failed")


def test_expired_log_keeps_expired_verdict_and_is_not_overwritten(store: Store) -> None:
    # 저장 트랜잭션이 끝나기 전에 다른 수집이 이 기록을 FAILED expired로 바꿨다(10분 만료).
    # 저장은 롤백(실제 롤백은 tests/db가 확인)하고, save_failed로 덮어쓰지 않는다
    store.superseded = True

    log = run("kamis", MockSource("KAMIS", [[obs("a")]]))

    assert (log["status"], log["error_code"]) == ("FAILED", "expired")
    assert "finish_failed" not in store.calls


def test_db_unavailable_during_save_propagates(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:

    def broken(conn: Any, *a: Any) -> None:
        raise AppError(503, "DATABASE_UNAVAILABLE", "x")

    monkeypatch.setattr(service.repository, "upsert_item", broken)
    with pytest.raises(AppError) as info:
        run("kamis", MockSource("KAMIS", [[obs("a")]]))
    assert info.value.status_code == 503


def test_disabled_or_missing_source_is_503_before_any_state_change(store: Store) -> None:
    for adapter in (None, MockSource("KCA")):  # KAMIS 요청에 KAMIS adapter가 없다
        with pytest.raises(AppError) as info:
            run("kamis", adapter)
        assert (info.value.status_code, info.value.code) == (503, "REFERENCE_UNAVAILABLE")
    assert store.logs == {} and "insert_log" not in store.calls


def test_invalid_request_is_422_before_any_state_change(store: Store) -> None:
    mock = MockSource("KCA")

    with pytest.raises(AppError) as info:
        run("kca", mock, SyncRequest(inspect_day=date(2026, 12, 17), good_id="1"))

    assert info.value.status_code == 422 and mock.calls == [] and store.logs == {}


# ───────────────────────────── 요청 검사 ─────────────────────────────


@pytest.mark.parametrize(
    ("source", "body", "field_name"),
    [
        ("KAMIS", SyncRequest(good_id="1"), "good_id"),
        ("KAMIS", SyncRequest(inspect_day=DAY), "inspect_day"),
        ("KCA", SyncRequest(good_id="1"), "inspect_day"),
        ("KCA", SyncRequest(inspect_day=date(2026, 12, 17), good_id="1"), "inspect_day"),
        ("KCA", SyncRequest(inspect_day=date(2099, 12, 25), good_id="1"), "inspect_day"),
        ("KCA", SyncRequest(inspect_day=DAY), "entp_id"),
    ],
)
def test_check_params_rejects(source: Any, body: SyncRequest, field_name: str) -> None:
    with pytest.raises(AppError) as info:
        service.check_params(source, body)

    assert info.value.status_code == 422 and info.value.details[0].loc == ["body", field_name]


def test_check_params_accepts_valid_requests() -> None:
    assert service.check_params("KAMIS", SyncRequest()) == FetchParams()
    assert service.check_params("KCA", SyncRequest(inspect_day=DAY, entp_id="9")) == FetchParams(
        DAY, "9", None
    )


# ───────────────────────────── 설정 → 출처 ─────────────────────────────


def registry_for(**overrides: Any) -> service.Registry:
    return reference_router.get_registry(make_settings(**overrides))


def test_disabled_is_the_default_and_has_no_sources() -> None:
    reg = registry_for()

    assert reg.sources == {} and reg.origin == "live"


def test_mock_provider_enables_both_sources_as_mock_origin() -> None:
    reg = registry_for(reference_provider="mock")

    assert set(reg.sources) == {"KAMIS", "KCA"} and reg.origin == "mock"
    assert all(isinstance(s, MockSource) for s in reg.sources.values())


def test_live_without_keys_never_falls_back_to_mock() -> None:
    reg = registry_for(reference_provider="live")

    assert reg.sources == {} and reg.origin == "live"


def test_live_enables_only_sources_with_complete_keys() -> None:
    only_key = registry_for(reference_provider="live", kamis_api_key=SecretStr("k"))
    kamis = registry_for(
        reference_provider="live", kamis_api_key=SecretStr("k"), kamis_api_id=SecretStr("i")
    )
    kca = registry_for(reference_provider="live", kca_api_key=SecretStr("k"))

    assert only_key.sources == {}
    assert set(kamis.sources) == {"KAMIS"} and set(kca.sources) == {"KCA"}
    assert "k" not in repr(kamis.sources["KAMIS"]).replace("KamisSource", "")


def test_read_origin_follows_provider_and_defaults_to_live() -> None:
    assert reference_router.get_origin(make_settings()) == "live"
    assert reference_router.get_origin(make_settings(reference_provider="mock")) == "mock"
    assert reference_router.get_origin(make_settings(reference_provider="live")) == "live"


# ───────────────────────────── HTTP ─────────────────────────────


@pytest.fixture
def api(app_factory: Callable[..., FastAPI]) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def make(**overrides: Any) -> TestClient:
        app = app_factory(database_url=SecretStr(UNREACHABLE_DATABASE_URL), **overrides)
        app.dependency_overrides[require_admin] = lambda: ADMIN
        c = TestClient(app)
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.close()


SYNC = "/api/v1/admin/sources/{}/sync"


def test_sync_http_is_503_when_disabled_and_hides_internals(
    api: Callable[..., TestClient],
) -> None:
    res = api().post(SYNC.format("kamis"))

    assert res.status_code == 503
    assert res.json()["error"]["code"] == "REFERENCE_UNAVAILABLE"


def test_sync_http_unknown_source_is_422(api: Callable[..., TestClient]) -> None:
    res = api(reference_provider="mock").post(SYNC.format("coupang"))

    assert res.status_code == 422


def test_sync_http_kca_requires_friday_day_and_filter_before_db(
    api: Callable[..., TestClient],
) -> None:
    client = api(reference_provider="mock")

    no_day = client.post(SYNC.format("kca"), json={"good_id": "1"})
    monday = client.post(SYNC.format("kca"), json={"inspect_day": "2026-12-14", "good_id": "1"})
    extra = client.post(SYNC.format("kca"), json={"inspect_day": "2026-12-18", "api_key": "x"})
    bad_id = client.post(SYNC.format("kca"), json={"inspect_day": "2026-12-18", "good_id": "1;"})

    assert [r.status_code for r in (no_day, monday, extra, bad_id)] == [422, 422, 422, 422]


def test_reference_routes_are_admin_only_and_not_public(client: TestClient) -> None:
    paths = ["/api/v1/admin/sources/sync-logs", "/api/v1/admin/reference-items"]

    assert [client.get(p).status_code for p in paths] == [401, 401]
    assert client.post(SYNC.format("kamis")).status_code == 401
    # 공개 조회·상품 연결은 T27. 이 태스크는 공개 경로를 만들지 않는다
    assert client.get("/api/v1/reference-items").status_code == 404
    assert client.get(f"/api/v1/products/{uuid.uuid4()}/reference").status_code == 404
