import json
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.core.errors import ErrorResponse
from app.core.money import DECIMAL_PATTERN, WON_PATTERN, DecimalStr, Won

FULLWIDTH_1290 = "\uff11\uff12\uff19\uff10"  # 전각 숫자 1290

won = TypeAdapter(Won)
dec = TypeAdapter(DecimalStr)

# 두 타입 모두에서 거부해야 하는 입력 (contract.md 1.1절 금지 목록)
FORBIDDEN_COMMON: list[Any] = [
    "1E+3",
    "1e3",
    "NaN",
    "nan",
    "Infinity",
    "-Infinity",
    "inf",
    "1,290",
    " 1290",
    "1290 ",
    "12 90",
    "1290\n",
    "+1290",
    FULLWIDTH_1290,  # 전각
    "١٢٩٠",  # 아랍-인도 숫자
    "",
    "-",
    "0x10",
    "1_000",
    1290,  # JSON 숫자
    12.9,
    True,
    None,
    Decimal("NaN"),
    Decimal("Infinity"),
    "9" * 41,  # 길이 상한 초과
]


@pytest.mark.parametrize("value", FORBIDDEN_COMMON)
def test_won_rejects_forbidden(value: Any) -> None:
    with pytest.raises(ValidationError):
        won.validate_python(value)


@pytest.mark.parametrize("value", [*FORBIDDEN_COMMON, ".5", "5.", "1.2.3", "-.5"])
def test_decimal_rejects_forbidden(value: Any) -> None:
    with pytest.raises(ValidationError):
        dec.validate_python(value)


@pytest.mark.parametrize("value", ["12.90", "0.5", "1.0", "-1.5"])
def test_won_rejects_fraction(value: str) -> None:
    with pytest.raises(ValidationError):
        won.validate_python(value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1290", "1290"),
        ("0", "0"),
        ("-0", "0"),
        ("-500", "-500"),
        ("0001290", "1290"),
        ("9" * 40, "9" * 40),  # 큰 값도 정확히 유지
    ],
)
def test_won_round_trip(raw: str, expected: str) -> None:
    value = won.validate_python(raw)
    assert isinstance(value, Decimal)
    assert won.dump_json(value).decode() == json.dumps(expected)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12.90", "12.90"),  # 자릿수 유지 (반올림 규칙은 T09)
        ("0.000001", "0.000001"),
        ("12", "12"),
        ("-0.00", "0.00"),
        ("-3.25", "-3.25"),
        ("123456789012345678901234567890.123456789", "123456789012345678901234567890.123456789"),
    ],
)
def test_decimal_round_trip(raw: str, expected: str) -> None:
    value = dec.validate_python(raw)
    assert dec.dump_json(value).decode() == json.dumps(expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("1E+3"), "1000"),
        (Decimal("1.0E-7"), "0.00000010"),
        (Decimal("-0E+2"), "0"),
    ],
)
def test_output_never_uses_exponent(value: Decimal, expected: str) -> None:
    # 서버 계산 결과(Decimal)를 그대로 넣어도 고정 소수로 나간다.
    out = dec.dump_json(dec.validate_python(value)).decode()
    assert out == json.dumps(expected)
    assert "E" not in out and "e" not in out


def test_won_accepts_integral_decimal_from_server_code() -> None:
    assert won.dump_json(won.validate_python(Decimal("1E+3"))).decode() == '"1000"'


def test_python_dump_keeps_decimal() -> None:
    class Price(BaseModel):
        amount: Won

    price = Price.model_validate({"amount": "1290"})
    assert price.model_dump() == {"amount": Decimal("1290")}
    assert price.model_dump_json() == '{"amount":"1290"}'


def test_openapi_schema_is_string_with_pattern() -> None:
    assert won.json_schema()["type"] == "string"
    assert won.json_schema()["pattern"] == WON_PATTERN
    assert dec.json_schema()["type"] == "string"
    assert dec.json_schema()["pattern"] == DECIMAL_PATTERN
    assert won.json_schema(mode="serialization")["type"] == "string"


class _PriceIn(BaseModel):
    price: Won
    unit_price: DecimalStr


def _app_with_money_route(app_factory: Callable[..., FastAPI]) -> FastAPI:
    app = app_factory()

    @app.post("/_test/money")
    def echo(body: _PriceIn) -> _PriceIn:
        return body

    return app


def test_endpoint_round_trip_and_openapi(app_factory: Callable[..., FastAPI]) -> None:
    with TestClient(_app_with_money_route(app_factory)) as c:
        res = c.post("/_test/money", json={"price": "1290", "unit_price": "12.90"})
        spec: dict[str, Any] = c.get("/openapi.json").json()

    assert res.status_code == 200
    assert res.json() == {"price": "1290", "unit_price": "12.90"}
    schemas = spec["components"]["schemas"]
    props = schemas.get("_PriceIn", schemas.get("_PriceIn-Input", {}))["properties"]
    assert props["price"]["type"] == "string"
    assert props["price"]["pattern"] == WON_PATTERN
    assert props["unit_price"]["pattern"] == DECIMAL_PATTERN


