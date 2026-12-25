"""공개 상품 가격 이력(계약 5.20)."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.fields import QuantityOut, UtcTimestamp
from app.core.money import DecimalStr, Won
from app.modules.comparison.model import PriceType
from app.modules.comparison.price_check import CheckMode
from app.modules.price_source.schemas import SourceType
from app.modules.product.schemas import BaseUnit, QuantityUnit
from app.modules.promotion.schemas import OfferConditions

Period = Literal["3m", "1y"]


class HistoryRecord(BaseModel):
    price_id: UUID
    store_id: UUID
    store_name: str
    price_type: PriceType
    sale_price: Won
    value: DecimalStr | None = Field(
        description="그래프 값. REGULAR만 있고, 환산할 수 없거나 다른 유형이면 null"
    )
    on_chart: bool = Field(description="마트·KST 날짜마다 value가 가장 낮은 REGULAR 1건만 true")
    observed_at: UtcTimestamp
    observed_on: date = Field(description="관측한 KST 날짜")
    source_type: SourceType
    quantity: QuantityOut = Field(description="가격 기록의 규격")
    quantity_unit: QuantityUnit
    pack_count: int
    buy_count: int | None
    free_count: int | None
    conditions: OfferConditions
    valid_from: UtcTimestamp | None = Field(
        description="시작(포함). 행사 기간과 기록 기간의 교집합, 모르면 null"
    )
    valid_until: UtcTimestamp | None = Field(description="종료(제외). 끝난 행사도 싣는다")


class ProductHistory(BaseModel):
    as_of: UtcTimestamp
    period: Period
    from_: date = Field(alias="from", description="첫 KST 날짜(포함)")
    to: date = Field(description="마지막 KST 날짜(포함) = 기준 시각의 KST 날짜")
    mode: CheckMode = Field(description="value의 뜻. AMOUNT는 원, UNIT_PRICE는 기준량당 금액")
    base_quantity: QuantityOut | None = Field(description="UNIT_PRICE의 기준량. AMOUNT면 null")
    base_unit: BaseUnit | None
    records: list[HistoryRecord] = Field(description="관측이 최근인 순 → 가격 id. 최대 500건")
    truncated: bool = Field(description="500건을 넘어 오래된 기록을 뺐다")
    latest_before: date | None = Field(
        description="같은 조건에서 from보다 앞선 가장 최근 기록의 KST 날짜"
    )
