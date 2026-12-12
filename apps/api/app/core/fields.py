"""카탈로그 입력 필드 (T06 공통 계약, 2026-12-11 claude-main 최종).

- 이름: 저장 전 앞뒤 공백 제거·연속 공백(탭·개행 포함) 1칸. 정리 후 1~100자, 아니면 422
- 주소: 앞뒤 공백 제거 후 1~300자. 빈 문자열은 422(지우려면 null)
- 이름·주소 공통: 정리 뒤 남은 제어 문자(Cc: NUL·개행 등)·서식 문자(Cf: 폭 없는 공백·방향 제어 등)·
  짝 없는 서로게이트(Cs, UTF-8로 저장 불가)는 422 (T06 리뷰 1차, 웹과 같은 규칙. 보이지 않는 문자로
  같은 이름이 둘 생기는 것과 DB 500을 막는다)
- 코드: `^[a-z0-9][a-z0-9-]{0,63}$`(T04 CHECK와 같음). 생성 후 변경 불가
- 기준량: 숫자 문자열 `^[0-9]{1,9}(\\.[0-9]{1,3})?$`, 0 아님. 응답은 뒤쪽 0을 뺀 표기("100", "0.5")
- 정렬 순서: 정수 0~9999
"""

import re
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    PlainValidator,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
)
from pydantic_core import PydanticCustomError

CODE_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
BASE_QUANTITY_PATTERN = r"^[0-9]{1,9}(\.[0-9]{1,3})?$"
NAME_MAX = 100
ADDRESS_MAX = 300
SORT_ORDER_MAX = 9999

_SPACES = re.compile(r"\s+")
_BASE_QUANTITY_RE = re.compile(r"[0-9]{1,9}(\.[0-9]{1,3})?")


_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})


def _reject_hidden(value: str, label: str) -> str:
    if any(unicodedata.category(ch) in _HIDDEN_CATEGORIES for ch in value):
        raise ValueError(f"{label}에 제어 문자나 보이지 않는 문자를 넣을 수 없습니다")
    return value


def clean_name(value: str) -> str:
    cleaned = _reject_hidden(_SPACES.sub(" ", value).strip(), "이름")
    if not 1 <= len(cleaned) <= NAME_MAX:
        raise ValueError(f"이름은 공백을 정리한 뒤 1~{NAME_MAX}자여야 합니다")
    return cleaned


def clean_address(value: str) -> str:
    cleaned = _reject_hidden(value.strip(), "주소")
    if not 1 <= len(cleaned) <= ADDRESS_MAX:
        raise ValueError(f"주소는 1~{ADDRESS_MAX}자여야 합니다(지우려면 null)")
    return cleaned


def clean_text(value: str, label: str, max_length: int) -> str:
    """T07 텍스트 공통: 공백 정리(이름과 같음) 뒤 Cc·Cf·Cs 거부, 1~max_length자."""
    cleaned = _reject_hidden(_SPACES.sub(" ", value).strip(), label)
    if not 1 <= len(cleaned) <= max_length:
        raise ValueError(f"{label}: 공백을 정리한 뒤 1~{max_length}자여야 합니다")
    return cleaned


def _parse_decimal(value: object, label: str) -> Decimal:
    if not isinstance(value, str) or not _BASE_QUANTITY_RE.fullmatch(value):
        raise ValueError(f"{label}은 숫자 문자열(정수 9자리·소수 3자리 이하)이어야 합니다")
    quantity = Decimal(value)
    if quantity == 0:
        raise ValueError(f"{label}은 0보다 커야 합니다")
    return quantity


def parse_base_quantity(value: object) -> Decimal:
    return _parse_decimal(value, "기준량")


def parse_quantity(value: object) -> Decimal:
    return _parse_decimal(value, "내용량")


