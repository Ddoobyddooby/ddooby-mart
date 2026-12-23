"""T22 검색어 해석·정렬·커서 조건(contract 5.16절). DB 없이 도는 순수 함수."""

import random
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.cursor import encode_cursor
from app.core.errors import AppError
from app.modules.comparison.model import PriceRecord, PriceType, ProductInfo
from app.modules.product import search
from app.modules.product.search import SpecTerm, Word, parse_query, spec_term
from app.modules.product.service import PUBLIC_CURSOR, _search_cursor  # pyright: ignore[reportPrivateUsage]
from app.modules.promotion.offers import display_until


def full(text: str) -> str:
    """전각 문자열(ASCII → U+FF01~FF5E). 소스에 전각 글자를 직접 쓰지 않는다(ruff RUF001)."""
    return "".join(chr(ord(c) + 0xFEE0) for c in text)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("1L", SpecTerm("mL", Decimal(1000))),
        ("1l", SpecTerm("mL", Decimal(1000))),
        ("1000ml", SpecTerm("mL", Decimal(1000))),
        ("1000mL", SpecTerm("mL", Decimal(1000))),
        ("1000㎖", SpecTerm("mL", Decimal(1000))),
        ("1.5kg", SpecTerm("g", Decimal(1500))),
        (full("1.5KG"), SpecTerm("g", Decimal(1500))),
        ("500g", SpecTerm("g", Decimal(500))),
        ("10개", SpecTerm("ea", Decimal(10))),
        ("30ea", SpecTerm("ea", Decimal(30))),
        ("1단", SpecTerm("bunch", Decimal(1))),
        ("2망", SpecTerm("net", Decimal(2))),
        ("3팩", SpecTerm("pack", Decimal(3))),
        ("우유", None),
        ("1", None),
        ("L1", None),
        ("1.2345kg", None),  # 상품 내용량처럼 소수 3자리까지
        ("1234567890g", None),
        ("1 L", None),  # 낱말 하나만 본다(공백으로 나뉜다)
        ("-1L", None),
        ("1,000ml", SpecTerm("mL", Decimal(1000))),  # 천 단위 쉼표(리뷰 S3-2)
        ("1,000.5g", SpecTerm("g", Decimal("1000.5"))),
        ("1,000,000g", SpecTerm("g", Decimal(1000000))),
        ("1,0ml", None),  # 천 단위가 아닌 쉼표
        ("10,00g", None),
        (",100g", None),
        ("1,234,567,890g", None),  # 정수 10자리
    ],
)
def test_spec_term(word: str, expected: SpecTerm | None) -> None:
    assert spec_term(word) == expected


def test_parse_text_query() -> None:
    query = parse_query("서울 우유 1L 우유")
    assert (query.kind, query.text, query.gtin, query.barcode_issue) == (
        "text",
        "서울 우유 1L 우유",
        None,
        None,
    )
    assert [w.text for w in query.words] == ["서울", "우유", "1L"]  # 같은 낱말은 한 번
    assert [w.spec for w in query.words] == [None, None, SpecTerm("mL", Decimal(1000))]
    assert parse_query(None).words == () and parse_query(None).text is None


@pytest.mark.parametrize(
    ("q", "gtin"),
    [
        ("8801043014809", "08801043014809"),
        ("880-1043-01480-9", "08801043014809"),
        ("8801043 014809", "08801043014809"),
        ("036000291452", "00036000291452"),
        ("96385074", "00000096385074"),
        ("18801043014806", "18801043014806"),
    ],
)
def test_parse_barcode(q: str, gtin: str) -> None:
    query = parse_query(q)
    assert (query.kind, query.gtin, query.barcode_issue, query.words) == ("barcode", gtin, None, ())


@pytest.mark.parametrize(
    ("q", "issue"),
    [
        ("8801043014808", "invalid"),  # 체크 숫자
        ("2000000000008", "restricted"),  # 매장 내 번호
        ("9912345678909", "restricted"),  # 쿠폰
    ],
)
def test_parse_barcode_issue(q: str, issue: str) -> None:
    query = parse_query(q)
    assert (query.kind, query.gtin, query.barcode_issue) == ("barcode", None, issue)


