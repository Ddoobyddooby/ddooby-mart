"""응답 기록기(tests/observed_responses.py)의 경로 대조 (Q01-F 리뷰 S3-2).

프록시 접두어(ASGI root_path)가 붙은 관리자 요청도 접두어 없는 요청과 같은 OpenAPI 동작으로 묶이고,
선언 누락을 검출하는지 확인한다.
"""

import copy
from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests import observed_responses as obs

PRICES = "/api/v1/admin/prices"


def test_root_path_prefixed_admin_response_is_grouped(app_factory: Callable[..., FastAPI]) -> None:
    app = app_factory()
    spec = obs.snapshot()
    with obs.recording() as prefixed, TestClient(app, root_path="/shop") as client:
        assert client.get(f"/shop{PRICES}").status_code == 401
    with obs.recording() as plain, TestClient(app) as client:
        assert client.get(PRICES).status_code == 401
    assert {(m, p, s) for m, p, _, s in prefixed} == {("get", PRICES, 401)}
    assert obs.admin_observations(spec, prefixed) == {("get", PRICES): {401}}
    assert obs.admin_observations(spec, plain) == obs.admin_observations(spec, prefixed)
    assert prefixed <= obs.observed()  # 세션 기록에도 접두어를 뗀 경로로 들어간다


def test_undeclared_status_on_prefixed_request_is_detected(
    app_factory: Callable[..., FastAPI],
) -> None:
    spec = copy.deepcopy(obs.snapshot())
    del spec["paths"][PRICES]["get"]["responses"]["401"]
    with obs.recording() as seen, TestClient(app_factory(), root_path="/shop") as client:
        assert client.get(f"/shop{PRICES}").status_code == 401
    assert obs.undeclared(spec, obs.admin_observations(spec, seen)) == [("get", PRICES, 401)]
    assert obs.undeclared(obs.snapshot(), obs.admin_observations(obs.snapshot(), seen)) == []


def test_app_path_strips_root_path_on_segment_boundary() -> None:
    def scope(path: str, root: str) -> dict[str, object]:
        return {"path": path, "root_path": root}

    assert obs.app_path(scope("/shop/api/v1", "/shop")) == "/api/v1"
    assert obs.app_path(scope("/shop", "/shop/")) == "/"
    assert obs.app_path(scope("/shopping/api", "/shop")) == "/shopping/api"
    assert obs.app_path(scope("/api/v1", "")) == "/api/v1"
