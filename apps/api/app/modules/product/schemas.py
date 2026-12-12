"""상품·바코드·별칭 스키마 (T07, docs/api/contract.md 상품 절).

규격 의미: 총 내용량 = quantity * pack_count. quantity는 낱개 하나의 내용량
(라면 120 g 5개 → quantity "120", quantity_unit "g", pack_count 5. 계란 30구 → "30" ea, 입수 1).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.core.barcode import Barcode
from app.core.fields import (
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
)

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
