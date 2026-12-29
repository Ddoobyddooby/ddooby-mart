"""공개 계산 경로의 요청 빈도 제한(contract 5.23).

- 접속 위치마다 최근 60초에 60건. `RateLimitedRoute`를 쓰는 경로가 한도를 나눠 쓴다
- 라우트가 정해진 뒤, 본문을 읽기 전에 센다. 주소 문자열을 따로 견주지 않으므로 표기를 바꿔
  피할 수 없고, 의존성과 달리 깨진 JSON도 센다
- 프로세스 메모리에만 둔다. 상태는 앱마다 따로다(`create_app`). IP는 로그에 남기지 않는다
"""

import logging
import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Coroutine
from ipaddress import ip_address
from threading import Lock
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.datastructures import Headers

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


class ComputeLimit:
    """앱 하나의 제한 상태. `app.state.compute_limit`에 둔다."""

    def __init__(self, settings: Settings) -> None:
        self._key = internal_key(settings)
        self.window = SlidingWindow()

    def location(self, headers: Headers) -> str:
        if self._key is None or not key_matches(headers.get(INTERNAL_KEY_HEADER), self._key):
            return DIRECT
        try:
            return normalize_ip(ip_address(headers.get(CLIENT_IP_HEADER, "")))
        except ValueError:
            return normalize_ip(None)

    def check(self, request: Request) -> None:
        wait = self.window.hit(self.location(request.headers))
        if wait is not None:
            logger.warning("rate_limited request_id=%s", get_request_id(request))
            raise AppError(
                429, "RATE_LIMITED", DEFAULT_MESSAGES[429], headers={"Retry-After": str(wait)}
            )


class RateLimitedRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def limited(request: Request) -> Response:
            limit: ComputeLimit = request.app.state.compute_limit
            limit.check(request)
            return await handler(request)

        return limited
