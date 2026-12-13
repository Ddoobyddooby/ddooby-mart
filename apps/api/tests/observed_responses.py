"""테스트 세션 동안 앱이 실제로 낸 (메서드, 경로 템플릿, status)를 모은다 (Q01-F 확장).

tests/conftest.py가 import할 때 FastAPI.__call__을 감싼다. 테스트가 만드는 모든 앱(TestClient)에
적용되며 응답·동작은 바꾸지 않는다. 매칭되지 않은 경로(scope["route"] 없음)는 기록하지
않는다. 대조는 tests/test_zz_declared_responses.py.
"""

import threading
from typing import Any

from fastapi import FastAPI
from starlette.types import Message, Receive, Scope, Send

# (메서드, 요청 경로, 매칭된 라우트의 경로 템플릿, status). FastAPI 0.166의 포함 라우터는
# scope["route"]에 접두어 없는 템플릿을 남기므로, 전체 템플릿은 대조할 때 요청 경로로 고른다.
Observation = tuple[str, str, str, int]

_lock = threading.Lock()
_observed: set[Observation] = set()
_narrowed = False  # -k·노드 지정 등으로 일부만 실행했는지(tests/conftest.py가 표시)
_original = FastAPI.__call__


async def _recording_call(self: FastAPI, scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] != "http":
        await _original(self, scope, receive, send)
        return
    statuses: list[int] = []

    async def capture(message: Message) -> None:
        if message["type"] == "http.response.start":
            statuses.append(int(message["status"]))
        await send(message)

    try:
        await _original(self, scope, receive, capture)
    finally:
        route: Any = scope.get("route")
        path = getattr(route, "path", None)
        if statuses and isinstance(path, str):
            with _lock:
                method = str(scope["method"]).lower()
                _observed.add((method, str(scope["path"]), path, statuses[0]))


def install() -> None:
    setattr(FastAPI, "__call__", _recording_call)  # noqa: B010 - 클래스 메서드 교체


def observed() -> set[Observation]:
    with _lock:
        return set(_observed)


def mark_narrowed() -> None:
    global _narrowed
    _narrowed = True


def narrowed() -> bool:
    return _narrowed
