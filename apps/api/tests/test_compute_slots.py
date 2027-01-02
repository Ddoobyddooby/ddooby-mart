"""공개 계산 경로의 동시 계산 수 제한(contract 5.23)."""

import asyncio
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Event, Lock
from typing import Any

import anyio.to_thread
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from starlette.datastructures import Headers

from app.core.rate_limit import ComputeSlots
from app.db.connection import get_db
from tests.conftest import make_settings

CHECK = "/api/v1/price-check"
BASKET = "/api/v1/basket-comparison"
KEY = "k" * 32
A, B, C = "203.0.113.1", "203.0.113.2", "203.0.113.3"

# ── 자리 ──


async def _free(slots: ComputeSlots, total: int) -> None:
    """모든 자리가 비어 있다: 서로 다른 위치 total개가 함께 들어가고 하나 더는 못 들어간다."""
    slots.wait_seconds = 0.05
    async with asyncio.TaskGroup() as group:
        inside = asyncio.Barrier(total + 1)
        done = asyncio.Event()

        async def enter(name: str) -> None:
            async with slots.hold(name):
                await inside.wait()
                await done.wait()

        for i in range(total):
            group.create_task(enter(f"free-{i}"))
        async with asyncio.timeout(5):
            await inside.wait()
        with pytest.raises(TimeoutError):
            async with slots.hold("one-more"):
                pass
        done.set()


@pytest.mark.parametrize("stage", ["holding", "waiting-location", "waiting-total"])
def test_cancelled_request_gives_its_slot_back(stage: str) -> None:
    async def scenario() -> None:
        slots = ComputeSlots(2, 1, 60)
        leave = asyncio.Event()

        async def work(name: str) -> None:
            async with slots.hold(name):
                await leave.wait()

        names = {"holding": ["a"], "waiting-location": ["a", "a"], "waiting-total": ["a", "b", "c"]}
        tasks = [asyncio.create_task(work(n)) for n in names[stage]]
        await asyncio.sleep(0)
        tasks[-1].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[-1]
        leave.set()
        await asyncio.gather(*tasks[:-1])
        tasks.clear()
        await _free(slots, 2)

    asyncio.run(scenario())


def test_error_or_timeout_gives_its_slot_back() -> None:
    async def enter(slots: ComputeSlots, name: str, error: type[Exception] | None = None) -> None:
        async with slots.hold(name):
            if error is not None:
                raise error

    async def scenario() -> None:
        slots = ComputeSlots(2, 1, 0.05)
        # 요청마다 태스크가 따로다(운영의 uvicorn과 같다)
        for error in (ValueError, TimeoutError):
            with pytest.raises(error):
                await asyncio.create_task(enter(slots, "a", error))
        async with slots.hold("a"), slots.hold("b"):
            for name in ("a", "c"):  # 위치의 자리와 전체의 자리를 기다리다 포기한다
                with pytest.raises(TimeoutError):
                    await asyncio.create_task(enter(slots, name))
        await _free(slots, 2)

    asyncio.run(scenario())


def test_finished_locations_are_forgotten() -> None:
    async def give_up(slots: ComputeSlots, name: str) -> None:
        with pytest.raises(TimeoutError):
            async with slots.hold(name):
                pass

    async def scenario() -> None:
        slots = ComputeSlots(1, 1, 0.05)
        async with slots.hold("a"):
            await asyncio.gather(*(give_up(slots, f"other-{i}") for i in range(500)))
            assert len(slots) < 10

    asyncio.run(scenario())


def test_flood_from_one_location_does_not_push_back_another() -> None:
    async def scenario() -> None:
        slots = ComputeSlots(1, 1, 60)
        order: list[str] = []

        async def work(name: str) -> None:
            async with slots.hold(name):
                order.append(name)
                await asyncio.sleep(0)

        async with asyncio.TaskGroup() as group:
            for name in ["a"] * 20 + ["b"]:
                group.create_task(work(name))
        assert len(order) == 21 and "b" in order[:3]

    asyncio.run(scenario())


