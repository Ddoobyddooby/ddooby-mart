"""DB 스키마 상수. migration(supabase/migrations)의 CHECK와 같은 값이다.

API 검증(T06~T08)은 이 상수를 쓴다. 값이 migration과 어긋나지 않는지는
tests/db/test_contract.py가 실제 DB 카탈로그와 대조한다.
"""

from typing import Final

APP_SCHEMA: Final = "app"
API_GROUP_ROLE: Final = "app_api"

# 원 단위 금액 상한(포함). 0 < 금액 <= MAX_PRICE_WON. 2026-12-11 사용자 결정.
# API Won 타입은 그대로 두고 가격 입력 API 검증(T08)에서 이 값을 적용한다.
MAX_PRICE_WON: Final = 99_999_999

PRICE_TYPES: Final = ("REGULAR", "PROMOTION", "MEMBER", "CARD", "BULK", "MULTIBUY", "CLEARANCE")
PRODUCT_TYPES: Final = ("STANDARD", "FRESH")
# 수량 단위: ea=개, bunch=단, net=망, pack=팩
QUANTITY_UNITS: Final = ("g", "kg", "mL", "L", "ea", "bunch", "net", "pack")
BASE_UNITS: Final = ("g", "mL", "ea")
PRICE_SOURCE_TYPES: Final = ("MANUAL", "BULK_IMPORT", "FLYER", "RECEIPT", "PRICE_TAG")

# 바코드 원본 허용 길이(EAN-8, UPC-A, EAN-13, GTIN-14). 정규화는 GTIN-14 왼쪽 0 채움.
GTIN_RAW_LENGTHS: Final = (8, 12, 13, 14)

IDEMPOTENCY_KEY_PATTERN: Final = r"^[A-Za-z0-9._:-]{8,128}$"
