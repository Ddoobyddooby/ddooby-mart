"""공개 계산 경로의 요청 빈도와 동시 계산 수 제한(contract 5.23).

- 접속 위치마다 최근 60초에 60건. `RateLimitedRoute`를 쓰는 경로가 한도를 나눠 쓴다
- 라우트가 정해진 뒤, 본문을 읽기 전에 센다. 주소 문자열을 따로 견주지 않으므로 표기를 바꿔
  피할 수 없고, 의존성과 달리 깨진 JSON도 센다
- 빈도를 통과하고 본문을 다 받은 뒤 자리를 얻어 계산한다. 본문을 보내는 동안에는
  쥐지 않는다. 계산은 파이썬 코드라 동시에 돌수록 그 사이의 다른 조회가
  모두 늦어진다(스레드나 DB 연결을 늘려도 같다). 자리는 이벤트 루프에서 기다려 스레드를 쥐지 않는다
- 프로세스 메모리에만 둔다. 상태는 앱마다 따로다(`create_app`). IP는 로그에 남기지 않는다
"""

import asyncio
import logging
import math
import time
from collections import OrderedDict, deque
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from ipaddress import ip_address
from threading import Lock
from typing import Any
from weakref import WeakValueDictionary

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect

from app.core.config import Settings
from app.core.errors import DEFAULT_MESSAGES, AppError
from app.core.internal import INTERNAL_KEY_HEADER, internal_key, key_matches, normalize_ip
from app.core.request_id import get_request_id

logger = logging.getLogger(__name__)

CLIENT_IP_HEADER = "X-Client-IP"
LIMIT = 60
WINDOW_SECONDS = 60
MAX_LOCATIONS = 10_000
DIRECT = "direct"  # 웹 서버를 거치지 않은 호출. 웹 사용자의 한도와 섞이지 않는다


class SlidingWindow:
    """위치마다 최근 WINDOW_SECONDS초에 LIMIT건."""

    def __init__(
        self, clock: Callable[[], float] = time.monotonic, max_locations: int = MAX_LOCATIONS
    ) -> None:
        self.clock = clock
        self._max_locations = max_locations
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()  # 오래 쓰지 않은 위치가 앞
        self._lock = Lock()

    def hit(self, location: str) -> int | None:
        """1건을 센다. 한도를 넘으면 세지 않고 다시 할 수 있을 때까지의 초를 준다."""
        with self._lock:
            now = self.clock()
            hits = self._hits.setdefault(location, deque())
            # 막힌 요청도 최근에 쓴 것이다. 계속 두드리는 위치가 상한 때문에 풀리지 않는다
            self._hits.move_to_end(location)
            while hits and now - hits[0] >= WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= LIMIT:
                return max(1, math.ceil(WINDOW_SECONDS - (now - hits[0])))
            hits.append(now)
            if len(self._hits) > self._max_locations:
                self._hits.popitem(last=False)
            return None

    def __len__(self) -> int:
        return len(self._hits)


class ComputeSlots:
    """동시에 도는 계산 수. 이벤트 루프 하나에서만 쓴다.

    위치의 자리를 먼저, 전체의 자리를 나중에 얻는다. 한 위치가 아무리 많이 보내도 전체 줄에는
    자기 몫만큼만 서므로 다른 위치의 차례를 밀어내지 못한다.
    """

    def __init__(self, total: int, per_location: int, wait_seconds: float) -> None:
        self._total = asyncio.Semaphore(total)
        self._per_location = per_location
        self.wait_seconds = wait_seconds
        # 계산하거나 기다리는 요청이 있는 동안만 남는다
        self._locations: WeakValueDictionary[str, asyncio.Semaphore] = WeakValueDictionary()

    @asynccontextmanager
    async def hold(self, location: str) -> AsyncGenerator[None]:
        """자리를 얻어 쥔다. 오류나 취소로 끝나도 놓는다. 제때 얻지 못하면 TimeoutError."""
        mine = self._locations.setdefault(location, asyncio.Semaphore(self._per_location))
        async with asyncio.timeout(self.wait_seconds) as waiting, mine, self._total:
            waiting.reschedule(None)  # 기다린 시간만 잰다. 시작한 계산은 끊지 않는다
            yield

    def __len__(self) -> int:
        return len(self._locations)


class ComputeLimit:
    """앱 하나의 제한 상태. `app.state.compute_limit`에 둔다."""

    def __init__(self, settings: Settings) -> None:
        self._key = internal_key(settings)
        self.window = SlidingWindow()
        self.slots = ComputeSlots(
            settings.compute_concurrency,
            settings.compute_concurrency_per_location,
            settings.compute_wait_seconds,
        )

    def location(self, headers: Headers) -> str:
        if self._key is None or not key_matches(headers.get(INTERNAL_KEY_HEADER), self._key):
            return DIRECT
        try:
            return normalize_ip(ip_address(headers.get(CLIENT_IP_HEADER, "")))
        except ValueError:
            return normalize_ip(None)

    def count(self, request: Request) -> str:
        """1건을 세고 위치를 준다. 한도를 넘으면 429."""
        location = self.location(request.headers)
        wait = self.window.hit(location)
        if wait is not None:
            raise self._refuse("rate_limited", request, wait)
        return location

    @asynccontextmanager
    async def slot(self, request: Request, location: str) -> AsyncGenerator[None]:
        """계산할 자리를 쥔다. 제때 얻지 못하면 429."""
        started = False
        try:
            async with self.slots.hold(location):
                started = True
                yield
        except TimeoutError:
            if started:
                raise  # 계산이 낸 오류다
            wait = max(1, math.ceil(self.slots.wait_seconds))
            raise self._refuse("compute_busy", request, wait) from None

    def _refuse(self, event: str, request: Request, wait: int) -> AppError:
        logger.warning("%s request_id=%s", event, get_request_id(request))
        return AppError(
            429, "RATE_LIMITED", DEFAULT_MESSAGES[429], headers={"Retry-After": str(wait)}
        )


class RateLimitedRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def limited(request: Request) -> Response:
            limit: ComputeLimit = request.app.state.compute_limit
            location = limit.count(request)
            try:
                await request.body()  # 요청에 남아 handler가 다시 받지 않는다
                async with limit.slot(request, location):
                    # 기다리는 사이 화면이 버린 요청은 계산하지 않는다
                    if await request.is_disconnected():
                        raise ClientDisconnect
                    return await handler(request)
            except ClientDisconnect:
                # handler가 본문을 받다가 끊겼을 때와 같은 답. 받을 사람이 없어 기록용이다
                raise HTTPException(400) from None

        return limited
