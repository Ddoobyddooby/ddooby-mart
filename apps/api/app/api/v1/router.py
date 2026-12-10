"""/api/v1 라우터 골격. 도메인 라우터는 T06 이후 app/modules/<모듈>/router.py에서 가져와 붙인다."""

from fastapi import APIRouter

API_V1_PREFIX = "/api/v1"

api_router = APIRouter(prefix=API_V1_PREFIX)
