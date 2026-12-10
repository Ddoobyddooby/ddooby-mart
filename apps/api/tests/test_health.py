import os
import threading
import time
from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.health import get_database_checker
from app.db import health as db_health
from app.db.health import DatabaseStatus, check_database
from tests.conftest import UNREACHABLE_DATABASE_URL
from tests.fake_postgres import StalledPostgres


@pytest.fixture
def stalled_db() -> Iterator[StalledPostgres]:
    server = StalledPostgres()
    yield server
    server.close()
    # 멈춘 확인 작업이 소켓 종료로 끝날 때까지 기다려 다음 테스트에 영향이 없게 한다.
    assert db_health.wait_until_idle(timeout=5)


def test_live_returns_ok(client: TestClient) -> None:
    res = client.get("/health/live")

    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
    assert res.headers["X-Request-ID"]


def test_ready_ok_when_database_check_passes(app_factory: Callable[..., FastAPI]) -> None:
    app = app_factory()
    app.dependency_overrides[get_database_checker] = lambda: lambda: DatabaseStatus.OK

    with TestClient(app) as c:
        res = c.get("/health/ready")

    assert res.status_code == 200
    assert res.json() == {"status": "ok", "checks": {"database": "ok"}}
    assert res.headers["Cache-Control"] == "no-store"


def test_ready_503_when_database_is_down(client: TestClient) -> None:
    # 실제 psycopg로 닫힌 포트에 연결해 실패시킨다(목 없음).
    res = client.get("/health/ready")

    assert res.status_code == 503
    assert res.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}
    assert res.headers["Cache-Control"] == "no-store"


def test_ready_503_when_database_url_missing(app_factory: Callable[..., FastAPI]) -> None:
    with TestClient(app_factory(database_url=None)) as c:
        res = c.get("/health/ready")

    assert res.status_code == 503
    assert res.json()["checks"] == {"database": "not_configured"}


def test_ready_failure_does_not_leak_connection_string(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    res = client.get("/health/ready")

    assert "postgres:postgres" not in res.text
    assert "127.0.0.1" not in res.text
    assert "postgres:postgres" not in caplog.text


def test_check_database_unavailable_on_closed_port() -> None:
    assert check_database(UNREACHABLE_DATABASE_URL) is DatabaseStatus.UNAVAILABLE


def test_check_database_ends_within_budget_when_query_stalls(
    stalled_db: StalledPostgres, caplog: pytest.LogCaptureFixture
) -> None:
    # 연결·인증은 성공하고 SELECT 1에 응답이 없는 DB.
    started = time.monotonic()
    status = check_database(stalled_db.url, budget=0.5)
    elapsed = time.monotonic() - started

    assert status is DatabaseStatus.UNAVAILABLE
    assert elapsed < 1.0
    assert stalled_db.queries_received.wait(1), "가짜 서버가 쿼리를 받기 전에 끝남"
    assert "dummy-secret" not in caplog.text


def _always_ok(self: db_health.ReadyProbe, database_url: str) -> DatabaseStatus:
    return DatabaseStatus.OK


def _ready_check_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "db-ready-check" and t.is_alive()]


def _wait_for(predicate: Callable[[], bool], timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_resources_are_reclaimed_at_deadline_while_peer_keeps_socket_open(
    stalled_db: StalledPostgres,
) -> None:
    # 재리뷰 1 재현 조건: TCP는 살아 있고(가짜 서버는 소켓을 닫지 않음) PG 응답만 멈춤.
    started = time.monotonic()
    assert check_database(stalled_db.url, budget=0.5) is DatabaseStatus.UNAVAILABLE
    elapsed = time.monotonic() - started

    assert elapsed < 0.6  # 예산 안에서 정리까지 끝난다
    assert stalled_db.connections == 1
    # 클라이언트(우리)가 연결을 끊었고, 확인 스레드·슬롯도 남지 않는다.
    assert _wait_for(lambda: stalled_db.client_disconnects == 1, timeout=0.5)
    assert _wait_for(lambda: not _ready_check_threads(), timeout=0.5)
    assert db_health.wait_until_idle(timeout=0)


def test_next_check_starts_fresh_after_deadline(
    stalled_db: StalledPostgres, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert check_database(stalled_db.url, budget=0.5) is DatabaseStatus.UNAVAILABLE
    assert _wait_for(lambda: not _ready_check_threads(), timeout=0.5)

    # 같은 멈춘 DB로 다시 확인하면 "busy"로 즉시 끝나지 않고 새 연결을 만든다.
    assert check_database(stalled_db.url, budget=0.5) is DatabaseStatus.UNAVAILABLE
    assert stalled_db.connections == 2
    assert _wait_for(lambda: stalled_db.client_disconnects == 2, timeout=0.5)

    # DB가 회복되면(성공하는 확인) 다음 요청은 ok.
    monkeypatch.setattr(db_health.ReadyProbe, "_check", _always_ok)
    assert check_database(stalled_db.url, budget=0.5) is DatabaseStatus.OK


def test_thread_start_failure_releases_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    original_start = threading.Thread.start
    calls = {"n": 0}

    def failing_once(self: threading.Thread) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("can't start new thread")
        original_start(self)

    monkeypatch.setattr(threading.Thread, "start", failing_once)
    monkeypatch.setattr(db_health.ReadyProbe, "_check", _always_ok)

    # 예외가 아니라 안전한 503(unavailable), 그리고 잠금이 회수되어 다음 호출은 정상.
    assert check_database(UNREACHABLE_DATABASE_URL, budget=0.5) is DatabaseStatus.UNAVAILABLE
    assert db_health.wait_until_idle(timeout=0)
    assert check_database(UNREACHABLE_DATABASE_URL, budget=0.5) is DatabaseStatus.OK


def test_ready_endpoint_503_within_budget_when_query_stalls(
    app_factory: Callable[..., FastAPI],
    stalled_db: StalledPostgres,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(db_health, "READY_BUDGET_SECONDS", 0.5)
    with TestClient(app_factory(database_url=SecretStr(stalled_db.url))) as c:
        started = time.monotonic()
        res = c.get("/health/ready")
        elapsed = time.monotonic() - started

    assert res.status_code == 503
    assert res.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}
    assert elapsed < 1.0
    assert "dummy-secret" not in res.text


_TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(
    not _TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL 없음 — 실제 DB 성공 경로는 건너뜀",
)
def test_ready_ok_against_real_database(app_factory: Callable[..., FastAPI]) -> None:
    # 변수가 있으면 사전 접속 확인 없이 반드시 실행하고 200을 단언한다(접속 실패는 테스트 실패).
    assert _TEST_DATABASE_URL is not None
    with TestClient(app_factory(database_url=SecretStr(_TEST_DATABASE_URL))) as c:
        res = c.get("/health/ready")

    # 실패 메시지에 주소·비밀번호가 나가지 않도록 상태와 본문만 보여 준다.
    assert res.status_code == 200, f"TEST_DATABASE_URL로 readiness 실패: {res.json()}"
    assert res.json() == {"status": "ok", "checks": {"database": "ok"}}
