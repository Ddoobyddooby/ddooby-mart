"""공개 계산 경로의 요청 빈도 제한(contract 5.23). 시계를 넣어 실제로 기다리지 않는다."""

import logging
import math
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.rate_limit import LIMIT, WINDOW_SECONDS, SlidingWindow
from app.db.connection import get_db

CHECK = "/api/v1/price-check"
BASKET = "/api/v1/basket-comparison"
KEY = "k" * 32
IP = "203.0.113.7"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Site:
    """앱 하나. DB 의존성은 불린 횟수만 센다."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.client = TestClient(app)
        self.clock = Clock()
        self.db_calls = 0
        app.state.compute_limit.window.clock = self.clock
        app.dependency_overrides[get_db] = self._db

    def _db(self) -> None:
        self.db_calls += 1

    def post(self, path: str = CHECK, ip: str | None = None, key: str | None = KEY) -> Any:
        """본문이 비어 422가 되는 요청. 세는 데는 충분하다."""
        headers = {"X-Internal-Key": key, "X-Client-IP": ip}
        sent = {k: v for k, v in headers.items() if v is not None}
        return self.client.post(path, json={}, headers=sent)

    def fill(self, ip: str | None = None, key: str | None = KEY, count: int = LIMIT) -> None:
        for _ in range(count):
            assert self.post(ip=ip, key=key).status_code == 422

    def blocked(self, ip: str | None = None, key: str | None = KEY) -> bool:
        """세지 않고 막혔는지만 본다(통과하면 1건이 더해진다)."""
        return self.post(ip=ip, key=key).status_code == 429


@pytest.fixture
def make(app_factory: Callable[..., FastAPI]) -> Callable[..., Site]:
    def build(**settings: object) -> Site:
        return Site(app_factory(**{"internal_api_key": SecretStr(KEY), **settings}))

    return build


@pytest.fixture
def site(make: Callable[..., Site]) -> Site:
    return make()


# ── 창 ──


def test_sixtieth_passes_and_sixty_first_waits() -> None:
    clock = Clock()
    window = SlidingWindow(clock)
    for _ in range(60):
        assert window.hit("a") is None
        clock.now += 0.5
    # 첫 요청이 30초 전이다
    assert window.hit("a") == 30
    assert window.hit("b") is None
    # 막힌 요청은 세지 않는다. 계속 두드려도 대기 시간이 늘지 않는다
    for _ in range(200):
        window.hit("a")
    clock.now += 29.75
    assert window.hit("a") == 1  # 0.25초 남아도 1 이상 정수
    clock.now += 0.25
    # 이동 창: 첫 1건의 자리만 났다
    assert window.hit("a") is None
    assert window.hit("a") == 1


def test_waiting_retry_after_is_enough() -> None:
    clock = Clock()
    clock.now = 12345.678
    window = SlidingWindow(clock)
    for _ in range(LIMIT):
        window.hit("a")
    clock.now += 7.3
    wait = window.hit("a")
    assert wait is not None and wait == math.ceil(WINDOW_SECONDS - 7.3)
    clock.now += wait
    assert window.hit("a") is None


def test_location_cap_drops_the_least_recently_used() -> None:
    clock = Clock()
    window = SlidingWindow(clock, max_locations=3)
    for _ in range(LIMIT):
        window.hit("busy")
    for i in range(50):
        # 상한에 닿아도 새 위치는 들어오고, 계속 두드리는 막힌 위치는 풀리지 않는다
        assert window.hit(f"new-{i}") is None
        assert window.hit("busy") is not None
        assert len(window) <= 3


def test_concurrent_hits_never_exceed_the_limit() -> None:
    """세는 동안 다른 스레드가 끼어들지 못한다. 시계가 잠깐 멈춰 겹칠 틈을 만든다."""
    inside: list[int] = []
    overlaps: list[int] = []

    def clock() -> float:
        inside.append(1)
        overlaps.append(len(inside))
        time.sleep(0.001)
        inside.pop()
        return 0.0

    window = SlidingWindow(clock)
    with ThreadPoolExecutor(16) as pool:
        results = list(pool.map(window.hit, ["a"] * (LIMIT * 4)))
    assert results.count(None) == LIMIT
    assert max(overlaps) == 1


# ── HTTP ──


def test_blocked_response_shape(site: Site, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    site.fill(ip=IP)
    calls = site.db_calls
    site.clock.now += 12.5
    response = site.post(BASKET, ip=IP)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "48"
    assert response.headers["Cache-Control"] == "no-store"
    error = response.json()["error"]
    assert error["code"] == "RATE_LIMITED" and error["details"] == []
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert site.db_calls == calls  # DB 연결보다 먼저
    assert error["request_id"] in caplog.text
    for text in (response.text, str(response.headers), caplog.text):
        assert IP not in text and KEY not in text
    site.clock.now += 48
    assert site.post(BASKET, ip=IP).status_code == 422


def test_two_paths_share_the_limit_and_errors_count(site: Site) -> None:
    for i in range(LIMIT):
        path = (CHECK, BASKET)[i % 2]
        body = (b"{", b"", b"[]")[i % 3]  # 깨진 JSON은 의존성보다 먼저 422가 된다
        response = site.client.post(
            path,
            content=body,
            headers={"Content-Type": "application/json", "X-Internal-Key": KEY, "X-Client-IP": IP},
        )
        assert response.status_code == 422
    assert [site.post(p, ip=IP).status_code for p in (CHECK, BASKET)] == [429, 429]


def test_other_methods_and_paths_are_not_limited(site: Site) -> None:
    headers = {"X-Internal-Key": KEY, "X-Client-IP": IP}
    for method in ("GET", "HEAD", "PUT", "DELETE", "OPTIONS"):
        for path in (CHECK, BASKET):
            for _ in range(LIMIT // 2):
                got = site.client.request(method, path, headers=headers)
                assert got.status_code == 405
    assert not site.blocked(ip=IP)
    site.fill(ip=IP, count=LIMIT - 1)
    assert site.blocked(ip=IP)
    for path in ("/health/live", "/api/v1/regions/x/y", f"{CHECK}/x"):
        assert site.client.get(path, headers=headers).status_code != 429


@pytest.mark.parametrize(
    "path",
    [
        f"{CHECK}/",
        "/api/v1/price%2Dcheck",
        "/api/v1/%70rice-check",
        "/api/v1/PRICE-CHECK",
        "//api/v1/price-check",
        "/api/v1//price-check",
        "/api/v1/x/../price-check",
        "/api/v1/price-check?x=1",
        "/api/v1/price-check;x",
        "/api/v1/price%252Dcheck",
        "/api/v1/price-check%2F",
        "/api/v1/price-check%00",
    ],
)
def test_other_spellings_never_reach_the_calculation(site: Site, path: str) -> None:
    """한도가 찬 뒤 어떤 표기로 불러도 본문 검증(422)·계산에 닿지 않는다."""
    site.fill(ip=IP)
    calls = site.db_calls
    response = site.client.post(
        path,
        json={},
        headers={"X-Internal-Key": KEY, "X-Client-IP": IP},
        follow_redirects=False,
    )
    assert response.status_code in (307, 404, 429), response.text
    assert site.db_calls == calls


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        (IP, "203.0.113.8", False),
        (IP, f"::ffff:{IP}", True),
        ("2001:db8:1:2::1", "2001:db8:1:2:ffff::9", True),
        ("2001:db8:1:2::1", "2001:db8:1:3::1", False),
        # 없음·잘못된 형식은 "웹의 알 수 없는 위치" 하나
        (None, "", True),
        (None, "not-an-ip", True),
        (None, f"{IP}, 10.0.0.1", True),
        (None, "1", True),
        (None, IP, False),
    ],
)
def test_locations_behind_the_web(
    site: Site, first: str | None, second: str | None, same: bool
) -> None:
    site.fill(ip=first)
    assert site.blocked(ip=second) is same


@pytest.mark.parametrize("key", [None, "", "x" * 32, "k" * 31, "k" * 33])
def test_without_the_right_key_ip_is_not_trusted(site: Site, key: str | None) -> None:
    """IP를 바꿔 보내도 모두 직접 호출 하나다. 401·503으로 답하지 않는다."""
    for i in range(LIMIT):
        assert site.post(ip=f"198.51.100.{i}", key=key).status_code == 422
    assert site.blocked(ip="198.51.100.200", key=key)
    assert site.blocked(ip=None, key=None)
    # 웹 사용자는 막히지 않는다. 위치를 모르는 웹 요청도 직접 호출과 따로 센다
    assert not site.blocked(ip="198.51.100.200")
    assert not site.blocked(ip=None)


@pytest.mark.parametrize("configured", [None, SecretStr("short")])
def test_server_without_a_key_counts_everyone_as_direct(
    make: Callable[..., Site], configured: SecretStr | None
) -> None:
    site = make(internal_api_key=configured)
    sent = configured.get_secret_value() if configured else ""
    for i in range(LIMIT):
        assert site.post(ip=f"198.51.100.{i}", key=sent).status_code == 422
    assert site.blocked(ip=IP, key=sent)


def test_concurrent_requests(site: Site) -> None:
    def code(path: str) -> int:
        return site.post(path, ip=IP).status_code

    # 운영처럼 모든 요청이 이벤트 루프 하나에서 돈다
    with site.client, ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(code, [CHECK, BASKET] * (LIMIT // 2 + 20)))
    assert (codes.count(422), codes.count(429)) == (LIMIT, 40)


def test_each_app_has_its_own_state(make: Callable[..., Site]) -> None:
    full, other = make(), make()
    full.fill(ip=IP)
    assert full.blocked(ip=IP) and not other.blocked(ip=IP)


def test_429_is_declared(site: Site) -> None:
    paths = site.app.openapi()["paths"]
    declared = {
        (path, method)
        for path, item in paths.items()
        for method, operation in item.items()
        if "429" in operation["responses"]
    }
    assert declared == {(CHECK, "post"), (BASKET, "post")}
