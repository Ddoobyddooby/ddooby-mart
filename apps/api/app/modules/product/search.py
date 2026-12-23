"""공개 상품 검색 판정(T22, contract 5.16절). DB를 읽지 않는 함수만 둔다.

- 검색어 해석: 바코드(공백·하이픈을 뺀 8·12·13·14자리 숫자)인지, 글자 검색이면 낱말과 규격 낱말
- 일반가 요약: T09 엔진 `compare`를 상품마다 그대로 돌려 EXACT·REGULAR 통계를 읽는다(가격 규칙을
  새로 쓰지 않는다). 그래서 단일 상품 비교 결과와 목록 값이 항상 같다
- 정렬: 가격 있는 상품 → 일치 정도 → 이름 → id. 가격이 싼 순서가 아니다
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.barcode import BarcodeError, clean_barcode, to_gtin
from app.db.connection import Row
from app.modules.comparison.engine import (
    compare,
    comparison_value,
    exclusion,
    to_utc,
    valid_amount,
    value_kind,
)
from app.modules.comparison.model import (
    Bucket,
    ComparisonInput,
    ComparisonType,
    PriceRecord,
    PriceType,
    ProductInfo,
    ValueKind,
)
from app.modules.comparison.output import decimal2
from app.modules.promotion.offers import display_until

_BARCODE = re.compile(r"[0-9]{8}|[0-9]{12,14}")
_BARCODE_STRIP = re.compile(r"[\s-]+")
# 규격 낱말: 수량 + 단위. NFKC·소문자 뒤에 본다. 정수부의 천 단위 쉼표(1,000)는 허용하고 뺀 뒤
# 상품 내용량과 같은 범위(정수 9자리·소수 3자리 이하)인지 본다
_SPEC = re.compile(r"([0-9][0-9,]*(?:\.[0-9]{1,3})?)(kg|g|ml|l|ea|개|단|망|팩)")
_GROUPED = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+")
_AMOUNT = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,3})?")
# 단위와 띄어 쓴 수량 낱말(`2.3 L`·`1,000 ml`의 앞 낱말)
_NUMBER_WORD = re.compile(r"[0-9][0-9,]*(?:\.[0-9]+)?")
# 단위 → (상품 수량 단위의 환산 차원, 배수). 환산 차원은 SQL `_DIMENSION`과 같다
_SPEC_UNITS: dict[str, tuple[str, int]] = {
    "g": ("g", 1),
    "kg": ("g", 1000),
    "ml": ("mL", 1),
    "l": ("mL", 1000),
    "ea": ("ea", 1),
    "개": ("ea", 1),
    "단": ("bunch", 1),
    "망": ("net", 1),
    "팩": ("pack", 1),
}


@dataclass(frozen=True)
class SpecTerm:
    dimension: str  # g·mL·ea·bunch·net·pack
    amount: Decimal  # 환산한 양(kg→g, L→mL)


@dataclass(frozen=True)
class Word:
    """낱말 하나의 조건: 글자 일치 OR 규격 일치 OR (나뉜 낱말 모두 글자 일치)."""

    # 이름·브랜드·별칭·상품군 이름의 비교 키 부분 일치(키 계산은 DB `app.product_text_key`)
    text: str
    spec: SpecTerm | None  # 규격으로도 읽히면 그 값(글자 일치와 OR)
    # 수량과 단위를 띄어 써서 합친 낱말이면 원래 두 낱말. 둘 다 글자로 맞아도 일치한다
    # (합치기 전보다 결과가 줄지 않게)
    parts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Query:
    kind: str  # text·barcode
    text: str | None  # 정리한 글자 검색어(일치 정도 계산용). 바코드·빈 검색은 None
    words: tuple[Word, ...]
    gtin: str | None  # 바코드로 찾을 GTIN-14
    barcode_issue: str | None  # invalid·restricted


def _fold(word: str) -> str:
    return unicodedata.normalize("NFKC", word).lower()


def spec_term(word: str) -> SpecTerm | None:
    """`1L`·`1000ml`·`1,000ml`·`1.5kg`·`10개` 등. NFKC(`㎖`→`mL`, 전각 숫자) 뒤 대소문자 무시."""
    match = _SPEC.fullmatch(_fold(word))
    if match is None:
        return None
    integer, dot, fraction = match.group(1).partition(".")
    if "," in integer:
        if not _GROUPED.fullmatch(integer):
            return None
        integer = integer.replace(",", "")
    number = integer + dot + fraction
    if not _AMOUNT.fullmatch(number):
        return None
    dimension, factor = _SPEC_UNITS[match.group(2)]
    return SpecTerm(dimension, Decimal(number) * factor)


def _words(q: str) -> tuple[Word, ...]:
    """공백으로 나눈 낱말. 수량 낱말 바로 뒤가 단위 낱말이면(`2.3 L`) 한 낱말로 합친다."""
    tokens = q.split()
    words: list[Word] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        unit = tokens[i + 1] if i + 1 < len(tokens) else None
        if unit is not None and _NUMBER_WORD.fullmatch(_fold(token)) and _fold(unit) in _SPEC_UNITS:
            joined = token + unit
            words.append(Word(joined, spec_term(joined), (token, unit)))
            i += 2
        else:
            words.append(Word(token, spec_term(token)))
            i += 1
    return tuple(dict.fromkeys(words))  # 같은 낱말은 한 번만(조건이 같다)


def parse_query(q: str | None) -> Query:
    """q는 이미 정리한 값(앞뒤 공백 제거, 1~100자) 또는 None(조건 없음)."""
    if q is None:
        return Query("text", None, (), None, None)
    compact = _BARCODE_STRIP.sub("", q)
    if _BARCODE.fullmatch(compact):
        # 규칙은 /products/barcode/{code}와 같다(app.core.barcode). 문제가 있어도 200 + 빈 목록
        try:
            raw = clean_barcode(compact)
        except BarcodeError as exc:
            issue = "restricted" if exc.type == "restricted_barcode" else "invalid"
            return Query("barcode", None, (), None, issue)
        return Query("barcode", None, (), to_gtin(raw), None)
    return Query("text", q, _words(q), None, None)


def fingerprint(region: str, query: str | None, category: str | None, group: UUID | None) -> str:
    """커서가 발급된 조건. 다른 조건으로 이어 쓰면 400(contract 5.16)."""
    raw = json.dumps([region, query, category, None if group is None else str(group)])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


# ───────────────────────────── 일반가 요약 ─────────────────────────────


def product_info(row: Row) -> ProductInfo:
    # EXACT(자기 자신)만 보므로 속성 키는 쓰이지 않는다. 후보는 실효 활성 상품뿐이다
    return ProductInfo(
        id=row["id"],
        group_id=row["group_id"],
        product_type=row["product_type"],
        active=True,
        brand_key=None,
        origin_key=None,
        grade_key=None,
        variety_key=None,
        storage=None,
        quantity=row["quantity"],
        quantity_unit=row["quantity_unit"],
        pack_count=row["pack_count"],
        base_quantity=row["base_quantity"],
        base_unit=row["base_unit"],
    )


def price_record(row: Row) -> PriceRecord:
    """현재(정정·철회 아님)·실효 활성 매핑의 일반가 기록. 걸러진 조건은 엔진도 같게 판정한다."""
    conditions: dict[str, Any] = row["conditions"] or {}
    return PriceRecord(
        id=row["id"],
        store_id=row["store_id"],
        product_id=row["product_id"],
        mapping_active=True,
        price_type=PriceType(row["price_type"]),
        sale_price=row["sale_price"],
        regular_price=row["regular_price"],
        quantity=row["quantity"],
        quantity_unit=row["quantity_unit"],
        pack_count=row["pack_count"],
        buy_count=row["buy_count"],
        free_count=row["free_count"],
        bundle_quantity=conditions.get("bundle_quantity"),
        conditions=tuple(sorted(conditions.items())),
        observed_at=row["observed_at"],
        valid_from=row["valid_from"],
        valid_until=row["valid_until"],
        superseded=False,
        revoked=False,
        promotion=None,
    )


def has_regular(product: ProductInfo, records: Iterable[PriceRecord], now: datetime) -> bool:
    """EXACT·REGULAR 통계 후보가 하나라도 있는가(= `regular_summary`가 None이 아닌가).

    정렬에는 일반가 유무만 필요하다. 모든 상품에 `compare`를 돌리지 않고, `compare`가 기록마다 쓰는
    판정(금액 → 비교 값 → 제외 사유)을 그대로 써서 첫 후보에서 멈춘다. 요약 값은 응답에 실을
    상품에만 `regular_summary`로 계산한다.
    """
    now = now.astimezone(UTC)
    for raw in records:
        record = to_utc(raw)
        priced = valid_amount(record.sale_price)
        value = comparison_value(record, product, ComparisonType.EXACT, product) if priced else None
        if exclusion(record, product, value, now) is None:
            return True
    return False


@dataclass(frozen=True)
class Regular:
    record: PriceRecord
    summary: dict[str, Any]
    refresh_at: datetime | None  # 대표 기록 중 가장 먼저 표시할 수 없게 되는 시각


def regular_summary(
    product: ProductInfo, records: Sequence[PriceRecord], sources: dict[UUID, str], now: datetime
) -> Regular | None:
    """EXACT·REGULAR 통계(5.4)의 대표가 중 비교 값 최저 1건과 대표가 있는 마트 수.

    최저가 같으면 마트 id(문자열) 순 첫째 — 엔진의 `lowest_stores` 순서와 같다.
    """
    if not records:
        return None
    result = compare(ComparisonInput(product.id, (product,), tuple(records)), now)
    group = result.group(ComparisonType.EXACT, Bucket.REGULAR)
    if group.store_count == 0:
        return None
    reps = [result.record(i) for i in group.representatives]
    best = min(reps, key=lambda r: (r.value, str(r.store_id)))
    assert best.value is not None
    per_unit = value_kind(product) == ValueKind.PER_UNIT
    by_id = {r.id: r for r in records}
    record = by_id[best.record_id]
    boundaries = [
        until
        for rep in reps
        if (until := display_until(by_id[rep.record_id], by_id[rep.record_id].valid_until))
        is not None
    ]
    return Regular(
        record=record,
        summary={
            "sale_price": Decimal(best.sale_price),
            "unit_price": {
                "value": decimal2(best.value),
                "base_quantity": Decimal(1) if per_unit else product.base_quantity,
                "base_unit": product.quantity_unit if per_unit else product.base_unit,
            },
            "quantity": record.quantity,
            "quantity_unit": record.quantity_unit,
            "pack_count": record.pack_count,
            "store_count": group.store_count,
            "observed_at": record.observed_at,
            "source_type": sources[record.id],
        },
        refresh_at=min(boundaries, default=None),
    )


# ───────────────────────────── 정렬 ─────────────────────────────


def sort_key(row: dict[str, Any]) -> tuple[int, int, str, UUID]:
    """가격 있는 상품(일반가 또는 행사 중) → 일치 정도 → 이름 → id."""
    priced = row["has_regular"] or row["on_deal"]
    return (0 if priced else 1, row["match_rank"], row["name"], row["id"])


def earliest(values: Iterable[datetime | None]) -> datetime | None:
    return min((v for v in values if v is not None), default=None)
