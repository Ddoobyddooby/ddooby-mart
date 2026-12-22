"""매칭 추천 응답 (T15, docs/api/contract.md 5.10절). 저장하지 않고 조회 때 계산한다."""

import uuid

from pydantic import BaseModel, Field

from app.core.fields import QuantityOut
from app.modules.matching.rules import BarcodeExcluded, Decision, HoldReason, Signal, SpecMatch
from app.modules.product.schemas import QuantityUnit


class StoreProductRef(BaseModel):
    id: uuid.UUID
    active: bool = Field(description="실효 활성: 매핑·상품 실효·마트·지역 모두 활성")


class MatchCandidate(BaseModel):
    product_id: uuid.UUID
    name: str
    brand: str | None
    quantity: QuantityOut | None
    quantity_unit: QuantityUnit | None
    pack_count: int
    active: bool = Field(description="상품 실효 활성: 상품·상품군·카테고리 모두 활성")
    store_product: StoreProductRef | None = Field(
        description="수집 마트의 마트별 상품(없으면 null)"
    )
    signals: list[Signal] = Field(description="일치한 신호(강한 순)")
    spec: SpecMatch = Field(description="규격 비교: 환산 수량·입수")


class ItemMatch(BaseModel):
    item_id: uuid.UUID
    item_no: int
    item_version: int = Field(
        description="추천을 계산한 품목 version. 지금 품목과 다르면 낡은 추천이다(쓰지 않는다)"
    )
    decision: Decision
    preselected_product_id: uuid.UUID | None = Field(description="PRESELECTED일 때만")
    hold_reasons: list[HoldReason] = Field(description="HOLD일 때만(그 밖에는 빈 배열)")
    barcode_excluded: BarcodeExcluded | None = Field(
        description="품목 바코드를 신호에서 뺀 이유. 바코드가 없거나 신호로 쓴 경우 null"
    )
    candidates: list[MatchCandidate] = Field(description="최대 5개, 결정적 순서")


class Matches(BaseModel):
    collection_id: uuid.UUID
    items: list[ItemMatch] = Field(description="품목마다 1개, item_no 순")
