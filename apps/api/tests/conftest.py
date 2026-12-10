from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app

# 아무것도 듣지 않는 포트. 실제 psycopg 연결 실패 경로를 확인하는 데 쓴다.
UNREACHABLE_DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:9/postgres"


def make_settings(**overrides: object) -> Settings:
    # .env 파일·셸 환경변수의 영향을 받지 않도록 테스트 값만으로 만든다.
    values: dict[str, object] = {"database_url": None, "cors_allowed_origins": ""}
    values.update(overrides)
    return Settings.model_validate(values)


@pytest.fixture
def app_factory() -> Callable[..., FastAPI]:
    def factory(**overrides: object) -> FastAPI:
        return create_app(make_settings(**overrides))

    return factory


@pytest.fixture
def client(app_factory: Callable[..., FastAPI]) -> Iterator[TestClient]:
    with TestClient(app_factory(database_url=SecretStr(UNREACHABLE_DATABASE_URL))) as c:
        yield c
