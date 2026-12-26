"""로그인 시도 제한 (T05-F, contract.md 5.21절). 실제 DB·API 실행 역할.

내부 경로는 커밋한다. 테스트마다 키가 달라 해시가 겹치지 않으므로 다른 탭과 섞이지 않고,
만든 행은 끝에 지운다.
"""

import logging
import secrets
import uuid
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from pydantic import SecretStr

from app.db.connection import Conn as DbConn
from app.main import create_app
from app.modules.login_attempt import service
from app.modules.login_attempt.schemas import LoginAttemptAllowed, LoginAttemptIn
from tests.conftest import make_settings
from tests.db.conftest import ApiLogin, Connect
from tests.db.helpers import CHECK, PRIVILEGE, Conn, violates

START = "/api/v1/internal/login-attempts"
IP = "203.0.113.7"
EMAIL = "limit-person@example.com"


@dataclass
class Limiter:
    client: TestClient
    key: str
    connect: Connect
    ip_hashes: set[bytes] = field(default_factory=set[bytes])

    def ip_hash(self, ip: str | None) -> bytes:
        value = service.normalize_ip(ip_address(ip) if ip else None)
        found = service._hash(self.key, "ip", value)  # pyright: ignore[reportPrivateUsage]
        self.ip_hashes.add(found)
        return found

    def start(
        self, email: str = EMAIL, ip: str | None = IP, purpose: str = "PASSWORD"
    ) -> dict[str, Any]:
        self.ip_hash(ip)
        response = self.client.post(
            START,
            json={"purpose": purpose, "email": email, "client_ip": ip},
            headers={"X-Internal-Key": self.key},
        )
        assert response.status_code == 200, response.text
        return response.json()

    def release(self, attempt_id: str) -> int:
        return self.client.post(
            f"{START}/{attempt_id}/release", headers={"X-Internal-Key": self.key}
        ).status_code

    def count(self) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "select count(*) from app.login_attempts where ip_hash = any(%s)",
                (list(self.ip_hashes),),
            ).fetchone()
        assert row and isinstance(row[0], int)
        return row[0]

    def age(self, attempt_id: str, seconds: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "update app.login_attempts set created_at = now() - make_interval(secs => %s)"
                " where id = %s",
                (seconds, attempt_id),
            )


@pytest.fixture
def limiter(api_login: ApiLogin, migration_connect: Connect) -> Iterator[Limiter]:
    key = secrets.token_urlsafe(32)
    app = create_app(
        make_settings(database_url=SecretStr(api_login.url), internal_api_key=SecretStr(key))
    )
    with TestClient(app) as client:
        found = Limiter(client, key, migration_connect)
        try:
            yield found
        finally:
            with migration_connect() as conn:
                conn.execute(
                    "delete from app.login_attempts where ip_hash = any(%s)",
                    (list(found.ip_hashes),),
                )


def test_sixth_attempt_is_blocked_and_not_recorded(limiter: Limiter) -> None:
    allowed = [limiter.start() for _ in range(5)]
    assert all(a["allowed"] is True and uuid.UUID(a["attempt_id"]) for a in allowed)
    for _ in range(3):
        blocked = limiter.start()
        assert set(blocked) == {"allowed", "retry_after_seconds"}
        assert blocked["allowed"] is False
        assert 880 <= blocked["retry_after_seconds"] <= 900
    assert limiter.count() == 5  # 막힌 요청은 기록하지 않아 대기 시간이 늘지 않는다


def test_email_spelling_does_not_reset_the_limit(limiter: Limiter) -> None:
    for email in (EMAIL, EMAIL.upper(), f"  {EMAIL} ", EMAIL.replace("i", "\u0130"), EMAIL):
        assert limiter.start(email)["allowed"]
    assert not limiter.start()["allowed"]


def test_limits_are_separate_by_email_ip_and_purpose(limiter: Limiter) -> None:
    for _ in range(5):
        limiter.start()
    assert not limiter.start()["allowed"]
    assert limiter.start(email="other@example.com")["allowed"]
    assert limiter.start(ip="203.0.113.8")["allowed"]
    assert limiter.start(ip=None)["allowed"]
    assert limiter.start(purpose="TOTP")["allowed"]


