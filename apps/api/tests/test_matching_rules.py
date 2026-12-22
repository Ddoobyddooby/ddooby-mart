"""매칭 추천 판정 순수 함수 (T15, docs/api/contract.md 5.10절)."""

import random
import uuid
from collections.abc import Iterable
from decimal import Decimal

import pytest

from app.modules.matching.rules import (
    Product,
    Signal,
    Spec,
    barcode_gtin,
    compare_spec,
    decide,
)

RAMEN = Spec(Decimal(120), "g", 5)


def product(
    n: int,
    spec: Spec = RAMEN,
    active: bool = True,
    store_product_active: bool | None = None,
) -> Product:
    return Product(uuid.UUID(int=n), spec, active, store_product_active)


def run(
    *found: tuple[Product, Iterable[Signal]],
    item: Spec = RAMEN,
    has_name: bool = True,
    uncertain: tuple[str, ...] = (),
):
    return decide(item, has_name, list(found), uncertain)


# ─────────────────────────── 판정 ───────────────────────────


def test_barcode_with_name_and_spec_match_is_preselected() -> None:
    p = product(1)
    r = run((p, ["barcode", "name"]))
    assert r.decision == "PRESELECTED" and r.preselected == p.id and r.hold_reasons == ()
    assert r.candidates[0].signals == ("barcode", "name") and r.candidates[0].spec == "MATCH"


@pytest.mark.parametrize("other", [[], ["partial"]])
def test_barcode_with_different_name_is_conflict(other: list[Signal]) -> None:
    r = run((product(1), ["barcode", *other]))
    assert r.decision == "HOLD" and r.hold_reasons == ("barcode_conflict",)
    assert r.preselected is None and len(r.candidates) == 1


def test_barcode_conflict_even_when_name_matches_another_product() -> None:
    r = run((product(1), ["barcode"]), (product(2), ["store_label"]))
    assert r.decision == "HOLD" and r.hold_reasons == ("barcode_conflict",)


def test_barcode_with_spec_mismatch_is_conflict() -> None:
    r = run((product(1, Spec(Decimal(130), "g", 5)), ["barcode", "name"]))
    assert r.decision == "HOLD"
    assert r.hold_reasons == ("barcode_conflict", "spec_mismatch_only")


@pytest.mark.parametrize(
    "item", [Spec(None, None, None), Spec(Decimal(120), "g", None), Spec(Decimal(120), "봉", 5)]
)
def test_spec_unknown_is_not_preselected(item: Spec) -> None:
    r = run((product(1), ["barcode", "name"]), item=item)
    assert r.decision == "CANDIDATES" and r.preselected is None
    assert r.candidates[0].spec == "UNKNOWN"


def test_barcode_without_item_name_is_not_preselected() -> None:
    r = run((product(1), ["barcode"]), has_name=False)
    assert r.decision == "CANDIDATES" and r.hold_reasons == ()


def test_store_label_match_is_preselected() -> None:
    p = product(1, store_product_active=True)
    r = run((product(2), ["partial"]), (p, ["store_label", "name"]))
    assert r.decision == "PRESELECTED" and r.preselected == p.id
    assert [c.product.id for c in r.candidates] == [p.id, uuid.UUID(int=2)]


def test_inactive_store_product_is_not_preselected() -> None:
    r = run((product(1, store_product_active=False), ["store_label"]))
    assert r.decision == "CANDIDATES"


def test_name_key_only_gives_candidates() -> None:
    r = run((product(1), ["name"]), (product(2), ["alias"]))
    assert r.decision == "CANDIDATES" and r.preselected is None and len(r.candidates) == 2


def test_tie_on_top_tier_gives_candidates_not_hold() -> None:
    # 원산지만 다른 두 상품이 같은 마트 라벨 — 1순위가 하나가 아니다
    r = run((product(1), ["store_label"]), (product(2), ["store_label"]))
    assert r.decision == "CANDIDATES" and r.hold_reasons == () and r.preselected is None


def test_inactive_tie_still_blocks_preselection() -> None:
    r = run((product(1), ["store_label"]), (product(2, active=False), ["store_label"]))
    assert r.decision == "CANDIDATES"


def test_all_inactive_is_hold() -> None:
    r = run((product(1, active=False), ["store_label"]), (product(2, active=False), ["partial"]))
    assert r.decision == "HOLD" and r.hold_reasons == ("inactive_only",)


def test_all_spec_mismatch_is_hold() -> None:
    other = Spec(Decimal(1), "kg", 1)
    r = run((product(1, other), ["name"]), (product(2, other), ["partial"]))
    assert r.decision == "HOLD" and r.hold_reasons == ("spec_mismatch_only",)


