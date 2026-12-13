import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from tests import observed_responses

observed_responses.install()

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


# ── CI 건너뜀 금지(T10) ──
# CI_FORBID_SKIPS=1이면 건너뛴 테스트가 1건이라도 있을 때 종료 코드를 실패로 바꾼다.
# 로컬 기본 동작(변수 없음)은 그대로다: DB·Auth 변수가 없으면 해당 테스트를 건너뛰고 통과.
_FORBID_SKIPS_ENV = "CI_FORBID_SKIPS"
_skipped: list[str] = []


def _forbid_skips() -> bool:
    return os.environ.get(_FORBID_SKIPS_ENV) == "1"


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when == "teardown":
        observed_responses.mark_finished(report.nodeid)
    # xfail도 outcome이 skipped로 기록되지만 건너뜀이 아니다.
    if report.skipped and not hasattr(report, "wasxfail"):
        _skipped.append(report.nodeid)


def pytest_collectreport(report: pytest.CollectReport) -> None:
    # 모듈 단위 skip(`pytest.skip(..., allow_module_level=True)`)은 수집 단계에서 기록된다.
    if report.skipped:
        _skipped.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if _forbid_skips() and _skipped and exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if _forbid_skips() and _skipped:
        terminalreporter.write_line(
            f"{_FORBID_SKIPS_ENV}=1: 건너뛴 테스트 {len(_skipped)}건 — 실패로 처리한다. "
            "필요한 TEST_* 환경변수가 모두 있는지 확인한다(docs/DEVELOPMENT.md 3절).",
            red=True,
        )


# ── 선언·관찰 대조(Q01-F) ──
# tests/observed_responses.py가 세션 동안 응답 status를 모으고,
# 대조 테스트(test_zz_declared_responses)는 수집이 끝난 뒤 맨 끝으로 옮긴다.
# "선언했으면 관찰" 쪽은 전체 실행에서만 의미가 있어, 범위를 좁힌 실행을 표시한다.
_TESTS_DIR = Path(__file__).parent
_COVERAGE_FILE = "test_zz_declared_responses.py"


def pytest_collection_modifyitems(config: pytest.Config) -> None:
    targets = {Path(str(arg).split("::")[0]).resolve() for arg in config.args}
    narrowed = (
        any("::" in str(arg) for arg in config.args)
        or not targets <= {_TESTS_DIR.resolve(), _TESTS_DIR.parent.resolve()}
        or bool(config.option.keyword)
        or bool(config.option.markexpr)
        or bool(getattr(config.option, "lf", False))
        or bool(getattr(config.option, "deselect", None))
    )
    if narrowed:
        observed_responses.mark_narrowed()


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    # 모든 pytest_collection_modifyitems(--ff·--nf 같은 재정렬 포함)가 끝난 뒤라 순서가 다시 바뀌지
    # 않는다(Q01-F S3-1). 대조 테스트를 맨 끝으로 옮긴다
    last = [item for item in session.items if item.path.name == _COVERAGE_FILE]
    session.items[:] = [i for i in session.items if i.path.name != _COVERAGE_FILE] + last


def pytest_deselected(items: list[pytest.Item]) -> None:
    if items:
        observed_responses.mark_narrowed()
