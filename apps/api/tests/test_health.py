import os
import socket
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
    # 가짜 DB가 연결을 끊으면 남은 확인 작업이 끝난다. 다음 테스트에 영향이 없게 기다린다.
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


def _always_ok(database_url: str) -> DatabaseStatus:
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


def test_checks_do_not_pile_up_while_previous_check_is_stuck(
    stalled_db: StalledPostgres,
) -> None:
    assert check_database(stalled_db.url, budget=0.3) is DatabaseStatus.UNAVAILABLE
    # 앞선 확인이 아직 남아 있으면(DB가 응답하지 않는 중) 새 연결 없이 바로 unavailable.
    for _ in range(5):
        started = time.monotonic()
        assert check_database(stalled_db.url, budget=2.0) is DatabaseStatus.UNAVAILABLE
        assert time.monotonic() - started < 0.1
    assert stalled_db.connections == 1
    assert len(_ready_check_threads()) == 1


def test_slot_is_released_when_database_closes_connection(
    stalled_db: StalledPostgres, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert check_database(stalled_db.url, budget=0.3) is DatabaseStatus.UNAVAILABLE
    assert len(_ready_check_threads()) == 1

    # DB(또는 OS)가 연결을 끊으면 남아 있던 확인 작업이 끝나고 슬롯이 풀린다.
    stalled_db.drop_clients()
    assert db_health.wait_until_idle(timeout=2)
    assert _wait_for(lambda: not _ready_check_threads(), timeout=1)

    # DB가 회복되면 다음 확인은 새로 시작해서 성공한다.
    monkeypatch.setattr(db_health, "probe_database", _always_ok)
    assert check_database(stalled_db.url, budget=0.5) is DatabaseStatus.OK


def test_other_sockets_are_not_affected(stalled_db: StalledPostgres) -> None:
    # 재리뷰 2 재현 순서: 기한 초과 → DB가 연결을 끊음(libpq가 자기 fd를 닫음)
    # → 같은 프로세스에서 새 소켓이 그 fd 번호를 재사용할 수 있음 → 새 소켓은 멀쩡해야 한다.
    assert check_database(stalled_db.url, budget=0.3) is DatabaseStatus.UNAVAILABLE
    stalled_db.drop_clients()
    left, right = socket.socketpair()
    try:
        assert db_health.wait_until_idle(timeout=2)
        left.sendall(b"ping")
        assert right.recv(4) == b"ping"
        right.sendall(b"pong")
        assert left.recv(4) == b"pong"
    finally:
        left.close()
        right.close()


def test_thread_start_failure_releases_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    original_start = threading.Thread.start
    calls = {"n": 0}

    def failing_once(self: threading.Thread) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("can't start new thread")
        original_start(self)

    monkeypatch.setattr(threading.Thread, "start", failing_once)
    monkeypatch.setattr(db_health, "probe_database", _always_ok)

    # 예외가 아니라 안전한 unavailable(503). 잠금이 회수되어 다음 호출은 정상.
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
