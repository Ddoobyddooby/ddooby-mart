"""금액·단가·비율의 API 표현 (docs/api/contract.md 1.1절, 2026-12-10 사용자 확정).

JSON에서는 "숫자만 담은 문자열"로 주고받고, 서버 안에서는 Decimal로 계산한다.

- `Won`: 원 단위 금액. `^-?[0-9]+$` (예: "1290")
- `DecimalStr`: 단위가격·비율. `^-?[0-9]+(\\.[0-9]+)?$` (예: "12.90")

입력으로 받는 것: 위 형식의 문자열, 또는 서버 코드에서 만든 유한한 `Decimal`.
`Won`은 서버 `Decimal`의 수치가 정수면 받는다(`Decimal("1290.00")` → "1290").
실제 소수는 거부하고 반올림하지 않는다.
JSON 문자열 "1290.00"은 형식대로 거부한다.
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


def plain_length(value: Decimal) -> int:
    """정규화(`_normalize`) 후 `format(value, "f")`가 만들 글자 수. 문자열을 만들지 않고 계산한다.

    `Decimal("1E+100000000")`처럼 거대한 지수의 값을 문자열로 펼치지 않게 하려는 것이다.
    유한한 값만 넣는다.
    """
    exponent = value.as_tuple().exponent
    assert isinstance(exponent, int)
    frac_digits = max(-exponent, 0)
    frac_part = frac_digits + 1 if frac_digits else 0
    if value.is_zero():
        # 0은 부호를 없애고, 양의 지수여도 "0"으로 나온다(Decimal("0E+100") → "0").
        return 1 + frac_part
    int_digits = max(value.adjusted() + 1, 1)
    return (1 if value.is_signed() else 0) + int_digits + frac_part


def _check_finite(value: Decimal, kind: str) -> None:
    if not value.is_finite():
        raise ValueError(f"{kind}는 유한한 수여야 합니다")


def _check_length(value: Decimal, kind: str) -> None:
    if plain_length(value) > MAX_LENGTH:
        raise ValueError(f"{kind}가 너무 깁니다")


def _parse(value: object, pattern: re.Pattern[str], kind: str) -> Decimal:
    if isinstance(value, Decimal):
        # 서버 코드가 만든 값. 형식은 이미 수이므로 유한성과 출력 길이만 확인한다.
        _check_finite(value, kind)
        _check_length(value, kind)
        return _normalize(value)
    if not isinstance(value, str):
        # JSON 숫자·bool 등. 부동소수 오차를 막으려고 문자열만 받는다.
        raise ValueError(f'{kind}는 숫자만 담은 문자열이어야 합니다 (예: "1290")')
    if len(value) > MAX_LENGTH or not pattern.fullmatch(value):
        raise ValueError(f"{kind} 형식이 올바르지 않습니다")
    return _normalize(Decimal(value))


def _parse_won(value: object) -> Decimal:
    kind = "원 단위 금액"
    if not isinstance(value, Decimal):
        return _parse(value, _WON_RE, kind)
    # 서버 Decimal: 유한성 → 정수 여부 → 정규화한 출력 길이 순서로 본다.
    _check_finite(value, kind)
    if value != value.to_integral_value():
        # 실제 소수(1290.5)는 반올림하지 않고 거부한다. 큰 지수에서도 문자열을 만들지 않는다.
        raise ValueError(f"{kind}는 정수여야 합니다")
    if value.is_zero():
        return Decimal(0)  # Decimal("0E+100"), Decimal("-0.00") → 0
    # 정수로 정규화한 출력 길이: 부호 + 정수 자릿수 (Decimal("<40자리>.0") → 40자)
    if (1 if value.is_signed() else 0) + value.adjusted() + 1 > MAX_LENGTH:
        raise ValueError(f"{kind}가 너무 깁니다")
    # 길이를 확인했으므로 int 변환은 작다. Decimal("1290.00") → Decimal(1290)
    return Decimal(int(value))


def _parse_decimal(value: object) -> Decimal:
    return _parse(value, _DECIMAL_RE, "단가·비율")


def to_plain_string(value: Decimal) -> str:
    """지수 표기 없는 고정 소수 문자열. 예: Decimal("1E+3") → "1000"."""
    _check_finite(value, "금액")
    _check_length(value, "금액")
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