@pytest.mark.parametrize(
    "q", ["1234567", "123456789", "12345678901", "880104301480912", full("8801043014809")]
)
def test_other_numbers_are_text(q: str) -> None:
    assert parse_query(q).kind == "text"


def test_fingerprint_changes_with_each_condition() -> None:
    group = uuid.uuid4()
    base = search.fingerprint("r", "우유", "c", group)
    others = {
        search.fingerprint("r2", "우유", "c", group),
        search.fingerprint("r", "두유", "c", group),
        search.fingerprint("r", None, "c", group),
        search.fingerprint("r", "우유", None, group),
        search.fingerprint("r", "우유", "c", uuid.uuid4()),
        search.fingerprint("r", "우유", "c", None),
    }
    assert base == search.fingerprint("r", "우유", "c", group)
    assert base not in others and len(others) == 6


def test_cursor_condition_and_kind_are_checked() -> None:
    expected = search.fingerprint("r", None, None, None)
    pid = uuid.uuid4()
    good = encode_cursor(PUBLIC_CURSOR, [expected, 0, 2, "이름", pid])
    assert _search_cursor(good, expected) == (0, 2, "이름", pid)
    for bad in (
        encode_cursor(PUBLIC_CURSOR, ["다른 조건", 0, 2, "이름", pid]),
        encode_cursor("promotions", [expected, 0, 2, "이름", pid]),
        encode_cursor(PUBLIC_CURSOR, [expected, 0, "2", "이름", pid]),
        encode_cursor(PUBLIC_CURSOR, [expected, 0, 2, "이름"]),
    ):
        with pytest.raises(AppError) as caught:
            _search_cursor(bad, expected)
        assert caught.value.status_code == 400


def test_sort_key_order() -> None:
    a, b = uuid.UUID(int=1), uuid.UUID(int=2)
    rows = [
        {"id": b, "name": "가", "match_rank": 0, "has_regular": False, "on_deal": False},
        {"id": a, "name": "가", "match_rank": 0, "has_regular": False, "on_deal": False},
        {"id": a, "name": "나", "match_rank": 2, "has_regular": True, "on_deal": False},
        {"id": b, "name": "다", "match_rank": 1, "has_regular": False, "on_deal": True},
    ]
    ordered = sorted(rows, key=search.sort_key)
    assert [(r["name"], r["id"]) for r in ordered] == [("다", b), ("나", a), ("가", a), ("가", b)]


def _regular(observed: datetime, valid_until: datetime | None) -> PriceRecord:
    return PriceRecord(
        id=uuid.uuid4(),
        store_id=uuid.uuid4(),
        product_id=uuid.uuid4(),
        mapping_active=True,
        price_type=PriceType.REGULAR,
        sale_price=1000,
        regular_price=None,
        quantity=Decimal(1),
        quantity_unit="ea",
        pack_count=1,
        buy_count=None,
        free_count=None,
        bundle_quantity=None,
        conditions=(),
        observed_at=observed,
        valid_from=None,
        valid_until=valid_until,
        superseded=False,
        revoked=False,
        promotion=None,
    )


def test_regular_display_until() -> None:
    seen = datetime(2026, 12, 1, tzinfo=UTC)
    edge = seen + timedelta(hours=168, microseconds=1)
    assert display_until(_regular(seen, None), None) == edge
    end = seen + timedelta(hours=10)
    assert display_until(_regular(seen, end), end) == end
    assert search.earliest([None, edge, end]) == end and search.earliest([None]) is None


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        (
            "우유 2.3 L",
            [Word("우유", None), Word("2.3L", SpecTerm("mL", Decimal(2300)), ("2.3", "L"))],
        ),
        ("우유 1 L", [Word("우유", None), Word("1L", SpecTerm("mL", Decimal(1000)), ("1", "L"))]),
        ("1,000 ml", [Word("1,000ml", SpecTerm("mL", Decimal(1000)), ("1,000", "ml"))]),
        (
            "계란 30 개",
            [Word("계란", None), Word("30개", SpecTerm("ea", Decimal(30)), ("30", "개"))],
        ),
        # 단위가 아닌 낱말 앞의 숫자는 그대로 둔다
        ("3 우유", [Word("3", None), Word("우유", None)]),
        ("우유 3", [Word("우유", None), Word("3", None)]),
        # 쉼표가 천 단위가 아니면 규격은 아니지만 합친 낱말·원래 낱말 글자 일치는 남는다
        ("1,0 L", [Word("1,0L", None, ("1,0", "L"))]),
        ("L 2", [Word("L", None), Word("2", None)]),
    ],
)
def test_number_and_unit_are_joined(q: str, expected: list[Word]) -> None:
    assert list(parse_query(q).words) == expected


