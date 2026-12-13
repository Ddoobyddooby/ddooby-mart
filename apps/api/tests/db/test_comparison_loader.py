"""T09 비교 입력 로더(읽기 전용) — 실제 DB, API 실행 역할(app_api) 로그인.

codex 사전 전략 4절 L01~L06. 기대값은 손계산(기준 100g, 120g 1팩).
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.modules.comparison.engine import BUCKET_OF, compare
from app.modules.comparison.loader import _QUERY, load_comparison_input  # pyright: ignore[reportPrivateUsage]
from app.modules.comparison.model import (
    Bucket,
    ComparisonResult,
    ComparisonType,
    Exclusion,
    PriceStatus,
)
from app.modules.comparison.output import decimal2
from tests.comparison.factories import N
from tests.db.conftest import Connect
from tests.db.helpers import (
    Conn,
    World,
    build_world,
    cleanup,
    insert,
    insert_price,
    new_key,
    product_values,
    revoke,
)

EXACT, UNIT, SIMILAR = ComparisonType.EXACT, ComparisonType.UNIT, ComparisonType.SIMILAR
OBSERVED = N - timedelta(hours=1)


def price(conn: Conn, w: World, sale: int, *, store: str = "a", **kw: object) -> uuid.UUID:
    sp, store_id = (w.sp_a, w.store_a) if store == "a" else (w.sp_b, w.store_b)
    values: dict[str, object] = {
        "store_id": store_id,
        "store_product_id": sp,
        "sale_price": sale,
        "quantity": Decimal(120),
        "quantity_unit": "g",
        "observed_at": OBSERVED,
    }
    values.update(kw)
    return insert_price(conn, w, **values)


def result_of(conn: Conn, w: World, product: uuid.UUID | None = None) -> ComparisonResult:
    data = load_comparison_input(conn, product or w.product, w.region, N)
    assert data is not None
    return compare(data, N)


def s2(value: Any) -> str:
    return format(decimal2(value), "f")


def test_loads_and_computes(adb: Conn, aworld: World) -> None:
    w = aworld
    price(adb, w, 1200)  # 100g당 1000
    price(adb, w, 1800, store="b")  # 1500
    result = result_of(adb, w)
    g = result.group(EXACT, Bucket.REGULAR)
    assert (s2(g.lowest), s2(g.highest), s2(g.average)) == ("1000.00", "1500.00", "1250.00")
    assert result.base_unit == "g" and result.base_quantity == Decimal(100)


def test_missing_product_or_region(adb: Conn, aworld: World) -> None:
    assert load_comparison_input(adb, uuid.uuid4(), aworld.region, N) is None
    data = load_comparison_input(adb, aworld.product, uuid.uuid4(), N)
    assert data is not None and data.records == ()


# ── L01 실효 활성·지역·상품군 ──


@pytest.mark.parametrize(
    "target",
    ["regions", "stores", "categories", "product_groups", "products", "store_products"],
)
def test_l01_effective_active(adb: Conn, aworld: World, target: str) -> None:
    w = aworld
    cheap = price(adb, w, 100)  # 오염된 싼 가격(마트 A)
    price(adb, w, 1800, store="b")
    row_id = {
        "regions": w.region,
        "stores": w.store_a,
        "categories": w.category,
        "product_groups": w.group,
        "products": w.product,
        "store_products": w.sp_a,
    }[target]
    adb.execute(
        sql.SQL("update app.{} set active = false where id = %s").format(sql.Identifier(target)),
        (row_id,),
    )
    result = result_of(adb, w)
    assert result.record(cheap).excluded == Exclusion.INACTIVE_MAPPING
    exact = result.group(EXACT, Bucket.REGULAR)
    if target in ("stores", "store_products"):
        assert exact.store_count == 1 and exact.single is not None and s2(exact.single) == "1500.00"
    else:  # 지역·카테고리·상품군·상품 비활성은 두 마트 모두에 걸린다
        assert exact.store_count == 0


def test_l01_other_region_and_group_not_loaded(adb: Conn, aworld: World) -> None:
    w = aworld
    region2 = insert(adb, "regions", {"code": f"t09-{uuid.uuid4().hex[:10]}", "name": "다른 지역"})
    store2 = insert(adb, "stores", {"region_id": region2, "name": "다른 지역 마트"})
    sp2 = insert(adb, "store_products", {"store_id": store2, "product_id": w.product})
    other_region = price(adb, w, 100, store_id=store2, store_product_id=sp2)
    group2 = insert(adb, "product_groups", {"category_id": w.category, "name": "진라면"})
    p2 = insert(adb, "products", product_values(group2))
    sp3 = insert(adb, "store_products", {"store_id": w.store_a, "product_id": p2})
    other_group = price(adb, w, 100, store_product_id=sp3)
    data = load_comparison_input(adb, w.product, w.region, N)
    assert data is not None
    ids = {r.id for r in data.records}
    assert other_region not in ids and other_group not in ids
    assert {p.id for p in data.products} == {w.product, w.product2}


# ── L02 정정 체인 ──


def test_l02_chain_latest_only_and_revoked_latest(adb: Conn, aworld: World) -> None:
    w = aworld
    a0 = price(adb, w, 120, observed_at=OBSERVED)
    a1 = price(adb, w, 960, supersedes_id=a0, observed_at=OBSERVED - timedelta(hours=2))
    a2 = price(adb, w, 1440, supersedes_id=a1, observed_at=OBSERVED - timedelta(hours=4))
    price(adb, w, 1560, store="b")
    data = load_comparison_input(adb, w.product, w.region, N)
    assert data is not None
    assert {r.id for r in data.records if r.store_id == w.store_a} == {
        a2
    }  # 정정된 원본은 읽지 않는다
    assert s2(compare(data, N).group(EXACT, Bucket.REGULAR).average) == "1250.00"
    revoke(adb, w, a2)
    result = result_of(adb, w)
    assert result.record(a2).excluded == Exclusion.REVOKED  # 철회된 최신본은 사유와 함께
    g = result.group(EXACT, Bucket.REGULAR)
    assert g.store_count == 1  # 과거 정정본은 되살아나지 않는다
    a3 = price(adb, w, 1500)
    g = result_of(adb, w).group(EXACT, Bucket.REGULAR)
    assert a3 in g.representatives and s2(g.average) == "1275.00"


def test_l02_unit_variant_same_store_counts_once(adb: Conn, aworld: World) -> None:
    w = aworld
    big = insert(
        adb,
        "products",
        product_values(w.group, quantity=Decimal(1), quantity_unit="kg", name="신라면 대용량"),
    )
    sp_big = insert(adb, "store_products", {"store_id": w.store_a, "product_id": big})
    price(adb, w, 1200)  # P: 1000
    small = price(adb, w, 9000, store_product_id=sp_big, quantity=Decimal(1), quantity_unit="kg")
    result = result_of(adb, w)
    assert result.record(small).comparison_type == UNIT
    unit = result.group(UNIT, Bucket.REGULAR)
    assert unit.store_count == 1 and s2(unit.single) == "900.00"


# ── L03 행사 ──


def test_l03_promotions(adb: Conn, aworld: World) -> None:
    w = aworld
    start, end = N - timedelta(days=1), N + timedelta(days=1)
    confirmed = insert(
        adb,
        "promotions",
        {
            "store_id": w.store_a,
            "source_id": w.source,
            "title": "확정 행사",
            "valid_from": start,
            "valid_until": end,
        },
    )
    old_obs = N - timedelta(days=10)
    ok = price(
        adb,
        w,
        960,
        price_type="PROMOTION",
        promotion_id=confirmed,
        valid_from=start,
        valid_until=end,
        observed_at=old_obs,
    )
    unknown = price(adb, w, 840, price_type="PROMOTION", promotion_id=w.promo_a)
    result = result_of(adb, w)
    assert result.record(ok).excluded is None  # 관측 10일 전이어도 행사 기간 안
    assert result.record(unknown).excluded == Exclusion.PERIOD_UNKNOWN
    assert s2(result.group(EXACT, Bucket.PROMOTION).single) == "800.00"
    adb.execute("update app.promotions set active = false where id = %s", (confirmed,))
    result = result_of(adb, w)
    assert result.record(ok).excluded == Exclusion.INACTIVE_PROMOTION
    assert result.group(EXACT, Bucket.PROMOTION).store_count == 0


# ── 읽기 창(리뷰 1차 claude S2-1) ──


def test_window_reads_recent_and_latest_outside_per_bucket(adb: Conn, aworld: World) -> None:
    """창 안(7일 이내·경계 포함, 진행 중 행사가) 전부 + 창 밖은 (마트별 상품, 묶음)마다 최근 1건."""
    w = aworld
    week = N - timedelta(days=7)
    fresh = price(adb, w, 1200)
    edge = price(adb, w, 1260, observed_at=week)  # 정확히 7일: 창 안, 통계 포함
    old1 = price(adb, w, 1320, observed_at=week - timedelta(microseconds=1))
    price(adb, w, 1380, observed_at=week - timedelta(days=2))  # 창 밖, 더 오래됨 → 안 읽음
    member = price(
        adb,
        w,
        1100,
        price_type="MEMBER",
        conditions=Jsonb({"description": "회원"}),
        observed_at=week - timedelta(days=3),
    )
    price(
        adb,
        w,
        1000,
        price_type="CARD",
        conditions=Jsonb({"description": "카드"}),
        observed_at=week - timedelta(days=4),
    )  # 같은 조건부 묶음에서 더 오래됨 → 안 읽음
    revoked_old = price(adb, w, 900, store="b", observed_at=week - timedelta(days=20))
    revoke(adb, w, revoked_old)
    start, end = N - timedelta(days=40), N + timedelta(days=1)
    running = insert(
        adb,
        "promotions",
        {
            "store_id": w.store_a,
            "source_id": w.source,
            "title": "긴 행사",
            "valid_from": start,
            "valid_until": end,
        },
    )
    promo_old = price(
        adb,
        w,
        960,
        price_type="PROMOTION",
        promotion_id=running,
        valid_from=start,
        valid_until=end,
        observed_at=N - timedelta(days=30),
    )
    promo_older = price(
        adb,
        w,
        950,
        price_type="PROMOTION",
        promotion_id=running,
        valid_from=start,
        valid_until=end,
        observed_at=N - timedelta(days=35),
    )  # 진행 중 행사가는 관측 나이와 무관하게 모두 창 안
    data = load_comparison_input(adb, w.product, w.region, N)
    assert data is not None
    assert {r.id for r in data.records} == {
        fresh,
        edge,
        old1,
        member,
        revoked_old,
        promo_old,
        promo_older,
    }
    result = compare(data, N)
    assert result.record(edge).excluded is None
    assert result.record(old1).excluded == Exclusion.STALE
    assert result.record(member).excluded == Exclusion.STALE
    assert result.record(revoked_old).excluded == Exclusion.REVOKED
    assert result.group(EXACT, Bucket.PROMOTION).representatives == (promo_old,)


@pytest.mark.parametrize("zone", ["UTC", "Asia/Seoul", "America/New_York"])
def test_window_is_absolute_168_hours_in_any_session_zone(
    adb: Conn, aworld: World, zone: str
) -> None:
    """재리뷰 1 S1-R1-1: 뉴욕 DST 시작(2026-03-08) 직후에도 창 하한은 정확히 168시간 전."""
    w = aworld
    now = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    edge = now - timedelta(hours=168)
    a = price(adb, w, 1200, observed_at=edge)  # 정확히 168시간: 창 안, KST 03-03
    b = price(adb, w, 2400, observed_at=edge + timedelta(minutes=30))  # 같은 KST 날, 더 비쌈
    c = price(adb, w, 600, observed_at=edge - timedelta(microseconds=1))  # 168시간+1µs
    adb.execute(sql.SQL("set local timezone = {}").format(sql.Literal(zone)))
    data = load_comparison_input(adb, w.product, w.region, now)
    assert data is not None
    assert {r.id for r in data.records} == {a, b, c}
    result = compare(data, now)
    g = result.group(EXACT, Bucket.REGULAR)
    assert g.representatives == (a,) and s2(g.single) == "1000.00"  # D1: 같은 날 → 낮은 값
    assert result.record(b).excluded is None
    assert result.record(c).excluded == Exclusion.STALE


@pytest.mark.parametrize(
    "zone",
    [UTC, ZoneInfo("America/New_York"), ZoneInfo("Asia/Seoul"), timezone(timedelta(hours=-10))],
    ids=["UTC", "New_York", "Seoul", "minus10"],
)
def test_now_in_any_zone_gives_same_result(adb: Conn, aworld: World, zone: tzinfo) -> None:
    """재리뷰 2 S1-R1-1: DST ZoneInfo의 aware now도 UTC로 정규화해 168시간 창이 같다."""
    w = aworld
    instant = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    edge = instant - timedelta(hours=168)
    a = price(adb, w, 1200, observed_at=edge)
    b = price(adb, w, 2400, observed_at=edge + timedelta(minutes=30))
    c = price(adb, w, 600, observed_at=edge - timedelta(microseconds=1))
    now = instant.astimezone(zone)
    data = load_comparison_input(adb, w.product, w.region, now)
    assert data is not None
    assert {r.id for r in data.records} == {a, b, c}
    result = compare(data, now)
    g = result.group(EXACT, Bucket.REGULAR)
    assert (g.representatives, g.store_count, s2(g.single)) == ((a,), 1, "1000.00")
    assert result.record(c).excluded == Exclusion.STALE
    assert result.now == instant


def test_window_outside_live_pick_needs_active_period(adb: Conn, aworld: World) -> None:
    """재리뷰 2 S2-R1-1: (a)는 철회 아님 ∧ 기간 ACTIVE. 만료가가 (a)를 차지하지 않는다."""
    w = aworld
    valid = price(adb, w, 1200, observed_at=N - timedelta(days=10))
    expired = price(
        adb, w, 1100, observed_at=N - timedelta(days=9), valid_until=N - timedelta(days=1)
    )
    gone = price(adb, w, 600, observed_at=N - timedelta(days=8))
    revoke(adb, w, gone)
    data = load_comparison_input(adb, w.product, w.region, N)
    assert data is not None
    assert {r.id for r in data.records} == {valid, gone}  # 만료가는 (a)도 (b)도 아님
    result = compare(data, N)
    assert result.record(valid).status == PriceStatus.STALE
    assert result.record(gone).excluded == Exclusion.REVOKED
    assert expired not in {r.id for r in data.records}


def test_window_outside_upcoming_does_not_take_live_pick(adb: Conn, aworld: World) -> None:
    w = aworld
    valid = price(adb, w, 1200, store="b", observed_at=N - timedelta(days=10))
    upcoming = price(
        adb, w, 900, store="b", observed_at=N - timedelta(days=9), valid_from=N + timedelta(days=1)
    )
    data = load_comparison_input(adb, w.product, w.region, N)
    assert data is not None
    assert {r.id for r in data.records} == {valid, upcoming}  # (a) 유효가 + (b) 최근 감사
    result = compare(data, N)
    assert result.record(valid).status == PriceStatus.STALE
    assert result.record(upcoming).status == PriceStatus.UPCOMING


def test_window_outside_keeps_live_and_audit(adb: Conn, aworld: World) -> None:
    """재리뷰 1 S2-R1-1: 창 밖 묶음마다 철회되지 않은 최근 1건 + 전체 최근 1건."""
    w = aworld
    live = price(adb, w, 1200, observed_at=N - timedelta(days=9))
    gone = price(adb, w, 600, observed_at=N - timedelta(days=8))
    revoke(adb, w, gone)
    price(adb, w, 1100, observed_at=N - timedelta(days=10))  # 더 오래된 유효 관측: 안 읽음
    data = load_comparison_input(adb, w.product, w.region, N)
    assert data is not None
    assert {r.id for r in data.records} == {live, gone}
    result = compare(data, N)
    assert result.record(live).status == PriceStatus.STALE
    assert result.record(live).excluded == Exclusion.STALE
    assert result.record(gone).excluded == Exclusion.REVOKED


def test_window_bucket_mapping_matches_engine() -> None:
    """로더 SQL의 가격 묶음 CASE가 engine.BUCKET_OF와 같다(REGULAR·PROMOTION 외 전부 조건부)."""
    for price_type, bucket in BUCKET_OF.items():
        expected = (
            price_type.value if price_type.value in ("REGULAR", "PROMOTION") else "CONDITIONAL"
        )
        assert bucket.value == expected
    assert "else 'CONDITIONAL'" in _QUERY


def test_loader_requires_aware_now(adb: Conn, aworld: World) -> None:
    with pytest.raises(ValueError):
        load_comparison_input(adb, aworld.product, aworld.region, N.replace(tzinfo=None))


# ── L04 기준량·정규화 키 ──


def test_l04_base_quantity_and_override(adb: Conn, aworld: World) -> None:
    w = aworld
    p500 = insert(
        adb, "products", product_values(w.group, quantity=Decimal(500), name="신라면 500")
    )
    p_kg = insert(
        adb,
        "products",
        product_values(
            w.group,
            quantity=Decimal(500),
            name="신라면 500 kg기준",
            base_quantity=Decimal(1000),
            base_unit="g",
        ),
    )
    sp1 = insert(adb, "store_products", {"store_id": w.store_a, "product_id": p500})
    sp2 = insert(adb, "store_products", {"store_id": w.store_b, "product_id": p_kg})
    r1 = price(adb, w, 1000, store_product_id=sp1, quantity=Decimal(500))
    r2 = price(adb, w, 1000, store="b", store_product_id=sp2, quantity=Decimal(500))
    assert s2(result_of(adb, w, p500).record(r1).value) == "200.00"
    assert s2(result_of(adb, w, p_kg).record(r2).value) == "2000.00"
    adb.execute("update app.categories set base_quantity = 200 where id = %s", (w.category,))
    assert s2(result_of(adb, w, p500).record(r1).value) == "400.00"
    assert s2(result_of(adb, w, p_kg).record(r2).value) == "2000.00"  # 상품 재정의는 그대로


def test_l04_text_key_normalization(adb: Conn, aworld: World) -> None:
    """T07 키: 공백·전각·분해형 한글 무시. 키가 같으면 UNIT, 다르면 SIMILAR."""
    w = aworld
    base = insert(
        adb, "products", product_values(w.group, brand="신라면", origin="국내", name="기준")
    )
    same = insert(
        adb,
        "products",
        product_values(
            w.group,
            brand="ᄉ ᅵᆫ라면",
            origin="국 내",
            quantity=Decimal(1),
            quantity_unit="kg",
            name="같은 키",
        ),
    )
    other = insert(
        adb,
        "products",
        product_values(w.group, brand="신라면", origin="호주", quantity=Decimal(500), name="다른"),
    )
    data = load_comparison_input(adb, base, w.region, N)
    assert data is not None
    kinds = {p.id: p for p in data.products}
    assert kinds[same].brand_key == kinds[base].brand_key
    result = compare(data, N)
    differs = {d.product_id: d.differs for d in result.similar}
    assert same not in differs and differs[other] == ("origin",)


# ── L05·L06 한 문장 스냅숏, 읽기 전용 ──


def test_l06_single_statement_read_only(
    adb: Conn, aworld: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    price(adb, aworld, 1200)
    statements: list[object] = []
    original: Callable[..., Any] = psycopg.Cursor.execute

    def counting(self: Any, query: Any, *args: Any, **kwargs: Any) -> Any:
        statements.append(query)
        return original(self, query, *args, **kwargs)

    adb.execute("set transaction read only")  # 쓰기·잠금(FOR SHARE 등)이면 실패한다
    monkeypatch.setattr(psycopg.Cursor, "execute", counting)
    data = load_comparison_input(adb, aworld.product, aworld.region, N)
    monkeypatch.undo()
    assert data is not None and len(data.records) == 1
    assert len(statements) == 1


def test_l05_one_generation_per_call(
    migration_connect: Connect, committed_admin: uuid.UUID, api_connect: Connect
) -> None:
    """R(app_api, READ COMMITTED 한 트랜잭션)의 첫 호출 뒤 W가 한 트랜잭션에서 기준량 100→200g과
    가격 정정(600→720원, 500g)을 커밋한다. 각 호출은 한 세대만 본다: 120.00(구: 600/500x100) 또는
    288.00(신: 720/500x200). 섞이면 144.00·240.00이 나온다."""
    with migration_connect() as setup:
        w = build_world(setup, committed_admin)
        p500 = insert(
            setup, "products", product_values(w.group, quantity=Decimal(500), name="스냅숏 500")
        )
        sp = insert(setup, "store_products", {"store_id": w.store_a, "product_id": p500})
        original = insert_price(
            setup,
            w,
            store_product_id=sp,
            sale_price=600,
            quantity=Decimal(500),
            quantity_unit="g",
            observed_at=OBSERVED,
        )
        setup.commit()
    try:
        with api_connect() as reader:
            first = load_comparison_input(reader, p500, w.region, N)
            with migration_connect() as writer, writer.transaction():
                writer.execute(
                    "update app.categories set base_quantity = 200 where id = %s", (w.category,)
                )
                fixed = insert_price(
                    writer,
                    w,
                    store_product_id=sp,
                    sale_price=720,
                    quantity=Decimal(500),
                    quantity_unit="g",
                    observed_at=OBSERVED,
                    supersedes_id=original,
                    idempotency_key=new_key(),
                )
            second = load_comparison_input(reader, p500, w.region, N)
            reader.rollback()
        assert first is not None and second is not None
        old = compare(first, N).group(EXACT, Bucket.REGULAR)
        new = compare(second, N).group(EXACT, Bucket.REGULAR)
        assert (old.representatives, s2(old.single)) == ((original,), "120.00")
        assert (new.representatives, s2(new.single)) == ((fixed,), "288.00")
    finally:
        with migration_connect() as conn:
            cleanup(conn, w)