def test_unknown_ip_is_one_place(limiter: Limiter) -> None:
    for _ in range(5):
        assert limiter.start(ip=None)["allowed"]
    assert not limiter.start(ip=None)["allowed"]


def test_ip_limit_counts_every_email(limiter: Limiter) -> None:
    for n in range(20):
        assert limiter.start(f"user{n}@example.com")["allowed"]
    blocked = limiter.start("fresh@example.com")
    assert not blocked["allowed"] and blocked["retry_after_seconds"] >= 880


def test_release_frees_only_that_attempt(limiter: Limiter) -> None:
    attempts = [limiter.start()["attempt_id"] for _ in range(5)]
    assert limiter.release(attempts[0]) == 204
    assert limiter.release(attempts[0]) == 204  # 없는 id도 204
    assert limiter.count() == 4  # 앞선 실패는 남는다
    assert limiter.start()["allowed"]
    assert not limiter.start()["allowed"]


def test_window_expires_and_retry_after_is_exact(limiter: Limiter) -> None:
    attempts = [limiter.start()["attempt_id"] for _ in range(5)]
    limiter.age(attempts[0], 890)
    blocked = limiter.start()
    assert not blocked["allowed"] and 1 <= blocked["retry_after_seconds"] <= 10
    limiter.age(attempts[0], 901)
    assert limiter.start()["allowed"]


@pytest.mark.parametrize(("age", "allowed"), [("899.999999", False), ("900", True)])
def test_window_boundary_is_exactly_15_minutes(
    migration_connect: Connect, age: str, allowed: bool
) -> None:
    # 한 트랜잭션의 now()는 고정이라 정각을 정확히 만들 수 있다. 끝에 롤백한다
    key = secrets.token_urlsafe(32)
    body = LoginAttemptIn.model_validate({"purpose": "TOTP", "email": EMAIL, "client_ip": IP})
    with (
        migration_connect() as raw,
        raw.transaction(force_rollback=True),
    ):
        conn = cast(DbConn, raw)
        conn.row_factory = dict_row
        attempts = [service.start(conn, key, body) for _ in range(5)]
        first = attempts[0]
        assert isinstance(first, LoginAttemptAllowed)
        conn.execute(
            "update app.login_attempts set created_at = now() - %s::interval where id = %s",
            (f"{age} seconds", first.attempt_id),
        )
        result = service.start(conn, key, body)
    assert result.allowed is allowed
    if not isinstance(result, LoginAttemptAllowed):
        assert result.retry_after_seconds == 1


@pytest.mark.parametrize("value", [1, 0, 3405803783, True, False, 1.5, [IP], {"ip": IP}])
def test_client_ip_must_be_text_or_null(
    limiter: Limiter, caplog: pytest.LogCaptureFixture, value: object
) -> None:
    """codex-review S2: 숫자·불리언이 IP로 바뀌어 기록되지 않는다."""
    caplog.set_level(logging.DEBUG)
    with limiter.connect() as conn:
        email_hash = service._hash(limiter.key, "email", EMAIL)  # pyright: ignore[reportPrivateUsage]
        response = limiter.client.post(
            START,
            json={"purpose": "PASSWORD", "email": EMAIL, "client_ip": value},
            headers={"X-Internal-Key": limiter.key},
        )
        # 어떤 IP로 바뀌었든 이 이메일의 기록이 없어야 한다
        row = conn.execute(
            "select count(*) from app.login_attempts where email_hash = %s", (email_hash,)
        ).fetchone()
    assert response.status_code == 422, response.text
    assert row == (0,)
    detail = response.json()["error"]["details"]
    assert [d["loc"][:2] for d in detail] == [["body", "client_ip"]]
    assert "input" not in detail[0]
    for text in (response.text, caplog.text):
        assert "limit-person" not in text and IP not in text and "3405803783" not in text


@pytest.mark.parametrize("ip", ["203.0.113.7", "2001:db8::1", "::ffff:203.0.113.7", None])
def test_text_ip_and_null_are_recorded(limiter: Limiter, ip: str | None) -> None:
    assert limiter.start(ip=ip)["allowed"]
    assert limiter.count() == 1


