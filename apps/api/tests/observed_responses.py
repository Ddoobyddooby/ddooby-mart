"""테스트 세션 동안 앱이 실제로 낸 (메서드, 경로 템플릿, status)를 모은다 (Q01-F 확장).

tests/conftest.py가 import할 때 FastAPI.__call__을 감싼다. 테스트가 만드는 모든 앱(TestClient)에
적용되며 응답·동작은 바꾸지 않는다. 매칭되지 않은 경로(scope["route"] 없음)는 기록하지
않는다. 대조는 tests/test_zz_declared_responses.py.
"""

import json
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from starlette.types import Message, Receive, Scope, Send

# (메서드, 요청 경로, 매칭된 라우트의 경로 템플릿, status). FastAPI 0.166의 포함 라우터는
# scope["route"]에 접두어 없는 템플릿을 남기므로, 전체 템플릿은 대조할 때 요청 경로로 고른다.
Observation = tuple[str, str, str, int]

_lock = threading.Lock()
_observed: set[Observation] = set()
_narrowed = False  # -k·노드 지정 등으로 일부만 실행했는지(tests/conftest.py가 표시)
_finished: set[str] = set()  # teardown까지 끝난 테스트 nodeid(tests/conftest.py가 기록)
_sinks: list[set[Observation]] = []  # recording() 안에서만 따로 모은다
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
                item = (str(scope["method"]).lower(), app_path(scope), path, statuses[0])
                _observed.add(item)
                for sink in _sinks:
                    sink.add(item)


def app_path(scope: Scope) -> str:
    """요청 경로에서 ASGI root_path(프록시 접두어)를 세그먼트 경계에서 뗀 경로(Q01-F S3-2)."""
    path = str(scope["path"])
    root = str(scope.get("root_path") or "").rstrip("/")
    if root and (path == root or path.startswith(root + "/")):
        return path[len(root) :] or "/"
    return path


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


@contextmanager
def recording() -> Generator[set[Observation]]:
    """이 블록 안에서 관찰한 것만 따로 모은다(세션 전체 기록은 그대로)."""
    sink: set[Observation] = set()
    with _lock:
        _sinks.append(sink)
    try:
        yield sink
    finally:
        with _lock:
            # 값 비교(list.remove)가 아니라 객체 동일성으로 뗀다. 중첩 recording()에서 내용이 같은
            # 다른 세트를 떼지 않게 한다(Q01-F 재리뷰 1 S3-4)
            _sinks[:] = [other for other in _sinks if other is not sink]


def active_recordings() -> int:
    with _lock:
        return len(_sinks)


def mark_finished(nodeid: str) -> None:
    with _lock:
        _finished.add(nodeid)


def finished() -> set[str]:
    with _lock:
        return set(_finished)


# ── 대조(tests/test_zz_declared_responses.py) ──

SNAPSHOT = Path(__file__).resolve().parents[3] / "packages" / "api-client" / "openapi.json"
ADMIN = "/api/v1/admin"
ROUTE_SPECIFIC = {400, 404, 409}  # 경로별 선언. 401·403·422·500·503은 공통·관리자 묶음 선언

Operation = tuple[str, str]


def snapshot() -> dict[str, Any]:
    spec: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return spec


def admin_observations(
    spec: dict[str, Any], observations: set[Observation] | None = None
) -> dict[Operation, set[int]]:
    """관찰을 OpenAPI 동작(메서드, 전체 경로 템플릿)별로 묶는다. 관리자 경로만."""
    templates = [
        (path, re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$"))
        for path in spec["paths"]
        if path.startswith(ADMIN)
    ]
    grouped: dict[Operation, set[int]] = {}
    for method, path, leaf, status in observed() if observations is None else observations:
        found = [
            t
            for t, pattern in templates
            if pattern.match(path) and t.endswith(leaf) and method in spec["paths"][t]
        ]
        if not found:
            continue  # 관리자 경로가 아니거나 테스트 전용 경로
        assert len(found) == 1, (method, path, found)
        grouped.setdefault((method, found[0]), set()).add(status)
    return grouped


def declared(spec: dict[str, Any], op: Operation) -> set[int]:
    method, path = op
    return {int(code) for code in spec["paths"][path][method]["responses"]}


Finding = tuple[str, str, int]  # (메서드, OpenAPI 경로, status)


def undeclared(spec: dict[str, Any], grouped: dict[Operation, set[int]]) -> list[Finding]:
    """관찰했지만 선언하지 않은 4xx."""
    return sorted(
        (method, path, status)
        for (method, path), statuses in grouped.items()
        for status in statuses
        if status >= 400 and status not in declared(spec, (method, path))
    )


def unobserved(spec: dict[str, Any], grouped: dict[Operation, set[int]]) -> list[Finding]:
    """경로별로 선언했지만 관찰하지 않은 400·404·409."""
    return sorted(
        (method, path, status)
        for path, methods in spec["paths"].items()
        if path.startswith(ADMIN)
        for method in methods
        for status in declared(spec, (method, path)) & ROUTE_SPECIFIC
        if status not in grouped.get((method, path), set())
    )