def test_no_candidates_is_no_match() -> None:
    r = run()
    assert r.decision == "NO_MATCH" and r.candidates == () and r.hold_reasons == ()
    assert run((product(1), [])).decision == "NO_MATCH"


def test_cap_and_deterministic_order() -> None:
    mismatch = Spec(Decimal(1), "kg", 1)
    found: list[tuple[Product, list[Signal]]] = [
        (product(9), ["partial"]),
        (product(8, active=False), ["name"]),
        (product(7), ["name"]),
        (product(6, mismatch), ["name"]),
        (product(5, Spec(None, None, None)), ["name"]),
        (product(4), ["alias"]),
        (product(3), ["store_label"]),
    ]
    first = run(*found)
    for seed in range(5):
        shuffled = found[:]
        random.Random(seed).shuffle(shuffled)
        assert run(*shuffled) == first
    # 라벨 → 이름·별칭(MATCH 활성 id순 → MATCH 비활성 → UNKNOWN → MISMATCH) → 부분 일치. 5개까지
    assert [c.product.id.int for c in first.candidates] == [3, 4, 7, 8, 5]
    assert first.decision == "PRESELECTED"


def test_signals_from_several_rows_are_merged_in_strength_order() -> None:
    p = product(1)
    r = run((p, ["name"]), (p, ["barcode"]), (p, ["partial", "alias"]))
    assert r.candidates[0].signals == ("barcode", "name", "alias", "partial")


# ─────────────────── 불확실 표시 (리뷰 1차 S1) ───────────────────


@pytest.mark.parametrize("field", ["quantity", "quantity_unit", "pack_count"])
def test_uncertain_spec_field_makes_spec_unknown(field: str) -> None:
    r = run((product(1), ["barcode", "name"]), uncertain=(field,))
    assert r.decision == "CANDIDATES" and r.preselected is None
    assert r.candidates[0].spec == "UNKNOWN"


@pytest.mark.parametrize(
    ("signals", "field"),
    [
        (["barcode", "name"], "barcode"),
        (["barcode", "name"], "product_name"),
        (["store_label"], "product_name"),
    ],
)
def test_uncertain_basis_blocks_preselection(signals: list[Signal], field: str) -> None:
    r = run((product(1), signals), uncertain=(field,))
    assert r.decision == "CANDIDATES" and r.preselected is None
    assert r.candidates[0].spec == "MATCH"


def test_uncertain_barcode_does_not_matter_for_store_label_top() -> None:
    r = run((product(1), ["store_label"]), uncertain=("barcode",))
    assert r.decision == "PRESELECTED"


@pytest.mark.parametrize("field", ["sale_price", "regular_price", "brand", "price_type"])
def test_unrelated_uncertain_field_keeps_preselection(field: str) -> None:
    r = run((product(1), ["barcode", "name"]), uncertain=(field,))
    assert r.decision == "PRESELECTED"


ONE_500G = Spec(Decimal(500), "g", 1)


@pytest.mark.parametrize(
    ("item", "field"),
    [
        (Spec(Decimal(500), "g", 5), "quantity"),  # 입수 차이는 확실
        (Spec(Decimal(500), "kg", 5), "quantity_unit"),
        (Spec(Decimal(100), "g", 1), "pack_count"),  # 수량 차이는 확실
        (Spec(Decimal(500), "mL", 1), "pack_count"),  # 차원 차이는 확실
    ],
)
def test_certain_spec_difference_is_kept_as_hold(item: Spec, field: str) -> None:
    r = run((product(1, ONE_500G), ["barcode", "name"]), item=item, uncertain=(field,))
    assert r.candidates[0].spec == "MISMATCH" and r.preselected is None
    assert r.decision == "HOLD"
    assert r.hold_reasons == ("barcode_conflict", "spec_mismatch_only")


@pytest.mark.parametrize(
    ("item", "uncertain"),
    [
        (Spec(Decimal(500), "g", 5), ("pack_count",)),
        (Spec(Decimal(100), "g", 1), ("quantity",)),
        (Spec(Decimal(500), "kg", 1), ("quantity_unit",)),
        (Spec(Decimal(100), "g", 5), ("quantity", "pack_count")),
        (Spec(Decimal(1), "봉", 5), ("quantity_unit",)),  # 비교할 수 없는 단위는 그대로 UNKNOWN
    ],
)
def test_difference_only_in_uncertain_axis_is_unknown(
    item: Spec, uncertain: tuple[str, ...]
) -> None:
    r = run((product(1, ONE_500G), ["barcode", "name"]), item=item, uncertain=uncertain)
    assert r.candidates[0].spec == "UNKNOWN" and r.preselected is None
    assert r.decision == "CANDIDATES" and r.hold_reasons == ()