def test_retry_after_waits_for_the_longer_limit(limiter: Limiter) -> None:
    mine = [limiter.start()["attempt_id"] for _ in range(5)]
    others = [limiter.start(f"u{n}@example.com")["attempt_id"] for n in range(15)]
    for attempt in mine:
        limiter.age(attempt, 800)  # 이메일 한도는 100초 뒤, IP 한도도 같은 행이 빠질 때
    assert 80 <= limiter.start()["retry_after_seconds"] <= 100
    for attempt in others:
        limiter.age(attempt, 850)
    for attempt in mine:
        limiter.age(attempt, 100)
    assert 780 <= limiter.start()["retry_after_seconds"] <= 800
    assert 30 <= limiter.start("new@example.com")["retry_after_seconds"] <= 50


def test_old_rows_are_deleted_on_new_attempt(limiter: Limiter) -> None:
    old, recent = (limiter.start(f"o{n}@example.com")["attempt_id"] for n in range(2))
    limiter.age(old, 24 * 3600 + 60)
    limiter.age(recent, 23 * 3600)
    limiter.start()
    assert limiter.count() == 2


@pytest.mark.parametrize(("emails", "expected"), [(1, 5), (30, 20)])
def test_concurrent_attempts_never_exceed_limit(
    limiter: Limiter, emails: int, expected: int
) -> None:
    addresses = [f"c{n % emails}@example.com" for n in range(30)]
    with ThreadPoolExecutor(30) as pool:
        results = list(pool.map(limiter.start, addresses))
    assert sum(r["allowed"] for r in results) == expected
    assert limiter.count() == expected


def test_concurrent_mixed_requests_do_not_deadlock(limiter: Limiter) -> None:
    # 이메일·IP·목적이 엇갈리고 오래된 행 정리와 release가 겹쳐도 모두 끝난다(교착이면 500)
    stale = [limiter.start(f"s{n}@example.com", ip="203.0.113.99")["attempt_id"] for n in range(20)]
    for attempt in stale:
        limiter.age(attempt, 25 * 3600)

    def run(n: int) -> tuple[str, str]:
        ip, purpose = f"203.0.113.{n % 2}", ("PASSWORD", "TOTP")[n // 2 % 2]
        result = limiter.start(f"m{n % 3}@example.com", ip=ip, purpose=purpose)
        assert limiter.release(stale[n % len(stale)]) == 204
        return (ip, purpose) if result["allowed"] else ("blocked", "")

    with ThreadPoolExecutor(20) as pool:
        results = Counter(pool.map(run, range(80)))
    assert results.pop(("blocked", "")) == 20
    assert set(results.values()) == {15} and len(results) == 4  # 이메일 3개 x 5


def test_only_hashes_are_stored_and_logged(
    limiter: Limiter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for _ in range(6):
        limiter.start()
    with limiter.connect() as conn:
        row = conn.execute(
            "select a::text, email_hash, ip_hash from app.login_attempts a where ip_hash = %s",
            (limiter.ip_hash(IP),),
        ).fetchone()
    assert row
    text, email_hash, ip_hash = row
    assert isinstance(email_hash, bytes) and isinstance(ip_hash, bytes)
    assert "login_attempt_blocked purpose=PASSWORD" in caplog.text
    for value in (str(text), caplog.text):
        assert "limit-person" not in value and IP not in value
    for secret in (email_hash.hex(), ip_hash.hex(), limiter.key):
        assert secret not in caplog.text


def test_api_role_has_minimum_privileges(adb: Conn) -> None:
    insert = "insert into app.login_attempts (purpose, email_hash, ip_hash) values (%s, %s, %s)"
    good = secrets.token_bytes(32)
    adb.execute(insert, ("TOTP", good, good))
    with violates(adb, PRIVILEGE):
        adb.execute("update app.login_attempts set created_at = now()")
    with violates(adb, PRIVILEGE):
        adb.execute(
            "insert into app.login_attempts (purpose, email_hash, ip_hash, created_at)"
            " values ('TOTP', %s, %s, now())",
            (good, good),
        )
    with violates(adb, CHECK, "login_attempts_purpose_allowed"):
        adb.execute(insert, ("OTHER", good, good))
    with violates(adb, CHECK, "login_attempts_email_hash_length"):
        adb.execute(insert, ("TOTP", b"raw@example.com", good))
    with violates(adb, CHECK, "login_attempts_ip_hash_length"):
        adb.execute(insert, ("TOTP", good, b"203.0.113.7"))