def test_waiting_limit_does_not_cut_a_started_calculation() -> None:
    async def scenario() -> None:
        slots = ComputeSlots(1, 1, 0.02)
        async with slots.hold("a"):
            await asyncio.sleep(0.1)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "name", ["compute_concurrency", "compute_concurrency_per_location", "compute_wait_seconds"]
)
def test_settings_reject_zero(name: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{name: 0})


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_settings_reject_endless_wait(value: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(compute_wait_seconds=value)


def test_default_leaves_room_for_another_location() -> None:
    settings = make_settings()
    assert settings.compute_concurrency_per_location < settings.compute_concurrency


# ── HTTP ──


class Site:
    """DB 의존성에서 멈춰 계산이 오래 걸리는 것처럼 만든 앱."""

    def __init__(self, app: FastAPI, client: TestClient, pool: ThreadPoolExecutor) -> None:
        self.app, self.client, self.pool = app, client, pool
        self.finish = Event()
        self.error: Exception | None = None
        self.running = self.most = self.started = 0
        self._lock = Lock()
        app.dependency_overrides[get_db] = self._work

    def _work(self) -> None:
        with self._lock:
            self.started += 1
            self.running += 1
            self.most = max(self.most, self.running)
        try:
            assert self.finish.wait(20)
            if self.error is not None:
                raise self.error
        finally:
            with self._lock:
                self.running -= 1

    def post(self, ip: str, path: str = BASKET) -> Any:
        """본문이 비어, 자리를 얻어 계산까지 가면 422다."""
        return self.client.post(path, json={}, headers={"X-Internal-Key": KEY, "X-Client-IP": ip})

    def send(self, ip: str, path: str = BASKET) -> "Future[Any]":
        return self.pool.submit(self.post, ip, path)

    def wait_running(self, count: int) -> None:
        until = time.monotonic() + 10
        while self.running != count:
            assert time.monotonic() < until, f"{self.running}건이 돈다"
            time.sleep(0.005)

    def patience(self, seconds: float) -> None:
        self.app.state.compute_limit.slots.wait_seconds = seconds


@pytest.fixture
def site(app_factory: Callable[..., FastAPI]) -> Iterator[Site]:
    app = app_factory(internal_api_key=SecretStr(KEY))
    with (
        TestClient(app, raise_server_exceptions=False) as client,
        ThreadPoolExecutor(32) as pool,  # 보낸 요청이 끝난 뒤에 앱을 닫는다
    ):
        created = Site(app, client, pool)
        try:
            yield created
        finally:
            created.finish.set()


def test_one_location_uses_one_slot_and_others_still_calculate(site: Site) -> None:
    site.patience(0.1)
    first = site.send(A)
    site.wait_running(1)
    refused = site.post(A, CHECK)  # 두 경로가 자리를 나눠 쓴다
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "1"
    assert refused.headers["Cache-Control"] == "no-store"
    error = refused.json()["error"]
    assert error["code"] == "RATE_LIMITED" and error["details"] == []
    assert error["request_id"] == refused.headers["X-Request-ID"]
    other = site.send(B)
    site.wait_running(2)
    assert site.post(C).status_code == 429  # 전체 자리가 찼다
    assert site.started == 2  # 막힌 요청은 DB에 닿지 않는다
    site.finish.set()
    assert [first.result().status_code, other.result().status_code] == [422, 422]
    assert [site.post(ip).status_code for ip in (A, B, C)] == [422] * 3


def test_default_retry_after(site: Site) -> None:
    site.patience(2.5)
    first = site.send(A)
    site.wait_running(1)
    assert site.post(A).headers["Retry-After"] == "3"
    site.finish.set()
    assert first.result().status_code == 422


def test_waiting_requests_hold_no_thread(site: Site) -> None:
    site.patience(20)
    portal = site.client.portal
    assert portal is not None

    def two_threads() -> None:
        anyio.to_thread.current_default_thread_limiter().total_tokens = 2

    portal.call(two_threads)
    sent = [site.send(A) for _ in range(15)]
    site.wait_running(1)
    until = time.monotonic() + 10
    window = site.app.state.compute_limit.window
    while len(window._hits.get(A, ())) < 15:
        assert time.monotonic() < until
        time.sleep(0.005)
    # 스레드가 둘뿐이고 하나는 계산 중이다. 기다리는 14건이 하나라도 쥐면 답하지 못한다
    assert site.pool.submit(site.client.get, "/health/live").result(5).status_code == 200
    assert site.started == 1
    site.finish.set()
    assert {f.result().status_code for f in sent} == {422}
    assert site.most == 1


@pytest.mark.parametrize("error", [RuntimeError(), TimeoutError()])
def test_failed_calculation_gives_its_slot_back(site: Site, error: Exception) -> None:
    """계산이 낸 오류는 시간 초과라도 429가 아니라 500이다."""
    site.patience(0.1)
    site.error = error
    site.finish.set()
    assert [site.post(A).status_code for _ in range(4)] == [500] * 4
    site.error = None
    assert site.post(A).status_code == 422


# ── 본문을 천천히 보내거나 도중에 끊긴 요청 ──


class RawCall:
    """본문을 조각으로 보내는 요청 하나. TestClient는 본문을 한 번에 보낸다."""

    def __init__(self, app: FastAPI, ip: str) -> None:
        self.messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.asked_more = asyncio.Event()  # 보낸 것을 다 받고 다음 조각을 기다린다
        self.sent: list[Any] = []
        headers = {"content-type": "application/json", "x-internal-key": KEY, "x-client-ip": ip}
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": BASKET,
            "raw_path": BASKET.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
        }

        async def receive() -> dict[str, Any]:
            if self.messages.empty():
                self.asked_more.set()
            return await self.messages.get()

        async def send(message: Any) -> None:
            self.sent.append(message)

        self.task = asyncio.ensure_future(app(scope, receive, send))

    def chunk(self, body: bytes, more: bool) -> None:
        self.messages.put_nowait({"type": "http.request", "body": body, "more_body": more})

    def disconnect(self) -> None:
        self.messages.put_nowait({"type": "http.disconnect"})

    async def status(self) -> int:
        async with asyncio.timeout(10):
            await self.task
        return int(self.sent[0]["status"])


