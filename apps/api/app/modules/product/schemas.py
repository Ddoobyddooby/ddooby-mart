"""상품·바코드·별칭 스키마 (T07, docs/api/contract.md 상품 절).

규격 의미: 총 내용량 = quantity * pack_count. quantity는 낱개 하나의 내용량
(라면 120 g 5개 → quantity "120", quantity_unit "g", pack_count 5. 계란 30구 → "30" ea, 입수 1).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt
from pydantic_core import PydanticCustomError

from app.core.barcode import Barcode
from app.core.fields import (
    CODE_PATTERN,
    AttributeText,
    BaseQuantityIn,
    BaseUnit,
    CreateModel,
    LabelText,
    PatchModel,
    ProductName,
    QuantityIn,
    QuantityOut,
    ShortText,
    UtcTimestamp,
)
from app.core.money import DecimalStr, Won
from app.core.pagination import CursorPage
from app.modules.price_source.schemas import SourceType

ProductType = Literal["STANDARD", "FRESH"]
QuantityUnit = Literal["g", "kg", "mL", "L", "ea", "bunch", "net", "pack"]
Storage = Literal["REFRIGERATED", "FROZEN", "ROOM_TEMPERATURE"]
PACK_COUNT_MAX = 999
PackCount = Annotated[StrictInt, Field(ge=1, le=PACK_COUNT_MAX)]


class Attributes(BaseModel):
    """허용 키만(그 외 키는 422). 값이 없으면 키를 생략하거나 null(저장할 때 뺀다)."""

    model_config = ConfigDict(extra="forbid")

    grade: AttributeText | None = Field(default=None, description="등급. 예: 1++")
    variety: AttributeText | None = Field(default=None, description="품종. 예: 부사")
    storage: Storage | None = Field(default=None, description="보관 방식")

    def stored(self) -> dict[str, str]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class ProductCreate(CreateModel):
    group_id: uuid.UUID
    product_type: ProductType
    name: ProductName
    brand: ShortText | None = None
    manufacturer: ShortText | None = None
    origin: ShortText | None = None
    quantity: QuantityIn | None = Field(default=None, description="낱개 하나의 내용량")
    quantity_unit: QuantityUnit | None = None
    pack_count: PackCount = Field(default=1, description="입수(낱개 수). 1~999")
    base_quantity: BaseQuantityIn | None = Field(default=None, description="기준량 재정의")
    base_unit: BaseUnit | None = Field(default=None, description="기준 단위 재정의")
    attributes: Attributes = Field(default_factory=Attributes)


class ProductUpdate(PatchModel):
    """유형·규격·원산지·속성은 불변, 상품군은 같은 카테고리 안에서만.

    불변 필드를 보내면 422(extra forbid).
    """

    NULLABLE: ClassVar[frozenset[str]] = frozenset({"brand", "manufacturer"})

    name: ProductName | None = None
    brand: ShortText | None = None
    manufacturer: ShortText | None = None
    group_id: uuid.UUID | None = Field(default=None, description="같은 카테고리의 상품군만")
    active: StrictBool | None = None


class BarcodeCreate(CreateModel):
    code: Barcode = Field(description="공백·하이픈은 지운다. 숫자 8·12·13·14자리")


class AliasCreate(CreateModel):
    alias: LabelText


class BarcodeItem(BaseModel):
    id: uuid.UUID
    raw_code: str
    gtin: str
    created_at: datetime


class AliasItem(BaseModel):
    id: uuid.UUID
    alias: str
    created_at: datetime


class ProductAdmin(BaseModel):
    id: uuid.UUID
    group_id: uuid.UUID
    group_name: str
    category_id: uuid.UUID
    category_code: str
    product_type: ProductType
    name: str
    brand: str | None
    manufacturer: str | None
    origin: str | None
    quantity: QuantityOut | None
    quantity_unit: QuantityUnit | None
    pack_count: int
    base_quantity: QuantityOut | None
    base_unit: BaseUnit | None
    effective_base_quantity: QuantityOut
    effective_base_unit: BaseUnit
    attributes: dict[str, Any]
    active: bool
    created_at: datetime
    updated_at: datetime


class ProductAdminDetail(ProductAdmin):
    barcodes: list[BarcodeItem]
    aliases: list[AliasItem]


class ProductPublic(BaseModel):
    id: uuid.UUID
    group_id: uuid.UUID
    group_name: str
    category_code: str
    product_type: ProductType
    name: str
    brand: str | None
    manufacturer: str | None
    origin: str | None
    quantity: QuantityOut | None
    quantity_unit: QuantityUnit | None
    pack_count: int
    base_quantity: QuantityOut = Field(description="실효 기준량(상품 재정의 또는 카테고리)")
    base_unit: BaseUnit = Field(description="실효 기준 단위")
    attributes: dict[str, Any]
    barcodes: list[str] = Field(description="GTIN-14")


# ───────────────────────────── 공개 검색(T22, contract 5.16절) ─────────────────────────────


class RegularUnitPrice(BaseModel):
    value: DecimalStr = Field(
        description="기준량당 금액(소수 2자리). 단·망·팩 상품은 그 단위 1개당"
    )
    base_quantity: QuantityOut
    base_unit: QuantityUnit


class RegularSummary(BaseModel):
    """이 지역 일반가(REGULAR) 요약. 행사·회원·카드 가격은 섞지 않는다(BR-007)."""

    sale_price: Won = Field(description="비교 값이 가장 낮은 대표 기록의 판매가")
    unit_price: RegularUnitPrice
    quantity: QuantityOut = Field(
        description="그 가격 기록의 낱개 내용량(규격 없는 상품은 기록마다 다르다)"
    )
    quantity_unit: QuantityUnit = Field(description="그 가격 기록의 단위")
    pack_count: int = Field(description="그 가격 기록의 입수")
    store_count: int = Field(description="대표 일반가가 있는 마트 수")
    observed_at: UtcTimestamp = Field(description="그 대표 기록의 관측 시각")
    source_type: SourceType


class SearchProductFields(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    origin: str | None
    group_id: uuid.UUID
    group_name: str
    category_code: str
    quantity: QuantityOut | None
    quantity_unit: QuantityUnit | None
    pack_count: int
    on_deal: bool = Field(description="공개 행사 가격 목록(/promotions)에 이 상품이 있다")


class ProductSearchItem(SearchProductFields):
    regular: RegularSummary | None = Field(description="이 지역에 유효한 일반가가 없으면 null")


class ProductSearchPage(CursorPage[ProductSearchItem]):
    as_of: UtcTimestamp = Field(description="가격 유효 여부를 판정한 서버 시각")
    refresh_at: UtcTimestamp | None = Field(
        description="이 응답의 가격 중 가장 먼저 표시할 수 없게 되는 시각(제외 경계). 없으면 null"
    )
    query_kind: Literal["text", "barcode"]
    barcode_issue: Literal["invalid", "restricted"] | None = Field(
        description="바코드 형식·체크 숫자 오류(invalid) 또는 매장 내·쿠폰 범위(restricted)"
    )


# ───────────────────────────── 관심 상품 조회(T34, contract 5.24절) ─────────────────────────────

LOOKUP_MAX = 50


def _unique_products(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    # 오류 문구에 상품 id를 넣지 않는다(저장한 상품은 응답 오류·로그에 남기지 않는다)
    if len(set(ids)) != len(ids):
        raise PydanticCustomError("duplicate_product", "같은 상품은 한 번만 요청할 수 있습니다")
    return ids


class ProductLookupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: Annotated[str, Field(pattern=CODE_PATTERN, description="지역 코드")]
    product_ids: Annotated[
        list[uuid.UUID],
        Field(min_length=1, max_length=LOOKUP_MAX, description="같은 상품은 한 번만"),
        AfterValidator(_unique_products),
    ]


class ProductLookupItem(BaseModel):
    product_id: uuid.UUID
    status: Literal["OK", "UNAVAILABLE"] = Field(
        description="UNAVAILABLE: 없거나 비활성인 상품(둘을 구분하지 않는다)"
    )
    product: ProductSearchItem | None = Field(
        description="상품 검색 항목과 같은 모양·값. UNAVAILABLE이면 null"
    )


class ProductLookup(BaseModel):
    as_of: UtcTimestamp = Field(description="가격 유효 여부를 판정한 서버 시각")
    refresh_at: UtcTimestamp | None = Field(
        description="이 응답의 가격 중 가장 먼저 표시할 수 없게 되는 시각(제외 경계). 없으면 null"
    )
    items: list[ProductLookupItem] = Field(description="요청 순서, 요청한 상품 전부")
