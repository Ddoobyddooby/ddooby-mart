"""매칭 추천 판정 — DB 없는 순수 함수 (T15, docs/api/contract.md 5.10절).

신호(강한 순): 바코드 → 그 마트 라벨 키 → 상품 이름·별칭 키 → 이름 키 부분 일치.
순서는 결정적: 신호 계층 → 규격(MATCH > UNKNOWN > MISMATCH) → 실효 활성 우선 → id.
미리 선택은 확실할 때만(2026-12-22 사용자 결정): 1순위가 바코드·마트 라벨, 규격 MATCH 확인, 실효
활성, 1순위 계층에 다른 상품 없음, 보류 아님. 그 밖은 후보만(확정은 T16 관리자, BR-005).
"""

import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, get_args

from app.core.barcode import BarcodeError, clean_barcode, to_gtin
from app.modules.comparison.units import CONVERTIBLE

Signal = Literal["barcode", "store_label", "name", "alias", "partial"]
SpecMatch = Literal["MATCH", "MISMATCH", "UNKNOWN"]
Decision = Literal["PRESELECTED", "CANDIDATES", "HOLD", "NO_MATCH"]
HoldReason = Literal["barcode_conflict", "spec_mismatch_only", "inactive_only"]
BarcodeExcluded = Literal["barcode_invalid", "barcode_restricted"]

SIGNALS: tuple[Signal, ...] = get_args(Signal)  # 강한 순
TIER: dict[Signal, int] = {"barcode": 0, "store_label": 1, "name": 2, "alias": 2, "partial": 3}
NAME_SIGNALS = frozenset[Signal]({"store_label", "name", "alias"})
SPEC_RANK: dict[SpecMatch, int] = {"MATCH": 0, "UNKNOWN": 1, "MISMATCH": 2}
MAX_CANDIDATES = 5
QUANTITY_FIELDS = frozenset({"quantity", "quantity_unit"})


@dataclass(frozen=True)
class Spec:
    quantity: Decimal | None
    unit: str | None
    pack_count: int | None


@dataclass(frozen=True)
class Product:
    id: uuid.UUID
    spec: Spec
    active: bool  # 상품·상품군·카테고리 실효 활성
    store_product_active: bool | None  # 그 마트 매핑의 실효 활성. 매핑 없으면 None


@dataclass(frozen=True)
class Candidate:
    product: Product
    signals: tuple[Signal, ...]  # SIGNALS 순
    spec: SpecMatch

    @property
    def tier(self) -> int:
        return TIER[self.signals[0]]


@dataclass(frozen=True)
class Result:
    decision: Decision
    preselected: uuid.UUID | None
    hold_reasons: tuple[HoldReason, ...]
    candidates: tuple[Candidate, ...]  # 최대 MAX_CANDIDATES


def barcode_gtin(raw: str | None) -> tuple[str | None, BarcodeExcluded | None]:
    """신호로 쓸 GTIN-14, 또는 뺀 이유. 비어 있으면 둘 다 None."""
    if raw is None or not raw.strip():
        return None, None
    try:
        return to_gtin(clean_barcode(raw)), None
    except BarcodeError as exc:
        return None, "barcode_restricted" if exc.type == "restricted_barcode" else "barcode_invalid"


