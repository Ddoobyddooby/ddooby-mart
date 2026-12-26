"""/api/v1 라우터 골격. 도메인 라우터는 T06 이후 app/modules/<모듈>/router.py에서 가져와 붙인다."""

from fastapi import APIRouter

from app.modules.admin.router import admin_api
from app.modules.category import router as category
from app.modules.collection import router as collection
from app.modules.extraction import router as extraction
from app.modules.login_attempt.router import internal_api
from app.modules.matching import router as matching
from app.modules.price import router as price
from app.modules.price_source import router as price_source
from app.modules.product import router as product
from app.modules.product_group import router as product_group
from app.modules.promotion import router as promotion
from app.modules.reference import router as reference
from app.modules.region import router as region
from app.modules.review import router as review
from app.modules.store import router as store
from app.modules.store_product import router as store_product

API_V1_PREFIX = "/api/v1"

api_router = APIRouter(prefix=API_V1_PREFIX)
# 관리자 라우터는 admin_api 묶음(라우터 단위 require_admin)에 붙인다. 공개 라우터는 인증 없음.
for module in (
    region,
    store,
    category,
    product_group,
    product,
    store_product,
    price_source,
    promotion,
    price,
    collection,
    extraction,
    matching,
    reference,
    review,
):
    admin_api.include_router(module.admin_router)
    api_router.include_router(module.public_router)
admin_api.include_router(extraction.usage_router)  # /admin/ai-usage (T14a)
admin_api.include_router(extraction.attempts_router)  # /admin/extraction-attempts (T19)
api_router.include_router(admin_api)
api_router.include_router(internal_api)  # 웹 서버 전용, OpenAPI에 없음 (T05-F)

ADMIN_PREFIX = f"{API_V1_PREFIX}/admin"
INTERNAL_PREFIX = f"{API_V1_PREFIX}/internal"