def format_quantity(value: Decimal) -> str:
    """뒤쪽 0을 뺀 고정 소수 표기. Decimal("100.000") → "100", Decimal("0.500") → "0.5"."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


Name = Annotated[str, AfterValidator(clean_name), Field(examples=["다산 OO마트"])]
Address = Annotated[str, AfterValidator(clean_address)]
Code = Annotated[str, Field(pattern=CODE_PATTERN, examples=["dasan-jigeum"])]
SortOrder = Annotated[int, Field(ge=0, le=SORT_ORDER_MAX, strict=True)]
BaseUnit = Literal["g", "mL", "ea"]

BaseQuantityIn = Annotated[
    Decimal,
    BeforeValidator(parse_base_quantity),
    WithJsonSchema({"type": "string", "pattern": BASE_QUANTITY_PATTERN, "examples": ["100"]}),
]
QuantityIn = Annotated[
    Decimal,
    BeforeValidator(parse_quantity),
    WithJsonSchema({"type": "string", "pattern": BASE_QUANTITY_PATTERN, "examples": ["120"]}),
]
QuantityOut = Annotated[
    Decimal,
    PlainSerializer(format_quantity, return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^[0-9]+(\.[0-9]+)?$", "examples": ["100"]}),
]


class PatchModel(BaseModel):
    """PATCH 본문 공통. 모르는 필드(예: code·region_id·base_unit)는 422(extra forbid).

    필드를 보내지 않으면 바꾸지 않는다. `NULLABLE`에 없는 필드에 명시적 null을 보내면 422.
    """

    model_config = ConfigDict(extra="forbid")
    NULLABLE: ClassVar[frozenset[str]] = frozenset()

    @field_validator("*", mode="before")
    @classmethod
    def _reject_null(cls, value: object, info: ValidationInfo) -> object:
        # 필드 단위로 거부해야 오류 위치가 ["body", "<필드>"]가 된다(T06 리뷰 S3-1)
        if value is None and info.field_name not in cls.NULLABLE:
            raise ValueError("null을 보낼 수 없습니다")
        return value

    def changes(self) -> dict[str, object]:
        return {name: getattr(self, name) for name in self.model_fields_set}


class CreateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── T07 상품 텍스트 (2026-12-12 claude-main 공통 계약 A) ──
PRODUCT_NAME_MAX = 200
SHORT_TEXT_MAX = 100  # brand·manufacturer·origin
LABEL_MAX = 200  # store_label·alias
ATTRIBUTE_MAX = 50  # grade·variety

GroupName = Annotated[str, AfterValidator(lambda v: clean_text(v, "상품군 이름", NAME_MAX))]
ProductName = Annotated[
    str,
    AfterValidator(lambda v: clean_text(v, "상품 이름", PRODUCT_NAME_MAX)),
    Field(examples=["신라면 멀티팩"]),
]
ShortText = Annotated[str, AfterValidator(lambda v: clean_text(v, "값", SHORT_TEXT_MAX))]
LabelText = Annotated[str, AfterValidator(lambda v: clean_text(v, "값", LABEL_MAX))]
AttributeText = Annotated[str, AfterValidator(lambda v: clean_text(v, "속성 값", ATTRIBUTE_MAX))]


# ── T08 시각 (공통 계약 A) ──
# 입력: RFC 3339 오프셋 필수(오프셋 없는 시각은 422). 응답: UTC.
# 날짜 → 시각(KST) 변환은 웹이 한다: 시작일 = 그날 00:00+09:00,
# "13일까지" = 14일 00:00+09:00(종료 제외)
#
# 리뷰 1차(codex S2-1, claude S3-1): 문자열 RFC 3339만 받는다. 숫자·숫자 문자열(epoch)·오프셋 없음은
# 형식 오류. UTC로 2000-01-01 이상 2100-01-01 미만만 받는다(밖이면 type "range"). 0001+14:00·
# 9999-12-31-12:00처럼 UTC로 바꿀 수 없거나 DB에서 다시 읽을 수 없는 값이 500이 되지 않게 한다.
TIMESTAMP_MIN = datetime(2000, 1, 1, tzinfo=UTC)
TIMESTAMP_MAX = datetime(2100, 1, 1, tzinfo=UTC)  # 제외
_RFC3339 = re.compile(
    # 오프셋은 시 00~23, 분 00~59만(재리뷰 1 codex S2-R1: fromisoformat은 +08:60을 받아 시로 넘긴다)
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?"
    r"(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])"
)


def parse_timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not _RFC3339.fullmatch(value):
        raise PydanticCustomError(
            "timestamp_format",
            "시각은 오프셋이 있는 RFC 3339 문자열이어야 합니다 (예: 2026-12-13T00:00:00+09:00)",
        )
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise PydanticCustomError("timestamp_format", "존재하지 않는 날짜·시각입니다") from None
    try:
        utc = parsed.astimezone(UTC)
    except OverflowError:
        utc = None
    if utc is None or not TIMESTAMP_MIN <= utc < TIMESTAMP_MAX:
        raise PydanticCustomError(
            "range", "시각은 2000-01-01T00:00Z 이상 2100-01-01T00:00Z 미만이어야 합니다"
        )
    return parsed


TimestampIn = Annotated[
    datetime,
    PlainValidator(parse_timestamp),
    WithJsonSchema(
        {"type": "string", "format": "date-time", "examples": ["2026-12-13T00:00:00+09:00"]}
    ),
]
UtcTimestamp = Annotated[datetime, AfterValidator(lambda v: v.astimezone(UTC))]
