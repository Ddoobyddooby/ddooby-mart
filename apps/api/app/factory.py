"""앱 팩터리. import해도 부수 효과가 없다(설정을 읽거나 앱을 만들지 않는다).

런타임 진입점 `app.main`은 이 함수로 환경 설정을 읽어 앱을 만든다. OpenAPI 스냅숏
내보내기(`app.cli.export_openapi`)는 `app.main`이 아니라 이 모듈만 import해 머신 설정의
영향을 받지 않는다(T10 리뷰 S2-1).
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import health
from app.api.v1.router import ADMIN_PREFIX, API_V1_PREFIX, INTERNAL_PREFIX, api_router
from app.core.cache_control import NoStoreMiddleware
from app.core.config import Settings, get_settings
from app.core.errors import (
    COMMON_ERROR_RESPONSES,
    UnhandledErrorMiddleware,
    register_error_handlers,
)
from app.core.rate_limit import ComputeLimit
from app.core.request_id import REQUEST_ID_HEADER, RequestIDMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="ddooby-mart API",
        version="0.1.0",
        # None이면 경로를 만들지 않아 다른 없는 경로처럼 404다. app.openapi()는 그대로 동작한다
        openapi_url="/openapi.json" if settings.api_docs_enabled else None,
        docs_url="/docs" if settings.api_docs_enabled else None,
        redoc_url=None,
        # 모든 경로에 공통 오류 응답(ErrorResponse)을 선언한다. FastAPI 기본 422 스키마를 대체.
        responses=COMMON_ERROR_RESPONSES,
    )

    # 의존성(Depends(get_settings))도 이 앱에 넘긴 설정을 보게 한다.
    app.dependency_overrides[get_settings] = lambda: settings

    app.state.compute_limit = ComputeLimit(settings)

    register_error_handlers(app)

    # 미들웨어는 나중에 추가한 것이 바깥이다. 바깥 → 안쪽:
    #   RequestID → CORS → NoStore → UnhandledError → (FastAPI 예외 처리) → 라우터
    # - UnhandledError가 CORS 안쪽이라 허용 Origin의 500에도 CORS 헤더가 붙는다.
    # - RequestID가 가장 바깥이라 CORS preflight 응답에도 X-Request-ID가 붙는다.
    app.add_middleware(UnhandledErrorMiddleware)
    # 관리자 경로는 성공·오류(500 포함) 모두 no-store. UnhandledError 바깥이라 그 500에도 붙는다.
    # 공개 행사 목록도 같다: 종료·철회된 가격이 캐시에 남지 않게(T21).
    # 가격 체크(T25)는 입력한 금액에 대한 답이라 성공·오류(404·405·422·503) 모두.
    # 장바구니 총액(T33)도 담은 상품에 대한 답이라 같다.
    # 관심 상품 조회(T34)도 기기에 저장한 상품에 대한 답이라 같다.
    # 공개 검색(T22)은 목록 경로만. 상품 상세·바코드 조회(T07)의 캐시 헤더는 바꾸지 않는다.
    # 마트 일반가(T26)는 /stores/{id}/prices만. /stores·/stores/{id}(T06)의 헤더는 그대로다.
    # 행사 상세(T26 /promotions/{id})는 위 /promotions 접두사에 들어 있다
    app.add_middleware(
        NoStoreMiddleware,
        prefixes=[
            ADMIN_PREFIX,
            INTERNAL_PREFIX,
            f"{API_V1_PREFIX}/promotions",
            f"{API_V1_PREFIX}/price-check",
            f"{API_V1_PREFIX}/basket-comparison",
        ],
        exact=[f"{API_V1_PREFIX}/products", f"{API_V1_PREFIX}/products/lookup"],
        patterns=[
            rf"{API_V1_PREFIX}/products/(?!barcode/)[^/]+/(prices|history)",
            rf"{API_V1_PREFIX}/stores/[^/]+/prices",
        ],
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            # 웹 프록시의 ALLOWED_METHODS(apps/web/src/lib/api-proxy.ts)와 같다
            allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
            expose_headers=[REQUEST_ID_HEADER],
        )
    app.add_middleware(RequestIDMiddleware)

    app.include_router(health.router)
    app.include_router(api_router)
    return app