def compare_spec(item: Spec, product: Spec, uncertain: Collection[str] = ()) -> SpecMatch:
    """환산 수량과 입수가 같으면 MATCH. 어느 쪽이라도 비거나 환산할 수 없으면 UNKNOWN.

    g·kg, mL·L은 환산하고 차원이 다르면(g ↔ mL ↔ ea) MISMATCH. 단·망·팩·모르는 단위는 같은
    단위끼리만 수량을 비교한다.

    환산 수량(수량·단위)과 입수는 따로 본다. 추출이 확실한 쪽이 하나라도 다르면 MISMATCH, 확실한
    차이가 없고 불확실한 쪽이 있으면 UNKNOWN(재리뷰 1 S2).
    """
    if (
        item.quantity is None
        or item.unit is None
        or item.pack_count is None
        or product.quantity is None
        or product.unit is None
        or product.pack_count is None
        or item.quantity <= 0
        or item.pack_count <= 0
    ):
        return "UNKNOWN"
    if item.unit == product.unit:
        same = item.quantity == product.quantity
    else:
        a, b = CONVERTIBLE.get(item.unit), CONVERTIBLE.get(product.unit)
        if a is None or b is None:
            return "UNKNOWN"
        same = a[0] == b[0] and item.quantity * a[1] == product.quantity * b[1]
    quantity_certain = QUANTITY_FIELDS.isdisjoint(uncertain)
    pack_certain = "pack_count" not in uncertain
    if (quantity_certain and not same) or (pack_certain and item.pack_count != product.pack_count):
        return "MISMATCH"
    return "MATCH" if quantity_certain and pack_certain else "UNKNOWN"


def _rank(c: Candidate) -> tuple[int, int, bool, uuid.UUID]:
    return c.tier, SPEC_RANK[c.spec], not c.product.active, c.product.id


def decide(
    item: Spec,
    has_name: bool,
    found: Iterable[tuple[Product, Iterable[Signal]]],
    uncertain: Collection[str] = (),
) -> Result:
    """품목 하나의 판정. found = 신호가 하나 이상 있는 상품과 그 신호들(입력 순서 무관).

    uncertain = 추출이 불확실하다고 표시한 필드(`uncertain_fields`). 규격 필드가 불확실하면 규격이
    MATCH가 될 수 없고(compare_spec), 상품명·(1순위가 바코드일 때) 바코드가 불확실해도 미리
    선택하지 않는다(리뷰 1차 S1).
    """
    merged: dict[uuid.UUID, tuple[Product, set[Signal]]] = {}
    for product, signals in found:
        merged.setdefault(product.id, (product, set()))[1].update(signals)
    scored = sorted(
        (
            Candidate(
                p,
                tuple(s for s in SIGNALS if s in signals),
                compare_spec(item, p.spec, uncertain),
            )
            for p, signals in merged.values()
            if signals
        ),
        key=_rank,
    )
    if not scored:
        return Result("NO_MATCH", None, (), ())

    holds: list[HoldReason] = []
    barcode = next((c for c in scored if "barcode" in c.signals), None)
    # 부분 일치만 있는 바코드 상품도 이름 불일치로 본다(부분 일치는 다른 상품일 때가 많다)
    if barcode is not None and (
        barcode.spec == "MISMATCH" or (has_name and not NAME_SIGNALS.intersection(barcode.signals))
    ):
        holds.append("barcode_conflict")
    if all(c.spec == "MISMATCH" for c in scored):
        holds.append("spec_mismatch_only")
    if not any(c.product.active for c in scored):
        holds.append("inactive_only")

    top = scored[0]
    candidates = tuple(scored[:MAX_CANDIDATES])
    if holds:
        return Result("HOLD", None, tuple(holds), candidates)
    if (
        top.tier <= TIER["store_label"]
        and has_name  # 이름이 없으면 바코드를 대조할 수 없다
        and "product_name" not in uncertain
        and not (top.tier == TIER["barcode"] and "barcode" in uncertain)
        and top.spec == "MATCH"
        and top.product.active
        and top.product.store_product_active is not False
        and all(c.tier > top.tier for c in scored[1:])
        # 다른 활성 상품에 그 마트의 실효 활성 라벨이 규격까지 맞으면 하나를 고르지 않는다(S2)
        and not any(
            "store_label" in c.signals
            and c.product.active
            and c.product.store_product_active is True
            and c.spec == "MATCH"
            for c in scored[1:]
        )
    ):
        return Result("PRESELECTED", top.product.id, (), candidates)
    return Result("CANDIDATES", None, (), candidates)
