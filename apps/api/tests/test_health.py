import os
from collections.abc import Callable

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.health import get_database_checker
from app.db.health import DatabaseStatus, check_database
from tests.conftest import UNREACHABLE_DATABASE_URL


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


def test_ready_failure_does_not_leak_connection_string(client: TestClient) -> None:
    res = client.get("/health/ready")

    assert "postgres:postgres" not in res.text
    assert "127.0.0.1" not in res.text


def test_check_database_unavailable_on_closed_port() -> None:
    assert check_database(UNREACHABLE_DATABASE_URL) is DatabaseStatus.UNAVAILABLE


def _local_database_url() -> str | None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return None
    try:
        with psycopg.connect(url, connect_timeout=1):
            return url
    except psycopg.Error:
        return None


@pytest.mark.skipif(
    _local_database_url() is None,
    reason="TEST_DATABASE_URL(로컬 Supabase) 연결 불가 — 실제 DB 성공 경로는 건너뜀",
)
def test_ready_ok_against_real_local_database(app_factory: Callable[..., FastAPI]) -> None:
    url = _local_database_url()
    assert url is not None
    with TestClient(app_factory(database_url=SecretStr(url))) as c:
        res = c.get("/health/ready")

    assert res.status_code == 200
    assert res.json() == {"status": "ok", "checks": {"database": "ok"}}
