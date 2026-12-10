"""FastAPI 앱 진입점. 실행: `uv run uvicorn app.main:app --port 8000`"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import health
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import COMMON_ERROR_RESPONSES, register_error_handlers
from app.core.request_id import REQUEST_ID_HEADER, request_id_middleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="ddooby-mart API",
        version="0.1.0",
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url=None,
        # 모든 경로에 공통 오류 응답(ErrorResponse)을 선언한다. FastAPI 기본 422 스키마를 대체.
        responses=COMMON_ERROR_RESPONSES,
    )

    # 의존성(Depends(get_settings))도 이 앱에 넘긴 설정을 보게 한다.
    app.dependency_overrides[get_settings] = lambda: settings

    register_error_handlers(app)
    app.middleware("http")(request_id_middleware)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
            expose_headers=[REQUEST_ID_HEADER],
        )

    app.include_router(health.router)
    app.include_router(api_router)
    return app


app = create_app()
