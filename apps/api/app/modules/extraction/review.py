"""추출 후보의 검수 오류 (T13, docs/api/contract.md 5.7.4절).

구조는 맞지만 값이 공개 가격 규칙에 맞지 않는 것을 **값을 바꾸지 않고** 표시한다(버리거나 승인
가능한 값으로 고치지 않는다, 사용자 결정 2026-12-21). 저장된 값에서 매번 계산한다(규칙이 바뀌어도
저장값은 그대로). 규칙은 가격 입력 검증(price/service.py `_rule_errors`)·상품 규격과 같은 기준이다.

오류는 `{field, type}`. type: `missing`(공개에 필요한 값이 null, 상품명은 공백뿐이어도) ·
`out_of_range` · `below_sale` ·
`not_allowed`(그 가격 유형에 쓰지 않는 값) ·
`unknown_unit` · `invalid_format` · `range`(기간 순서) ·
바코드 검사 type(`value_error`·`invalid_check_digit`·`restricted_barcode`).
"""

import re
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal

from app.core.barcode import BarcodeError, clean_barcode
from app.db.schema import MAX_PRICE_WON, QUANTITY_UNITS
from app.modules.product.schemas import PACK_COUNT_MAX

ReviewError = dict[str, str]


def _err(field: str, kind: str) -> ReviewError:
    return {"field": field, "type": kind}


def _in(value: object, low: int, high: int) -> bool:
    return isinstance(value, int | Decimal) and low <= value <= high


def item_errors(item: Mapping[str, object]) -> list[ReviewError]:
    errors: list[ReviewError] = []
    kind = item["price_type"]
    sale, regular = item["sale_price"], item["regular_price"]

    name = item["product_name"]
    if name is None or (isinstance(name, str) and not name.strip()):
        errors.append(_err("product_name", "missing"))
    if kind is None:
        errors.append(_err("price_type", "missing"))
    # 판매가 null = 가격 확정 불가. 판독한 0과 null은 다르다(0은 범위 오류)
    if sale is None:
        errors.append(_err("sale_price", "missing"))
    elif not _in(sale, 1, MAX_PRICE_WON):
        errors.append(_err("sale_price", "out_of_range"))
    if regular is not None:
        if not _in(regular, 1, MAX_PRICE_WON):
            errors.append(_err("regular_price", "out_of_range"))
        elif (
            isinstance(sale, int | Decimal)
            and isinstance(regular, int | Decimal)
            and 0 < sale <= MAX_PRICE_WON
            and regular < sale
        ):
            # 정상가 = 판매가는 허용, 1원이라도 낮으면 오류(판매가가 범위 밖이면 비교하지 않음)
            errors.append(_err("regular_price", "below_sale"))

    if kind is not None:
        for field in ("buy_count", "free_count"):
            value = item[field]
            if kind == "MULTIBUY":
                if value is None:
                    errors.append(_err(field, "missing"))
                elif not _in(value, 1, 99):
                    errors.append(_err(field, "out_of_range"))
            elif value is not None:
                errors.append(_err(field, "not_allowed"))
        bundle = item["bundle_quantity"]
        if kind == "BULK":
            if bundle is None:
                errors.append(_err("bundle_quantity", "missing"))
            elif not _in(bundle, 2, 99):
                errors.append(_err("bundle_quantity", "out_of_range"))
        elif bundle is not None:
            errors.append(_err("bundle_quantity", "not_allowed"))
        description = item["condition_description"]
        blank = description is None or (isinstance(description, str) and not description.strip())
        if kind in ("MEMBER", "CARD") and blank:
            errors.append(_err("condition_description", "missing"))
        if kind == "REGULAR" and not blank:
            errors.append(_err("condition_description", "not_allowed"))

    quantity = item["quantity"]
    if quantity is not None and not (isinstance(quantity, Decimal) and quantity > 0):
        errors.append(_err("quantity", "out_of_range"))
    unit = item["quantity_unit"]
    if unit is not None and unit not in QUANTITY_UNITS:
        errors.append(_err("quantity_unit", "unknown_unit"))
    pack = item["pack_count"]
    if pack is not None and not _in(pack, 1, PACK_COUNT_MAX):
        errors.append(_err("pack_count", "out_of_range"))
    barcode = item["barcode"]
    if isinstance(barcode, str):
        try:
            clean_barcode(barcode)
        except BarcodeError as exc:
            errors.append(_err("barcode", exc.type))
    return errors


def approval_errors(item: Mapping[str, object]) -> list[ReviewError]:
    """승인을 막는 오류(T16, contract 5.12.4).

    DB도 같은 규칙으로 막는다(collection_items_approved_valid·_quantity·_product_active).
    바코드 오류는 매칭 신호의 문제일 뿐 가격에 쓰지 않으므로 막지 않는다.
    """
    errors = [e for e in item_errors(item) if e["field"] != "barcode"]
    if item["matched_product_id"] is None:
        errors.append(_err("matched_product_id", "missing"))
    elif item["matched_active"] is not True:
        errors.append(_err("matched_product_id", "inactive"))
    elif item["matched_quantity"] is None:
        # 규격 없는 상품(무게를 재서 파는 신선식품)은 품목의 내용량이 가격 규격이 된다
        errors += [_err(f, "missing") for f in ("quantity", "quantity_unit") if item[f] is None]
    return errors


# 모양을 먼저 본다(fromisoformat은 20261221·2026-W51-1·오프셋·공백 구분 등도 받는다). ASCII 숫자만
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DATETIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")


def _date(value: str) -> date | None:
    if not _DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)  # 달력 유효성(윤일 포함)
    except ValueError:
        return None


def _observed_ok(value: str) -> bool:
    if _DATE_RE.fullmatch(value):
        return _date(value) is not None
    if not _DATETIME_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except ValueError:
        return False
    return True


def document_errors(document: Mapping[str, object]) -> list[ReviewError]:
    """관측 일시는 YYYY-MM-DD 또는 YYYY-MM-DDTHH:MM(초·오프셋 불허), 행사 기간은 YYYY-MM-DD.

    행사 마지막 날은 적힌 날짜 그대로다(공개할 때 다음 날 00:00 KST로 바꾸는 것은 T17).
    """
    errors: list[ReviewError] = []
    observed = document["observed_at"]
    if isinstance(observed, str) and not _observed_ok(observed):
        errors.append(_err("observed_at", "invalid_format"))
    parsed: dict[str, date | None] = {}
    for field in ("promotion_start", "promotion_end"):
        value = document[field]
        if isinstance(value, str):
            parsed[field] = _date(value)
            if parsed[field] is None:
                errors.append(_err(field, "invalid_format"))
    start, end = parsed.get("promotion_start"), parsed.get("promotion_end")
    if start is not None and end is not None and end < start:
        errors.append(_err("promotion_end", "range"))
    return errors
