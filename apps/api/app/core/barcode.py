"""바코드 입력 정리·검증 (T07, docs/api/contract.md 상품 절, docs/db/schema.md 5절).

1. 앞뒤 공백 제거 → 안쪽 공백(U+0020)·하이픈 제거
2. ASCII 숫자 8·12·13·14자리가 아니면 오류(type `value_error`)
3. GTIN-14(왼쪽 0 채움) 체크 숫자가 틀리면 오류(type `invalid_check_digit`)
4. 매장 내 유통(RCN)·쿠폰 범위면 오류(type `restricted_barcode`, 2026-12-12 사용자 결정).
   판정은 DB `app.gtin_is_restricted`와 같다(tests/db/test_product_api.py가 양쪽 일치를 확인)
"""

import re
from typing import Annotated, LiteralString, cast

from pydantic import AfterValidator, Field
from pydantic_core import PydanticCustomError

_FORMAT = re.compile(r"[0-9]{8}|[0-9]{12,14}")


class BarcodeError(Exception):
    def __init__(self, type_: str, message: str) -> None:
        super().__init__(message)
        self.type = type_
        self.message = message


def to_gtin(raw: str) -> str:
    return raw.zfill(14)


def check_digit_valid(gtin: str) -> bool:
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(gtin[:13]))
    return (10 - total % 10) % 10 == int(gtin[13])


def is_restricted(gtin: str) -> bool:
    """GS1 General Specifications 26.0 §2.1.11(RCN)·GS1 Prefix 목록 기준.

    범위 표는 docs/db/schema.md 5절.
    """
    if gtin.startswith("000000"):  # GTIN-8: RCN-8은 첫 자리 0·2(§2.1.11.1)
        return gtin[6] in "02"
    # GTIN-12 부분의 U.P.C. Company Prefix 001000~007999 = 회사 내부용 RCN-12
    # (LAC·RZSC, §2.1.11.3 Figure 2-1).
    # 000000은 위 GTIN-8 규칙에서 함께 걸린다
    if gtin[1] == "0" and "001000" <= gtin[2:8] <= "007999":
        return True
    prefix = gtin[1:4]  # GTIN-13의 GS1 Prefix(지시 숫자 다음 세 자리)
    return prefix.startswith(("02", "04", "05", "2", "99")) or "980" <= prefix <= "984"


def clean_barcode(value: str) -> str:
    """정리한 원본 숫자열을 돌려준다. 규칙 위반은 BarcodeError."""
    raw = value.strip().replace(" ", "").replace("-", "")
    if not _FORMAT.fullmatch(raw):
        raise BarcodeError("value_error", "바코드는 숫자 8·12·13·14자리여야 합니다")
    gtin = to_gtin(raw)
    if not check_digit_valid(gtin):
        raise BarcodeError("invalid_check_digit", "바코드 체크 숫자가 맞지 않습니다")
    if is_restricted(gtin):
        raise BarcodeError(
            "restricted_barcode",
            "매장 내 바코드(저울 라벨 등)·쿠폰 번호는 상품 바코드로 쓸 수 없습니다."
            " 상품명으로 검색해 주세요",
        )
    return raw


def _validate(value: str) -> str:
    try:
        return clean_barcode(value)
    except BarcodeError as exc:
        raise PydanticCustomError(
            cast(LiteralString, exc.type), cast(LiteralString, exc.message)
        ) from None


Barcode = Annotated[
    str,
    Field(max_length=64, examples=["8801043014809"]),
    AfterValidator(_validate),
]
