"""상태 확인. 버전 prefix 밖(/health/*)에 두며 배포 플랫폼·모니터링이 호출한다."""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.db.health import DatabaseStatus, check_database

router = APIRouter(prefix="/health", tags=["health"])

DatabaseChecker = Callable[[], DatabaseStatus]


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyChecks(BaseModel):
    database: DatabaseStatus


class ReadyResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: ReadyChecks


def get_database_checker(
    settings: Annotated[Settings, Depends(get_settings)],
) -> DatabaseChecker:
    url = settings.database_url.get_secret_value() if settings.database_url else None
    return lambda: check_database(url)


@router.get("/live", summary="프로세스 생존 확인 (외부 의존성 확인 없음)")
def live() -> LiveResponse:
    return LiveResponse()


@router.get(
    "/ready",
    summary="요청 처리 준비 확인 (DB 읽기 전용 연결)",
    responses={503: {"model": ReadyResponse, "description": "의존성 준비 안 됨"}},
)
def ready(
    response: Response,
    checker: Annotated[DatabaseChecker, Depends(get_database_checker)],
) -> ReadyResponse:
    database = checker()
    ok = database is DatabaseStatus.OK
    response.status_code = 200 if ok else 503
    response.headers["Cache-Control"] = "no-store"
    return ReadyResponse(
        status="ok" if ok else "unavailable", checks=ReadyChecks(database=database)
    )