@asynccontextmanager
async def _cleaned(calls: list[RawCall]) -> AsyncGenerator[None]:
    """검사가 실패해도 남은 요청을 끝내, 멈추지 않고 실패한다."""
    try:
        yield
    finally:
        for call in calls:
            call.task.cancel()
        await asyncio.gather(*(call.task for call in calls), return_exceptions=True)


@pytest.mark.parametrize("ending", ["rest", "disconnect"])
def test_slow_body_holds_no_slot(app_factory: Callable[..., FastAPI], ending: str) -> None:
    app = app_factory(internal_api_key=SecretStr(KEY))
    app.dependency_overrides[get_db] = lambda: None
    limit = app.state.compute_limit
    limit.slots.wait_seconds = 5  # 느린 환경의 정상 요청은 통과하고, 자리를 쥐는 회귀는 5초에 429다

    async def scenario() -> None:
        slow = [RawCall(app, ip) for ip in (A, B, A)]
        quick = RawCall(app, A)
        async with _cleaned([*slow, quick]):
            for call in slow:
                call.chunk(b"{", True)
            async with asyncio.timeout(10):
                for call in slow:
                    await call.asked_more.wait()
            assert sum(len(hits) for hits in limit.window._hits.values()) >= 3  # 본문 전에 센다
            quick.chunk(b"{}", False)
            assert await quick.status() == 422
            for call in slow:
                if ending == "rest":
                    call.chunk(b"}", False)
                else:
                    call.disconnect()
            expected = 422 if ending == "rest" else 400
            assert [await call.status() for call in slow] == [expected] * 3
            await _free(limit.slots, 2)

    asyncio.run(scenario())


def test_request_abandoned_while_waiting_is_not_calculated(
    app_factory: Callable[..., FastAPI],
) -> None:
    app = app_factory(internal_api_key=SecretStr(KEY))
    calculated: list[int] = []
    app.dependency_overrides[get_db] = lambda: calculated.append(1)
    limit = app.state.compute_limit
    limit.slots.wait_seconds = 10

    async def scenario() -> None:
        gone, kept = [RawCall(app, A) for _ in range(3)], RawCall(app, A)
        async with _cleaned([*gone, kept]):
            mine = limit.location(Headers({"X-Internal-Key": KEY, "X-Client-IP": A}))
            async with limit.slots.hold(mine):
                for call in (*gone, kept):
                    call.chunk(b"{}", False)
                async with asyncio.timeout(10):
                    while len(limit.window._hits.get(mine, ())) < 4:
                        await asyncio.sleep(0)
                for call in gone:
                    call.disconnect()
            assert [await call.status() for call in gone] == [400] * 3
            assert await kept.status() == 422  # 이어져 있는 요청은 끊긴 것으로 보지 않는다
            assert len(calculated) == 1
            await _free(limit.slots, 2)

    asyncio.run(scenario())
