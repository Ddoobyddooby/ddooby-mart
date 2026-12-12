"""가격 기록 스키마 (T08, docs/api/contract.md 가격 절).

금액은 Won 문자열(T03), 0 < 금액 <= MAX_PRICE_WON. 시각은 RFC 3339 오프셋 필수, 응답은 UTC.
유형별 금액 의미: MULTIBUY는 buy_count개 값(free_count개를 더 받는다),
BULK는 conditions.bundle_quantity개 묶음 총액.
regular_price는 같은 수량을 정상가로 살 때 금액(모르면 null).
"""

import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt

from app.core.fields import (
    CreateModel,
    QuantityIn,
    QuantityOut,
    TimestampIn,
    UtcTimestamp,
    clean_text,
)
from app.core.money import Won
from app.db.schema import IDEMPOTENCY_KEY_PATTERN, MAX_PRICE_WON
from app.modules.product.schemas import PackCount, QuantityUnit

PriceType = Literal["REGULAR", "PROMOTION", "MEMBER", "CARD", "BULK", "MULTIBUY", "CLEARANCE"]
PriceState = Literal["CURRENT", "SUPERSEDED", "REVOKED"]
CONDITION_DESCRIPTION_MAX = 200
CARD_ISSUER_MAX = 50
REVOKE_REASON_MAX = 500


def _price_range(value: Decimal) -> Decimal:
    if not 0 < value <= MAX_PRICE_WON:
        raise ValueError(f"금액은 1~{MAX_PRICE_WON:,}원이어야 합니다")
    return value


PriceWon = Annotated[Won, AfterValidator(_price_range)]
Count = Annotated[StrictInt, Field(ge=1, le=99)]
IdempotencyKey = Annotated[
    str,
    Field(
        pattern=IDEMPOTENCY_KEY_PATTERN,
        description="제출마다 웹이 만드는 키. 8~128자 [A-Za-z0-9._:-]",
        examples=["web:01JF6Q4Z9V7K3M2N8P5R"],
    ),
]


class Conditions(BaseModel):
    """조건(보완 1-7). 허용 키만, 그 외 키는 422. 유형별 필수·금지는 서비스가 본다."""

    model_config = ConfigDict(extra="forbid")

    description: (
        Annotated[
            str, AfterValidator(lambda v: clean_text(v, "조건 설명", CONDITION_DESCRIPTION_MAX))
        ]
        | None
    ) = Field(default=None, description="MEMBER·CARD 필수. 예: OO멤버십, OO카드 결제")
    card_issuer: (
        Annotated[str, AfterValidator(lambda v: clean_text(v, "카드사", CARD_ISSUER_MAX))] | None
    ) = Field(default=None, description="CARD만 선택")
    bundle_quantity: Annotated[StrictInt, Field(ge=2, le=99)] | None = Field(
        default=None, description="BULK 필수: 묶음 수량"
    )
    purchase_limit: Annotated[StrictInt, Field(ge=1, le=99)] | None = Field(
        default=None, description="1회 구매 한도(모든 유형 선택)"
    )

    def stored(self) -> dict[str, Any]:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class PriceBody(CreateModel):
    price_type: PriceType
    sale_price: PriceWon = Field(
        description="실결제액. MULTIBUY는 buy_count개 값, BULK는 묶음 총액"
    )
    regular_price: PriceWon | None = Field(
        default=None, description="같은 수량의 정상가. 모르면 null. 판매가 이상"
    )
    promotion_id: uuid.UUID | None = Field(default=None, description="PROMOTION 필수, 그 외 금지")
    source_id: uuid.UUID
    buy_count: Count | None = Field(default=None, description="MULTIBUY 필수(1~99)")
    free_count: Count | None = Field(default=None, description="MULTIBUY 필수(1~99)")
    conditions: Conditions = Field(default_factory=Conditions)
    observed_at: TimestampIn = Field(description="관측 시각(오프셋 필수). 미래·2020년 이전 거부")
    valid_from: TimestampIn | None = Field(
        default=None, description="시작(포함). PROMOTION은 행사 값을 복사"
    )
    valid_until: TimestampIn | None = Field(
        default=None, description='종료(제외). "13일까지" → 14일 00:00+09:00'
    )
    quantity: QuantityIn | None = Field(
        default=None, description="규격 있는 상품은 생략(상품 규격 복사). 무규격 FRESH는 필수"
    )
    quantity_unit: QuantityUnit | None = None
    pack_count: PackCount | None = None
    idempotency_key: IdempotencyKey


class PriceCreate(PriceBody):
    store_product_id: uuid.UUID


class PriceCorrect(PriceBody):
    """정정: 생성과 같되 마트별 상품은 원본과 같다(본문에 없음). 새 멱등 키가 필요하다."""


class PriceRevoke(CreateModel):
    reason: Annotated[str, AfterValidator(lambda v: clean_text(v, "철회 사유", REVOKE_REASON_MAX))]


class PriceAdmin(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    store_name: str
    store_product_id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    price_type: PriceType
    sale_price: Won
    regular_price: Won | None
    promotion_id: uuid.UUID | None
    promotion_title: str | None
    source_id: uuid.UUID
    source_type: str
    source_label: str
    buy_count: int | None
    free_count: int | None
    conditions: dict[str, Any]
    quantity: QuantityOut
    quantity_unit: str
    pack_count: int
    observed_at: UtcTimestamp
    valid_from: UtcTimestamp | None
    valid_until: UtcTimestamp | None
    published_at: UtcTimestamp
    supersedes_id: uuid.UUID | None
    superseded_at: UtcTimestamp | None
    revoked_at: UtcTimestamp | None
    revoke_reason: str | None
    created_by_name: str | None
    state: PriceState


class PriceDetail(PriceAdmin):
    chain: list[PriceAdmin] = Field(description="같은 정정 체인 전체(오래된 순, 이 기록 포함)")