# ── has_regular ≡ regular_summary is not None (리뷰 S3-1: 운영 assert 대신 테스트로 고정) ──

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)


def _product(quantity: Decimal | None, unit: str | None, base_unit: str = "g") -> ProductInfo:
    return ProductInfo(
        id=uuid.UUID(int=7),
        group_id=uuid.UUID(int=8),
        product_type="FRESH" if unit in (None, "net", "pack", "bunch") else "STANDARD",
        active=True,
        brand_key=None,
        origin_key=None,
        grade_key=None,
        variety_key=None,
        storage=None,
        quantity=quantity,
        quantity_unit=unit,
        pack_count=1,
        base_quantity=Decimal(100),
        base_unit=base_unit,
    )


PRODUCTS = [
    _product(Decimal(120), "g"),
    _product(Decimal(1), "kg"),
    _product(None, None),
    _product(None, None, "ea"),
    _product(Decimal(1), "net"),
    _product(Decimal(2), "pack"),
    _product(Decimal(10), "ea", "ea"),
]
SPECS = [
    (Decimal(120), "g", 1),
    (Decimal(1), "kg", 1),
    (Decimal(1000), "g", 1),
    (Decimal(500), "g", 1),
    (Decimal(1), "net", 1),
    (Decimal(2), "pack", 1),
    (Decimal(10), "ea", 1),
    (Decimal(1), "L", 1),
    (Decimal(120), "g", 5),
]
OFFSETS = [
    timedelta(0),
    timedelta(hours=-1),
    timedelta(hours=-168),
    timedelta(hours=-168, microseconds=-1),
    timedelta(minutes=5),
    timedelta(minutes=5, microseconds=1),
    timedelta(hours=-30),
]
PERIODS = [None, None, None, timedelta(hours=-1), timedelta(hours=1), timedelta(0)]


def _random_record(rng: random.Random, product: ProductInfo) -> PriceRecord:
    quantity, unit, pack = rng.choice(SPECS)
    start, end = rng.choice(PERIODS), rng.choice(PERIODS)
    return PriceRecord(
        id=uuid.UUID(int=rng.getrandbits(128)),
        store_id=uuid.UUID(int=rng.randint(1, 4)),
        product_id=product.id,
        mapping_active=True,
        price_type=PriceType.REGULAR,
        sale_price=rng.choice([1000, 990, 2500, 1000, 990, 0, -1]),
        regular_price=None,
        quantity=quantity,
        quantity_unit=unit,
        pack_count=pack,
        buy_count=None,
        free_count=None,
        bundle_quantity=None,
        conditions=(),
        observed_at=NOW + rng.choice(OFFSETS),
        valid_from=None if start is None else NOW + start,
        valid_until=None if end is None else NOW + end,
        superseded=False,
        revoked=False,
        promotion=None,
    )


def test_has_regular_matches_summary_for_random_records() -> None:
    rng = random.Random(22)
    seen = {True: 0, False: 0}
    for _ in range(3000):
        product = rng.choice(PRODUCTS)
        records = [_random_record(rng, product) for _ in range(rng.randint(0, 5))]
        sources = {r.id: "MANUAL" for r in records}
        now = NOW + rng.choice([timedelta(0), timedelta(microseconds=1), timedelta(hours=1)])
        summary = search.regular_summary(product, records, sources, now)
        assert search.has_regular(product, records, now) == (summary is not None), (
            product,
            records,
        )
        seen[summary is not None] += 1
    assert min(seen.values()) > 300  # 양쪽 경우가 충분히 나왔다