@pytest.mark.parametrize(
    "bad", ["1E+3", "1,290", "+1290", FULLWIDTH_1290, "", " 1290", "NaN", 1290, 12.9]
)
def test_endpoint_rejects_forbidden_with_common_error(
    app_factory: Callable[..., FastAPI], bad: Any
) -> None:
    with TestClient(_app_with_money_route(app_factory)) as c:
        res = c.post("/_test/money", json={"price": bad, "unit_price": "1.5"})

    assert res.status_code == 422
    body = ErrorResponse.model_validate(res.json())
    assert body.error.code == "VALIDATION_ERROR"
    assert body.error.details[0].loc == ["body", "price"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("1290.00"), "1290"),
        (Decimal("-500.0"), "-500"),
        (Decimal("0.000"), "0"),
        (Decimal("-0.00"), "0"),
        (Decimal("1.29E+3"), "1290"),
    ],
)
def test_won_accepts_server_decimal_with_integral_value(value: Decimal, expected: str) -> None:
    assert won.dump_json(won.validate_python(value)).decode() == json.dumps(expected)


@pytest.mark.parametrize("value", [Decimal("1290.5"), Decimal("0.01"), Decimal("-1.5")])
def test_won_rejects_server_decimal_with_fraction_without_rounding(value: Decimal) -> None:
    with pytest.raises(ValidationError):
        won.validate_python(value)


def test_won_still_rejects_json_string_with_zero_fraction() -> None:
    with pytest.raises(ValidationError):
        won.validate_python("1290.00")


@pytest.mark.parametrize("value", [Decimal("1E+100000000"), Decimal("1E-100000000")])
def test_huge_exponent_is_rejected_before_building_string(value: Decimal) -> None:
    # 문자열로 펼치면 수억 글자가 된다. 지수로 길이를 먼저 계산해 바로 거부해야 한다.
    started = time.monotonic()
    with pytest.raises(ValidationError):
        won.validate_python(value)
    with pytest.raises(ValidationError):
        dec.validate_python(value)
    assert time.monotonic() - started < 0.1


def test_length_limit_boundary_for_server_decimal() -> None:
    assert dec.validate_python(Decimal("9" * 40)) == Decimal("9" * 40)
    with pytest.raises(ValidationError):
        dec.validate_python(Decimal("9" * 41))
    with pytest.raises(ValidationError):
        dec.validate_python(Decimal("-" + "9" * 40))  # 부호 포함 41자


def test_serializer_refuses_unvalidated_huge_value() -> None:
    class Price(BaseModel):
        amount: Won

    price = Price.model_construct(amount=Decimal("1E+100000000"))  # 검증 우회
    with pytest.raises(Exception, match="너무 깁니다"):
        price.model_dump_json()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("9" * 40 + ".0"), "9" * 40),  # 정규화 전 42자, 출력 40자 → 허용
        (Decimal("9" * 40 + ".000"), "9" * 40),
        (Decimal("-" + "9" * 39 + ".0"), "-" + "9" * 39),  # 부호 포함 40자
        (Decimal("1E+39"), "1" + "0" * 39),  # 40자리
        (Decimal("0E+100"), "0"),  # 양의 지수 0
        (Decimal("-0E+100"), "0"),
    ],
)
def test_won_server_decimal_length_uses_normalized_output(value: Decimal, expected: str) -> None:
    assert won.dump_json(won.validate_python(value)).decode() == json.dumps(expected)


@pytest.mark.parametrize(
    "value",
    [
        Decimal("9" * 41 + ".0"),  # 출력 41자
        Decimal("-" + "9" * 40),  # 부호 포함 41자
        Decimal("1E+40"),  # 41자리
        Decimal("1E-100000000"),  # 실제 소수, 큰 지수
    ],
)
def test_won_server_decimal_over_limit_or_fraction_is_rejected(value: Decimal) -> None:
    started = time.monotonic()
    with pytest.raises(ValidationError):
        won.validate_python(value)
    assert time.monotonic() - started < 0.1


def test_decimal_server_zero_with_positive_exponent() -> None:
    assert dec.dump_json(dec.validate_python(Decimal("0E+100"))).decode() == '"0"'


def test_won_json_string_limit_unchanged() -> None:
    assert won.validate_python("9" * 40) == Decimal("9" * 40)
    with pytest.raises(ValidationError):
        won.validate_python("9" * 41)
    with pytest.raises(ValidationError):
        won.validate_python("9" * 40 + ".0")  # JSON 문자열의 소수는 계속 거부
