"""AI 추출 출력의 구조와 구조 검증 (T13, docs/api/contract.md 5.7.3절).

모델 응답(JSON 문자열)을 **엄격하게** 읽는다: 필수 키 누락·허용 밖 키·타입 불일치(문자열 "1"·불리언·
실수 수량 등)는 강제 변환 없이 구조 오류(`StructureError`)다. 일부 품목만 맞아도 전체가 구조 오류다.

구조 검증은 "모양"만 본다. 금액 범위·유형별 조건처럼 값이 틀린 것은 구조 오류가 아니라 검수 오류로
값을 보존해 표시한다(`review.py`). 못 읽은 값은 null이다(0원·추정 금지, BR-006).

같은 Pydantic 모델에서 OpenAI Structured Outputs용 JSON Schema(`response_schema`)를 만든다.
스키마에는
모양(타입·필수·enum)만 넣고 범위 제약은 넣지 않는다 — strict 모드가 지원하는 키워드만 남기고, 범위
밖 값을 모델이 바꿔 적지 않게 하려는 것이다(검수 오류로 보여야 한다).
"""

import math
from decimal import Decimal
from typing import Annotated, Any, Literal, cast

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
)

from app.core.money import MAX_LENGTH, plain_length
from app.modules.price.schemas import PriceType

ITEM_FIELDS = (
    "product_name",
    "brand",
    "quantity",
    "quantity_unit",
    "pack_count",
    "barcode",
    "price_type",
    "sale_price",
    "regular_price",
    "buy_count",
    "free_count",
    "bundle_quantity",
    "condition_description",
)
ItemField = Literal[
    "product_name",
    "brand",
    "quantity",
    "quantity_unit",
    "pack_count",
    "barcode",
    "price_type",
    "sale_price",
    "regular_price",
    "buy_count",
    "free_count",
    "bundle_quantity",
    "condition_description",
]

# 저장할 수 없는 크기만 구조 오류로 막는다(범위 판단은 검수 오류). 문자열 500자, 품목 500개,
# 금액은 JSON 안전 정수(bigint 안), 개수는 integer, 수량 절댓값 10^12 미만
MAX_TEXT = 500
MAX_ITEMS = 500
MAX_IMAGES = 10
MAX_SAFE_INT = 2**53 - 1
MAX_INT32 = 2**31 - 1
MAX_QUANTITY = 1e12


class StructureError(Exception):
    """모델 응답이 출력 구조와 맞지 않는다. 메시지에 응답 원문을 넣지 않는다."""


def _no_nul(value: str) -> str:
    # PostgreSQL text는 NUL을 담지 못한다(저장 실패 대신 구조 오류)
    if "\x00" in value:
        raise ValueError("NUL")
    return value


def _finite(value: float) -> float:
    if not math.isfinite(value) or abs(value) >= MAX_QUANTITY:
        raise ValueError("quantity")
    # 저장(Decimal(repr))한 값을 응답(DecimalStr, 고정 소수 40자)으로 돌려줄 수 있어야 한다.
    # 1e-39처럼 못 돌려주는 값은 반올림하지 않고 구조 오류(저장 뒤 POST·GET이 깨지지 않게)
    if plain_length(Decimal(repr(value))) > MAX_LENGTH:
        raise ValueError("quantity")
    return value


Text = Annotated[StrictStr, Field(max_length=MAX_TEXT), AfterValidator(_no_nul)]
Won = Annotated[StrictInt, Field(ge=-MAX_SAFE_INT, le=MAX_SAFE_INT)]
Count = Annotated[StrictInt, Field(ge=-MAX_INT32, le=MAX_INT32)]
# JSON 정수도 받는다(2 → 2.0). NaN·Infinity는 JSON 파서가 받아도 여기서 거부한다
Quantity = Annotated[StrictFloat, AfterValidator(_finite)]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class ExtractedDocument(_Strict):
    store_name: Text | None = Field(description="마트 이름(보이는 그대로)")
    observed_at: Text | None = Field(
        description="관측 일시(영수증 구매 일시 등). YYYY-MM-DDTHH:MM 또는 YYYY-MM-DD"
    )
    promotion_start: Text | None = Field(description="행사 기간 시작일 YYYY-MM-DD")
    promotion_end: Text | None = Field(description="행사 기간 마지막 날 YYYY-MM-DD(적힌 그대로)")


class ExtractedItem(_Strict):
    product_name: Text | None = Field(description="이미지에 적힌 상품명 원문")
    brand: Text | None
    quantity: Quantity | None = Field(description="규격 용량 숫자(예: 500)")
    quantity_unit: Text | None = Field(description="g, kg, mL, L, ea, bunch, net, pack 중 하나")
    pack_count: Count | None = Field(description="입수(낱개 수)")
    barcode: Text | None = Field(description="보이는 바코드 숫자")
    price_type: PriceType | None
    sale_price: Won | None = Field(
        description="원 단위 정수. MULTIBUY는 buy_count개 값, BULK는 묶음 총액"
    )
    regular_price: Won | None = Field(description="같은 수량의 정상가(보일 때만)")
    buy_count: Count | None = Field(description="MULTIBUY의 N")
    free_count: Count | None = Field(description="MULTIBUY의 M(증정 수)")
    bundle_quantity: Count | None = Field(description="BULK 묶음 수량")
    condition_description: Text | None = Field(description="회원·카드 조건 문구 원문")
    evidence_images: list[StrictInt] = Field(
        min_length=1, max_length=MAX_IMAGES, description="이 품목이 보이는 이미지 번호(1부터)"
    )
    uncertain_fields: list[ItemField] = Field(
        max_length=len(ITEM_FIELDS), description="읽었지만 확실하지 않은 필드 이름"
    )


class ExtractionOutput(_Strict):
    document: ExtractedDocument
    items: list[ExtractedItem] = Field(max_length=MAX_ITEMS)


def parse_output(text: str, image_count: int) -> ExtractionOutput:
    """모델 응답 문자열 → 구조 검증된 출력. 맞지 않으면 `StructureError`.

    근거 이미지 번호는 1..image_count 안이고 중복이 없어야 한다(누락·범위 밖은 구조 오류,
    claude-main 확정). 불확실 필드 이름도 중복이 없어야 한다. 빈 품목 배열은 구조상 맞다(사유
    `no_items`는 서비스가 정한다).
    """
    try:
        output = ExtractionOutput.model_validate_json(text)
    except ValidationError:
        raise StructureError from None
    for item in output.items:
        evidence = item.evidence_images
        if len(set(evidence)) != len(evidence) or not all(1 <= n <= image_count for n in evidence):
            raise StructureError
        if len(set(item.uncertain_fields)) != len(item.uncertain_fields):
            raise StructureError
    return output


# strict 모드에서 쓰는 키워드만 남긴다(범위·길이 제약·title·default는 뺀다)
_SCHEMA_KEYS = {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "anyOf",
    "$defs",
    "$ref",
    "description",
}


def _prune(node: Any) -> Any:
    if isinstance(node, dict):
        items = cast(dict[str, Any], node).items()
        return {
            key: (
                {k: _prune(v) for k, v in value.items()}
                if key in ("properties", "$defs")
                else _prune(value)
            )
            for key, value in items
            if key in _SCHEMA_KEYS
        }
    if isinstance(node, list):
        return [_prune(v) for v in cast(list[Any], node)]
    return node


def response_schema() -> dict[str, Any]:
    """OpenAI Structured Outputs(strict)용 JSON Schema. 모든 객체는 모든 키가 필수·추가 키 금지."""
    return cast(dict[str, Any], _prune(ExtractionOutput.model_json_schema()))
