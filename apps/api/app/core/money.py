"""금액·단가·비율의 API 표현 (docs/api/contract.md 1.1절, 2026-12-10 사용자 확정).

JSON에서는 "숫자만 담은 문자열"로 주고받고, 서버 안에서는 Decimal로 계산한다.

- `Won`: 원 단위 금액. `^-?[0-9]+$` (예: "1290")
- `DecimalStr`: 단위가격·비율. `^-?[0-9]+(\\.[0-9]+)?$` (예: "12.90")

입력으로 받는 것: 위 형식의 문자열, 또는 서버 코드에서 만든 `Decimal`.
JSON 숫자(1290, 12.9)·bool·지수 표기·NaN/Infinity·쉼표·공백·앞의 "+"·
전각 등 ASCII 밖 숫자·빈 문자열은 거부한다.
출력은 항상 고정 소수 형식(지수 표기 없음). 음수 0은 0으로 바꾼다.
소수 자릿수 규칙은 값 종류별로 T09에서 정한다. 지금은 받은 자릿수를 그대로 유지한다.
"""

import re
from decimal import Decimal
from typing import Annotated

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

WON_PATTERN = r"^-?[0-9]+$"
DECIMAL_PATTERN = r"^-?[0-9]+(\.[0-9]+)?$"
# 비정상적으로 긴 입력(자원 소모)을 막는 상한. 부호·소수점 포함 글자 수.
MAX_LENGTH = 40

# Python re의 `$`는 끝의 개행도 허용하므로 fullmatch와 [0-9](ASCII만)로 검사한다.
_WON_RE = re.compile(r"-?[0-9]+")
_DECIMAL_RE = re.compile(r"-?[0-9]+(\.[0-9]+)?")


def _normalize(value: Decimal) -> Decimal:
    # 음수 0("-0", "-0.00")은 부호만 없앤다. 자릿수는 유지.
    return abs(value) if value.is_zero() else value


def _parse(value: object, pattern: re.Pattern[str], kind: str) -> Decimal:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{kind}는 유한한 수여야 합니다")
        text = format(value, "f")
    elif isinstance(value, str):
        text = value
    else:
        # JSON 숫자·bool 등. 부동소수 오차를 막으려고 문자열만 받는다.
        raise ValueError(f'{kind}는 숫자만 담은 문자열이어야 합니다 (예: "1290")')
    if len(text) > MAX_LENGTH or not pattern.fullmatch(text):
        raise ValueError(f"{kind} 형식이 올바르지 않습니다")
    return _normalize(Decimal(text))


def _parse_won(value: object) -> Decimal:
    return _parse(value, _WON_RE, "원 단위 금액")


def _parse_decimal(value: object) -> Decimal:
    return _parse(value, _DECIMAL_RE, "단가·비율")


def to_plain_string(value: Decimal) -> str:
    """지수 표기 없는 고정 소수 문자열. 예: Decimal("1E+3") → "1000"."""
    return format(_normalize(value), "f")


Won = Annotated[
    Decimal,
    BeforeValidator(_parse_won),
    PlainSerializer(to_plain_string, return_type=str, when_used="json"),
    WithJsonSchema(
        {"type": "string", "pattern": WON_PATTERN, "maxLength": MAX_LENGTH, "examples": ["1290"]}
    ),
]

DecimalStr = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal),
    PlainSerializer(to_plain_string, return_type=str, when_used="json"),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": DECIMAL_PATTERN,
            "maxLength": MAX_LENGTH,
            "examples": ["12.90"],
        }
    ),
]
