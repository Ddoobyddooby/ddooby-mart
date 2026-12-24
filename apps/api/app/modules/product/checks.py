"""가격 체크(계약 5.18). 판단은 5.4 `check_price`, 가격 목록은 5.17 규칙."""

import re
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, WithJsonSchema
from pydantic_core import PydanticCustomError

from app.core.fields import CODE_PATTERN, QuantityOut, UtcTimestamp
from app.core.money import DecimalStr, Won
from app.modules.comparison.model import SampleStatus, ValueKind
from app.modules.comparison.price_check import AMOUNT_MAX, AMOUNT_MIN, CheckMode, Judgement
from app.modules.product.prices import StorePrice
from app.modules.product.schemas import QuantityUnit

# 양: 정수 9자리·소수 3자리 이하(상품 규격과 같은 자릿수, T07). 0은 형식은 맞고
# `invalid_quantity`(5.4)로 거부한다. 자릿수 상한이라 큰 값도 계산이 커지지 않는다.
QUANTITY_PATTERN = r"^[0-9]{1,9}(\.[0-9]{1,3})?$"
_QUANTITY_RE = re.compile(r"[0-9]{1,9}(\.[0-9]{1,3})?")


def _amount_range(value: Decimal) -> Decimal:
    if not AMOUNT_MIN <= value <= AMOUNT_MAX:
        raise PydanticCustomError("invalid_amount", "금액은 1~99,999,999원 정수여야 합니다")
    return value


def _quantity(value: object) -> Decimal:
    # `re`의 `$`는 끝 개행을 받으므로 fullmatch, [0-9]는 ASCII만(전각 숫자 거부)
    if not isinstance(value, str) or not _QUANTITY_RE.fullmatch(value):
        raise ValueError("양은 숫자 문자열(정수 9자리·소수 3자리 이하)이어야 합니다")
    return Decimal(value)


Amount = Annotated[
    Won,
    AfterValidator(_amount_range),
    Field(description="매장에서 본 가격(원). 1~99999999"),
]
CheckQuantity = Annotated[
    Decimal,
    BeforeValidator(_quantity),
    WithJsonSchema({"type": "string", "pattern": QUANTITY_PATTERN, "examples": ["500"]}),
]
CheckUnit = Literal["g", "kg", "mL", "L", "ea"]


class PriceCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region: Annotated[str, Field(pattern=CODE_PATTERN, description="지역 코드")]
    product_id: UUID
    amount: Amount
    quantity: CheckQuantity | None = Field(
        default=None, description="본 가격의 양. 규격 없는 상품에 필요. 단위와 함께 보낸다"
    )
    quantity_unit: CheckUnit | None = Field(default=None, description="양의 단위")


class PriceCheck(BaseModel):
    as_of: UtcTimestamp
    refresh_at: UtcTimestamp | None = Field(
        description="prices·deals 중 가장 먼저 표시할 수 없게 되는 시각"
    )
    mode: CheckMode = Field(description="AMOUNT: 원끼리, UNIT_PRICE: 기준량당 가격끼리")
    value_kind: ValueKind
    base_quantity: QuantityOut
    base_unit: QuantityUnit
    input: DecimalStr = Field(description="비교에 쓴 입력값(AMOUNT 원 정수, UNIT_PRICE 소수 2자리)")
    sample: SampleStatus
    store_count: int = Field(description="비교한 마트 수. prices 개수와 같다")
    value: DecimalStr | None = Field(description="1곳일 때 그 마트의 값")
    lowest: DecimalStr | None
    highest: DecimalStr | None
    average: DecimalStr | None = Field(description="반올림 전 평균을 소수 2자리로")
    ratio_percent: DecimalStr | None = Field(description="(입력 - 평균) ÷ 평균 x 100, 소수 1자리")
    judgement: Judgement | None
    difference: DecimalStr | None = Field(description="입력 - 최저(1곳이면 입력 - 그 가격)")
    prices: list[StorePrice] = Field(description="비교에 쓴 마트별 대표 일반가")
    deals: list[StorePrice] = Field(description="참고용 행사·조건부 가격. 판단에 넣지 않는다")
