"""상품 API (T07).

공개: GET /api/v1/products/{id}, /products/barcode/{code}(실효 활성 상품만).
공개 검색: GET /api/v1/products(T22, contract 5.16절).
관심 상품 조회: POST /api/v1/products/lookup(T34, contract 5.24절).
공개 가격 이력: GET /api/v1/products/{id}/history(T27, contract 5.20절).
공개 가격 체크: POST /api/v1/price-check(T25, contract 5.18절).
공개 장바구니 총액: POST /api/v1/basket-comparison(T33, contract 5.22절).
관리자: /api/v1/admin/products(+ 바코드·별칭 하위 자원).
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.core.errors import BAD_CURSOR, NOT_FOUND, AppError, ErrorDetail, error_responses
from app.core.fields import CODE_PATTERN, clean_text
from app.core.pagination import CursorPage, PageParams, page_params
from app.core.rate_limit import RateLimitedRoute
from app.db.connection import DB
from app.modules.product import basket_service, history_service, price_service, service
from app.modules.product.basket import BasketComparison, BasketRequest
from app.modules.product.checks import PriceCheck, PriceCheckRequest
from app.modules.product.history import Period, ProductHistory
from app.modules.product.prices import ProductPrices
from app.modules.product.schemas import (
    AliasCreate,
    AliasItem,
    BarcodeCreate,
    BarcodeItem,
    ProductAdmin,
    ProductAdminDetail,
    ProductCreate,
    ProductLookup,
    ProductLookupRequest,
    ProductPublic,
    ProductSearchItem,
    ProductSearchPage,
    ProductUpdate,
)

public_router = APIRouter(tags=["products"])
# 요청 1건의 계산이 무거운 경로. 접속 위치마다 한도를 나눠 쓴다(contract 5.23)
compute_router = APIRouter(route_class=RateLimitedRoute)
admin_router = APIRouter(prefix="/products", tags=["admin-products"])

RATE_LIMITED = (
    "접속 위치마다 60초에 60건을 넘거나 동시에 도는 계산이 많음. "
    "Retry-After초 뒤에 다시 (RATE_LIMITED)"
)
Q_MAX = 100
# 공개 검색어: 앞뒤 공백을 뺀 1~100자(contract 5.16). 원문 길이는 공백 여유만 더 받는다
PUBLIC_Q_RAW_MAX = 300


def search_text(
    q: Annotated[
        str | None,
        Query(max_length=Q_MAX, description="이름·브랜드 부분 일치(띄어쓰기·대소문자·전각 무시)"),
    ] = None,
) -> str | None:
    if q is None:
        return None
    try:
        return clean_text(q, "검색어", Q_MAX)
    except ValueError as exc:
        detail = ErrorDetail(loc=["query", "q"], message=str(exc), type="value_error")
        raise AppError(422, "VALIDATION_ERROR", "입력값이 올바르지 않습니다.", [detail]) from None


def public_search_text(
    q: Annotated[
        str | None,
        Query(
            max_length=PUBLIC_Q_RAW_MAX,
            description="상품 이름·브랜드·별칭·상품군 이름 또는 규격(1L 등), 바코드 숫자."
            " 앞뒤 공백을 뺀 1~100자. 비우면 조건 없음",
        ),
    ] = None,
) -> str | None:
    if q is None or not q.strip():
        return None
    return search_text(q.strip())


@public_router.get(
    "/products",
    response_model=ProductSearchPage,
    summary="상품 검색(가격 있는 상품 → 일치 정도 → 이름 순)",
    responses=error_responses(
        {
            400: "잘못되었거나 다른 조건의 커서 (BAD_REQUEST)",
            404: "없거나 비활성인 지역 (NOT_FOUND)",
        }
    ),
)
def search_products(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    region: Annotated[str, Query(pattern=CODE_PATTERN, description="지역 코드")],
    q: Annotated[str | None, Depends(public_search_text)],
    category: Annotated[
        str | None, Query(pattern=CODE_PATTERN, description="카테고리 코드")
    ] = None,
    group: Annotated[uuid.UUID | None, Query(description="상품군 id")] = None,
) -> ProductSearchPage:
    now = datetime.now(UTC)
    filters = {"q": q, "category": category, "group": group}
    body = service.search_public(db, region, filters, now, paging.cursor, paging.limit)
    return ProductSearchPage.model_validate(
        {**body, "items": [ProductSearchItem.model_validate(r) for r in body["items"]]}
    )


# 주소에 상품 id가 남지 않게 조회지만 POST다
@public_router.post(
    "/products/lookup",
    response_model=ProductLookup,
    summary="저장한 상품들의 지금 이름과 일반가 요약(저장하지 않음)",
    responses=error_responses({404: "없거나 비활성인 지역 (NOT_FOUND)"}),
)
def lookup_products(db: DB, body: ProductLookupRequest) -> ProductLookup:
    return ProductLookup.model_validate(
        service.lookup_public(db, body.region, body.product_ids, datetime.now(UTC))
    )


@public_router.get("/products/barcode/{code}", response_model=ProductPublic, summary="바코드 조회")
def get_product_by_barcode(
    db: DB, code: Annotated[str, Path(max_length=64, description="스캔·입력한 바코드")]
) -> ProductPublic:
    return ProductPublic.model_validate(service.get_public_by_barcode(db, code))


@public_router.get("/products/{product_id}", response_model=ProductPublic, summary="상품 상세")
def get_product(db: DB, product_id: uuid.UUID) -> ProductPublic:
    return ProductPublic.model_validate(service.get_public(db, product_id))


@admin_router.get(
    "",
    response_model=CursorPage[ProductAdmin],
    summary="상품 목록(관리자)",
    responses=error_responses({400: BAD_CURSOR}),
)
def admin_list_products(
    db: DB,
    paging: Annotated[PageParams, Depends(page_params)],
    q: Annotated[str | None, Depends(search_text)],
    category_id: Annotated[uuid.UUID | None, Query(description="카테고리 id 필터")] = None,
    group_id: Annotated[uuid.UUID | None, Query(description="상품군 id 필터")] = None,
    active: Annotated[bool | None, Query(description="활성 여부 필터")] = None,
) -> CursorPage[ProductAdmin]:
    filters = {"category_id": category_id, "group_id": group_id, "active": active, "q": q}
    rows, next_cursor = service.list_admin(db, filters, paging.cursor, paging.limit)
    return CursorPage(items=[ProductAdmin.model_validate(r) for r in rows], next_cursor=next_cursor)


@admin_router.post(
    "",
    response_model=ProductAdmin,
    status_code=status.HTTP_201_CREATED,
    summary="상품 추가",
    responses=error_responses({409: "같은 상품군에 같은 식별 정보의 상품 (CONFLICT)"}),
)
def admin_create_product(db: DB, body: ProductCreate) -> ProductAdmin:
    return ProductAdmin.model_validate(service.create(db, body))


@admin_router.get(
    "/{product_id}",
    response_model=ProductAdminDetail,
    summary="상품 상세(관리자)",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_get_product(db: DB, product_id: uuid.UUID) -> ProductAdminDetail:
    return ProductAdminDetail.model_validate(service.get_admin_detail(db, product_id))


@admin_router.patch(
    "/{product_id}",
    response_model=ProductAdminDetail,
    summary="상품 수정·비활성화",
    responses=error_responses(
        {404: NOT_FOUND, 409: "같은 상품군에 같은 식별 정보의 상품 (CONFLICT)"}
    ),
)
def admin_update_product(db: DB, product_id: uuid.UUID, body: ProductUpdate) -> ProductAdminDetail:
    return ProductAdminDetail.model_validate(service.update(db, product_id, body))


@admin_router.post(
    "/{product_id}/barcodes",
    response_model=BarcodeItem,
    status_code=status.HTTP_201_CREATED,
    summary="바코드 연결",
    responses=error_responses({404: NOT_FOUND, 409: "이미 다른 상품에 등록된 바코드 (CONFLICT)"}),
)
def admin_add_barcode(db: DB, product_id: uuid.UUID, body: BarcodeCreate) -> BarcodeItem:
    return BarcodeItem.model_validate(service.add_barcode(db, product_id, body))


@admin_router.delete(
    "/{product_id}/barcodes/{barcode_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="바코드 연결 해제",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_remove_barcode(db: DB, product_id: uuid.UUID, barcode_id: uuid.UUID) -> Response:
    service.remove_barcode(db, product_id, barcode_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_router.post(
    "/{product_id}/aliases",
    response_model=AliasItem,
    status_code=status.HTTP_201_CREATED,
    summary="별칭 추가",
    responses=error_responses({404: NOT_FOUND, 409: "이미 등록된 별칭 (CONFLICT)"}),
)
def admin_add_alias(db: DB, product_id: uuid.UUID, body: AliasCreate) -> AliasItem:
    return AliasItem.model_validate(service.add_alias(db, product_id, body))


@admin_router.delete(
    "/{product_id}/aliases/{alias_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="별칭 삭제",
    responses=error_responses({404: NOT_FOUND}),
)
def admin_remove_alias(db: DB, product_id: uuid.UUID, alias_id: uuid.UUID) -> Response:
    service.remove_alias(db, product_id, alias_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public_router.get(
    "/products/{id}/prices",
    response_model=ProductPrices,
    summary="지역별 상품 가격 비교",
    responses=error_responses({404: "없거나 비활성인 상품 또는 지역 (NOT_FOUND)"}),
)
def product_prices(
    db: DB,
    id: uuid.UUID,
    region: Annotated[str, Query(pattern=CODE_PATTERN, description="지역 코드")],
) -> ProductPrices:
    return price_service.get_prices(db, id, region, datetime.now(UTC))


@public_router.get(
    "/products/{id}/history",
    response_model=ProductHistory,
    summary="지역별 상품 가격 이력(확인한 날의 가격만)",
    responses=error_responses({404: "없거나 비활성인 상품 또는 지역 (NOT_FOUND)"}),
)
def product_history(
    db: DB,
    id: uuid.UUID,
    region: Annotated[str, Query(pattern=CODE_PATTERN, description="지역 코드")],
    period: Annotated[Period, Query(description="3m 최근 3개월, 1y 최근 1년")] = "3m",
) -> ProductHistory:
    return history_service.get_history(db, id, region, period, datetime.now(UTC))


@compute_router.post(
    "/price-check",
    response_model=PriceCheck,
    tags=["price-check"],
    summary="매장에서 본 가격을 같은 상품의 현재 일반가와 비교(저장하지 않음)",
    responses=error_responses(
        {404: "없거나 비활성인 상품 또는 지역 (NOT_FOUND)", 429: RATE_LIMITED}
    ),
)
def price_check(db: DB, body: PriceCheckRequest) -> PriceCheck:
    return price_service.check(db, body, datetime.now(UTC))


@compute_router.post(
    "/basket-comparison",
    response_model=BasketComparison,
    tags=["basket"],
    summary="담은 상품을 한 마트에서 모두 살 때의 마트별 총액(저장하지 않음)",
    responses=error_responses({404: "없거나 비활성인 지역 (NOT_FOUND)", 429: RATE_LIMITED}),
)
def basket_comparison(db: DB, body: BasketRequest) -> BasketComparison:
    return basket_service.compare_basket(db, body, datetime.now(UTC))


public_router.include_router(compute_router)
