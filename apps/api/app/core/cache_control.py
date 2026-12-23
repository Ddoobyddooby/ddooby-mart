"""경로 접두사별 `Cache-Control: no-store`. 관리자 응답은 오류 응답까지 캐시하지 않는다."""

import re
from collections.abc import Sequence

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class NoStoreMiddleware:
    """prefixes: 그 경로와 하위 경로 모두. exact: 그 경로만(하위 경로는 그대로, T22 `/products`)."""

    def __init__(
        self,
        app: ASGIApp,
        prefixes: Sequence[str],
        exact: Sequence[str] = (),
        patterns: Sequence[str] = (),
    ) -> None:
        self.app = app
        self.prefixes = tuple(prefixes)
        self.patterns = tuple(re.compile(pattern) for pattern in patterns)
        self.exact = frozenset(exact)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not (
            path in self.exact
            or any(p.fullmatch(path) for p in self.patterns)
            or any(path == p or path.startswith(p + "/") for p in self.prefixes)
        ):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # 이미 no-store를 담은 값(예: 수집 이미지 바이트의 "private, no-store", T11)은 둔다
                if "no-store" not in headers.get("Cache-Control", "").lower():
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_no_store)
