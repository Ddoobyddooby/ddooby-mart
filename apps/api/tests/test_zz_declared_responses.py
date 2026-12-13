"""관리자 경로의 선언한 오류 status ↔ 테스트에서 실제로 관찰한 status 대조 (Q01-F 확장).

tests/observed_responses.py가 세션 동안 앱이 낸 (메서드, 경로, status)를 모은다. 이 파일은
tests/conftest.py가 수집 순서 맨 끝으로 옮긴다. 기준은 커밋된 packages/api-client/openapi.json이다
(contract:check가 앱과 같음을 보장한다).

- 관찰 ⊆ 선언: 테스트에서 관리자 경로가 낸 4xx는 그 동작에 선언돼 있어야 한다. 어떤 실행에서도 검사
- 선언 ⊆ 관찰: 경로별로 선언한 400·404·409(공통 401·403·422·500·503 제외)는 어떤 테스트에서든 한 번
  이상 관찰돼야 한다. 전체 실행 + DB 테스트가 돌 때만 의미가 있어 그 외에는 건너뛴다
한계: 테스트가 만든 상황만 본다(테스트가 없는 오류 경로는 "관찰 ⊆ 선언"으로 잡히지 않는다). 그
보완이 반대 방향이다. 공개 경로는 대상이 아니다.
"""

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from tests import observed_responses

SNAPSHOT = Path(__file__).resolve().parents[3] / "packages" / "api-client" / "openapi.json"
ADMIN = "/api/v1/admin"
ROUTE_SPECIFIC = {400, 404, 409}

Operation = tuple[str, str]


def _spec() -> dict[str, Any]:
    spec: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return spec


def _admin_observations(spec: dict[str, Any]) -> dict[Operation, set[int]]:
    """관찰을 OpenAPI 동작(메서드, 전체 경로 템플릿)별로 묶는다. 관리자 경로만."""
    templates = [
        (path, re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$"))
        for path in spec["paths"]
        if path.startswith(ADMIN)
    ]
    grouped: dict[Operation, set[int]] = {}
    for method, path, leaf, status in observed_responses.observed():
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


def _declared(spec: dict[str, Any], op: Operation) -> set[int]:
    method, path = op
    return {int(code) for code in spec["paths"][path][method]["responses"]}


def test_observed_admin_errors_are_declared() -> None:
    spec = _spec()
    undeclared = sorted(
        (method, path, status)
        for (method, path), statuses in _admin_observations(spec).items()
        for status in statuses
        if status >= 400 and status not in _declared(spec, (method, path))
    )
    assert undeclared == [], "테스트에서 관찰했지만 OpenAPI에 선언하지 않은 오류 status"


def test_declared_admin_errors_are_observed() -> None:
    if observed_responses.narrowed() or not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("전체 실행(DB 포함)에서만 검사한다")
    spec = _spec()
    observed = _admin_observations(spec)
    unobserved = sorted(
        (method, path, status)
        for path, methods in spec["paths"].items()
        if path.startswith(ADMIN)
        for method in methods
        for status in _declared(spec, (method, path)) & ROUTE_SPECIFIC
        if status not in observed.get((method, path), set())
    )
    assert unobserved == [], "선언했지만 어떤 테스트에서도 관찰하지 않은 오류 status"