def test_uncertain_spec_keeps_existing_hold() -> None:
    r = run((product(1), ["barcode"]), uncertain=("quantity",))
    assert r.decision == "HOLD" and r.hold_reasons == ("barcode_conflict",)


# ─────────────── 다른 상품의 같은 마트 라벨 (리뷰 1차 S2) ───────────────


def test_other_active_store_label_blocks_barcode_preselection() -> None:
    a, b = product(1), product(2, store_product_active=True)
    r = run((a, ["barcode", "name"]), (b, ["store_label"]))
    assert r.decision == "CANDIDATES" and r.hold_reasons == ()
    assert [c.product.id for c in r.candidates] == [a.id, b.id]


@pytest.mark.parametrize(
    "rival",
    [
        product(2, store_product_active=False),  # 비활성 매핑
        product(2, active=False, store_product_active=False),  # 비활성 상품
        product(2, Spec(Decimal(1), "kg", 1), store_product_active=True),  # 규격 불일치
    ],
)
def test_weak_rival_store_label_keeps_preselection(rival: Product) -> None:
    r = run((product(1), ["barcode", "name"]), (rival, ["store_label"]))
    assert r.decision == "PRESELECTED" and r.preselected == uuid.UUID(int=1)


def test_other_store_label_is_not_a_rival() -> None:
    # 다른 마트 라벨은 신호로 오지 않는다(DB가 수집 마트로 제한) — 이름 일치만 남은 경쟁 상품
    r = run((product(1), ["barcode", "name"]), (product(2), ["name"]))
    assert r.decision == "PRESELECTED"


def test_name_only_rival_does_not_block_store_label_top() -> None:
    a = product(1, store_product_active=True)
    r = run((a, ["store_label"]), (product(2), ["name"]))
    assert r.decision == "PRESELECTED" and r.preselected == a.id


# ─────────────────────────── 규격 ───────────────────────────


@pytest.mark.parametrize(
    ("item", "prod", "expected"),
    [
        (Spec(Decimal(1), "kg", 1), Spec(Decimal(1000), "g", 1), "MATCH"),
        (Spec(Decimal("1.5"), "L", 2), Spec(Decimal(1500), "mL", 2), "MATCH"),
        (Spec(Decimal(500), "mL", 1), Spec(Decimal("0.5"), "L", 1), "MATCH"),
        (Spec(Decimal(120), "g", 5), Spec(Decimal(600), "g", 1), "MISMATCH"),  # 입수 다름
        (Spec(Decimal(1), "kg", 1), Spec(Decimal(900), "g", 1), "MISMATCH"),
        (Spec(Decimal(500), "g", 1), Spec(Decimal(500), "mL", 1), "MISMATCH"),  # 차원
        (Spec(Decimal(10), "ea", 1), Spec(Decimal(10), "g", 1), "MISMATCH"),
        (Spec(Decimal(1), "pack", 1), Spec(Decimal(1), "pack", 1), "MATCH"),
        (Spec(Decimal(1), "pack", 1), Spec(Decimal(500), "g", 1), "UNKNOWN"),
        (Spec(Decimal(0), "g", 1), Spec(Decimal("0.001"), "g", 1), "UNKNOWN"),  # 범위 밖 수량
        (Spec(Decimal(120), "g", 0), Spec(Decimal(120), "g", 1), "UNKNOWN"),
        (Spec(Decimal(120), "g", 1), Spec(None, None, 1), "UNKNOWN"),
    ],
)
def test_compare_spec(item: Spec, prod: Spec, expected: str) -> None:
    assert compare_spec(item, prod) == expected


# ─────────────────────────── 바코드 ───────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, (None, None)),
        ("  ", (None, None)),
        ("8801043014809", ("08801043014809", None)),
        ("880-1043 014809", ("08801043014809", None)),
        ("88010430148", (None, "barcode_invalid")),  # 11자리
        ("8801043014808", (None, "barcode_invalid")),  # 체크 숫자
        ("2012345678903", (None, "barcode_restricted")),  # 매장 내(02/2 접두)
    ],
)
def test_barcode_gtin(raw: str | None, expected: tuple[str | None, str | None]) -> None:
    assert barcode_gtin(raw) == expected
