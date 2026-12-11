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
from decimal import Decimal
from typing import Annotated, ClassVar, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
)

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


def parse_base_quantity(value: object) -> Decimal:
    if not isinstance(value, str) or not _BASE_QUANTITY_RE.fullmatch(value):
        raise ValueError("기준량은 숫자 문자열(정수 9자리·소수 3자리 이하)이어야 합니다")
    quantity = Decimal(value)
    if quantity == 0:
        raise ValueError("기준량은 0보다 커야 합니다")
    return quantity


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
