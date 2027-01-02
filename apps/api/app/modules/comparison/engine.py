"""가격 비교 계산(T09 계약 2절 + 보완 1·2·3). 순수 함수 `compare(input, now)`.

대표가(D1·보완 1-5·3-1): 비교 유형 x 가격 묶음마다
1. (마트, 상품)마다 KST 관측일 내림차순 → 정밀 비교 값 오름차순 → 기록 id 오름차순으로 1건.
   같은 날이면 시분초는 보지 않는다. published_at·created_at은 쓰지 않는다
2. 마트마다 그 상품 대표들 중 비교 값 최저, 같으면 상품 id 오름차순(EXACT는 상품이 하나)

통계 포함 조건(모두 만족): 현재 기록, 마트별 상품 실효 활성, 금액 양수, now + 5분보다 앞선 관측,
기간 ACTIVE(시작 포함·종료 제외, 없는 쪽은 통과), 행사가는 활성 행사 + 행사 기간 양끝 있음 + now가
행사 기간과 기록 기간 모두 안(관측 나이 무관, D2), 관측가는 관측 나이 7일 이하, 비교 값 계산 가능.
"""

from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from uuid import UUID

from app.modules.comparison.model import (
    Bucket,
    ComparisonInput,
    ComparisonResult,
    ComparisonType,
    Exclusion,
    Freshness,
    GroupStats,
    PriceRecord,
    PriceStatus,
    PriceType,
    ProductInfo,
    RecordResult,
    SampleStatus,
    SimilarDifference,
    ValueKind,
)
from app.modules.comparison.units import (
    CONVERTIBLE,
    dimension,
    multiplier,
    received_in,
    received_raw,
    regular_multiplier,
)

KST = timezone(timedelta(hours=9))
STALE_AFTER = timedelta(days=7)  # 관측 나이가 이 값 이하면 통계에 넣는다(경계 포함)
FRESH_WITHIN = timedelta(hours=24)
RECENT_WITHIN = timedelta(hours=72)
FUTURE_SKEW = timedelta(minutes=5)  # T08 입력 허용 미래 관측

BUCKET_OF: dict[PriceType, Bucket] = {
    PriceType.REGULAR: Bucket.REGULAR,
    PriceType.PROMOTION: Bucket.PROMOTION,
    PriceType.MEMBER: Bucket.CONDITIONAL,
    PriceType.CARD: Bucket.CONDITIONAL,
    PriceType.BULK: Bucket.CONDITIONAL,
    PriceType.MULTIBUY: Bucket.CONDITIONAL,
    PriceType.CLEARANCE: Bucket.CONDITIONAL,  # 마감 할인: 조건부(2026-12-13 사용자 결정)
}

_ATTRIBUTES = ("brand", "origin", "grade", "variety", "storage")


def _attributes(p: ProductInfo) -> tuple[str | None, ...]:
    return (p.brand_key, p.origin_key, p.grade_key, p.variety_key, p.storage)


@lru_cache(maxsize=4096)
def _spec(
    quantity: Decimal | None, unit: str | None, pack_count: int
) -> tuple[Fraction, str, int] | None:
    """환산 규격(kg→g, L→mL). 수량이 없으면 None. 단·망·팩은 그 단위 그대로."""
    if quantity is None or unit is None:
        return None
    dimension, factor = CONVERTIBLE.get(unit, (unit, 1))
    return (Fraction(quantity) * factor, dimension, pack_count)


def age(record: PriceRecord, now: datetime) -> timedelta:
    """관측 나이 = max(0, now - observed_at)."""
    return max(now - record.observed_at, timedelta(0))


def freshness(record: PriceRecord, now: datetime) -> Freshness:
    a = age(record, now)
    if a <= FRESH_WITHIN:
        return Freshness.FRESH
    if a <= RECENT_WITHIN:
        return Freshness.RECENT
    if a <= STALE_AFTER:
        return Freshness.AGING
    return Freshness.STALE


def valid_amount(value: object) -> bool:
    """판매가로 쓸 수 있는 값: 양의 정수(BR-006). None·0·음수·bool은 아니다."""
    return type(value) is int and value > 0


def _promotion_period_known(record: PriceRecord) -> bool:
    promo = record.promotion
    return promo is not None and promo.valid_from is not None and promo.valid_until is not None


def effective_period(record: PriceRecord) -> tuple[datetime | None, datetime | None]:
    """행사 기간과 기록 기간의 교집합. 없는 끝은 열려 있다."""
    start, end = record.valid_from, record.valid_until
    promo = record.promotion if record.price_type == PriceType.PROMOTION else None
    if promo is not None:
        if promo.valid_from is not None:
            start = promo.valid_from if start is None else max(start, promo.valid_from)
        if promo.valid_until is not None:
            end = promo.valid_until if end is None else min(end, promo.valid_until)
    return start, end


def period_state(record: PriceRecord, now: datetime) -> PriceStatus:
    """기간 상태 UPCOMING·EXPIRED·ACTIVE·UNCONFIRMED_PERIOD. 표시 상태와 통계 포함이 함께 쓴다
    (리뷰 1차 codex S2-2·claude S3-2).

    기간 = 기록 기간(NULL 끝은 열림). 행사가는 행사 기간과의 교집합이다. 교집합으로 시작 전이면
    UPCOMING, 끝났으면 EXPIRED. 그 밖에 행사 기간이 불명(한쪽이라도 없음)이면 UNCONFIRMED_PERIOD,
    아니면 ACTIVE. 시작 포함·종료 제외.
    """
    start, end = effective_period(record)
    if start is not None and now < start:
        return PriceStatus.UPCOMING
    if end is not None and end <= now:
        return PriceStatus.EXPIRED
    if record.price_type == PriceType.PROMOTION and not _promotion_period_known(record):
        return PriceStatus.UNCONFIRMED_PERIOD
    return PriceStatus.ACTIVE


def status(record: PriceRecord, now: datetime) -> PriceStatus:
    if record.revoked:
        return PriceStatus.REVOKED
    if record.superseded:
        return PriceStatus.SUPERSEDED
    state = period_state(record, now)
    if state != PriceStatus.ACTIVE:
        return state
    if record.price_type != PriceType.PROMOTION and age(record, now) > STALE_AFTER:
        return PriceStatus.STALE
    return PriceStatus.ACTIVE


def comparison_type(product: ProductInfo, base: ProductInfo) -> ComparisonType:
    """D4·보완 3-5. 이름·제조사는 보지 않는다."""
    if product.id == base.id:
        return ComparisonType.EXACT
    if product.product_type != base.product_type or _attributes(product) != _attributes(base):
        return ComparisonType.SIMILAR
    mine = _spec(product.quantity, product.quantity_unit, product.pack_count)
    theirs = _spec(base.quantity, base.quantity_unit, base.pack_count)
    if mine is not None and mine == theirs:
        return ComparisonType.SIMILAR  # 규격까지 같은 다른 상품(이름이 다름 등)
    return ComparisonType.UNIT


def product_dimension(product: ProductInfo) -> str | None:
    """상품의 차원: 수량 단위의 차원(단·망·팩이면 None). 수량이 없으면 실효 기준 단위."""
    if product.quantity is None:
        return product.base_unit
    return dimension(product.quantity_unit)


def comparable(product: ProductInfo, base: ProductInfo) -> bool:
    """기준 상품 P의 기준 단위와 같은 차원으로 환산할 수 있는 상품인가(리뷰 1차 S1-1).
    SIMILAR 후보 표시(`comparable`)와 UNIT·SIMILAR 기록 판정이 같이 쓴다."""
    return product_dimension(product) == base.base_unit


def unit_price(record: PriceRecord, base: ProductInfo) -> Fraction | None:
    """기준 상품 P의 실효 기준량당 금액(보완 1-3). 환산할 수 없으면 None."""
    received = received_in(record, base.base_unit)
    if received is None or received <= 0:
        return None
    return Fraction(record.sale_price) / received * Fraction(base.base_quantity)


def record_unit_price(
    record: PriceRecord, product: ProductInfo, kind: ComparisonType, base: ProductInfo
) -> Fraction | None:
    """P 기준 단위가격(표시·비교 공통). UNIT·SIMILAR는 상품 차원도 P 기준 차원이어야 한다
    (리뷰 1차 S1-1, 재리뷰 1 S2-R1-2: 비교 불가 기록은 표시 단위가격도 없음)."""
    if kind != ComparisonType.EXACT and not comparable(product, base):
        return None
    return unit_price(record, base)


def value_kind(base: ProductInfo) -> ValueKind:
    if base.quantity_unit is not None and base.quantity_unit not in CONVERTIBLE:
        return ValueKind.PER_UNIT
    return ValueKind.UNIT_PRICE


def same_spec(record: PriceRecord, product: ProductInfo) -> bool:
    """기록의 환산 규격이 상품 규격과 같은가(1kg = 1000g). 수량이 있는 상품에만 쓴다."""
    own = _spec(record.quantity, record.quantity_unit, record.pack_count)
    return own == _spec(product.quantity, product.quantity_unit, product.pack_count)


def comparison_value(
    record: PriceRecord, product: ProductInfo, kind: ComparisonType, base: ProductInfo
) -> Fraction | None:
    """순위·대표가·통계에 쓰는 값. 계산할 수 없으면 None(→ unit_incompatible). 금액은 유효해야 한다.

    - EXACT이고 P에 수량이 있으면 기록 규격이 P 규격과 같아야 한다(레거시 불일치 행 제외, 보완 3-3).
      P 단위가 단·망·팩이면 그 단위 1단위당 금액(PER_UNIT), 아니면 단위가격
    - UNIT·SIMILAR는 상품과 기록이 **모두** P의 기준 차원이어야 한다(리뷰 1차 S1-1: 500mL 상품에
      120g 기록이 붙은 직접 입력 행도 뺀다)
    - 그 밖에는 단위가격(기록 단위가 P의 기준 차원, 수량 없는 기록은 기준이 ea일 때만, 보완 2)
    """
    if kind == ComparisonType.EXACT and base.quantity is not None:
        if not same_spec(record, base):
            return None
        if value_kind(base) == ValueKind.PER_UNIT:
            return Fraction(record.sale_price) / received_raw(record)
    return record_unit_price(record, product, kind, base)


def discount_rate(record: PriceRecord) -> Fraction | None:
    """1 - (판매가 ÷ 받는 양) ÷ (정상가 ÷ 정상가 기준 양). 정상가가 없으면 None(SPEC)."""
    if not valid_amount(record.sale_price) or not valid_amount(record.regular_price):
        return None
    assert record.regular_price is not None
    paid_per_unit = Fraction(record.sale_price, multiplier(record))
    regular_per_unit = Fraction(record.regular_price, regular_multiplier(record))
    return 1 - paid_per_unit / regular_per_unit


def exclusion(
    record: PriceRecord, product: ProductInfo, value: Fraction | None, now: datetime
) -> Exclusion | None:
    """통계 제외 사유 1개(보완 1-7 우선순위). None이면 통계 후보."""
    if record.revoked:
        return Exclusion.REVOKED
    if record.superseded:
        return Exclusion.SUPERSEDED
    if not record.mapping_active or not product.active:
        return Exclusion.INACTIVE_MAPPING
    if not valid_amount(record.sale_price):  # BR-006(DB가 막지만 방어, 리뷰 1차 S2-4)
        return Exclusion.INVALID_VALUE
    if record.unreadable_time:  # 리뷰 1차 codex S2-1
        return Exclusion.UNREADABLE_TIME
    if record.observed_at > now + FUTURE_SKEW:
        return Exclusion.FUTURE_OBSERVED
    if record.price_type == PriceType.PROMOTION:
        if record.promotion is None or not record.promotion.active:
            return Exclusion.INACTIVE_PROMOTION
        if not _promotion_period_known(record):
            return Exclusion.PERIOD_UNKNOWN
    state = period_state(record, now)
    if state == PriceStatus.UPCOMING:
        return Exclusion.UPCOMING
    if state == PriceStatus.EXPIRED:
        return Exclusion.EXPIRED
    if record.price_type != PriceType.PROMOTION and age(record, now) > STALE_AFTER:
        return Exclusion.STALE
    if value is None:
        return Exclusion.UNIT_INCOMPATIBLE
    return None


def kst_day(observed_at: datetime) -> date:
    return observed_at.astimezone(KST).date()


def _value(r: RecordResult) -> Fraction:
    assert r.value is not None
    return r.value


def _representatives(rows: list[tuple[RecordResult, PriceRecord]]) -> list[RecordResult]:
    """마트마다 대표 1건. 반환은 마트 id 순."""
    by_store_product: dict[tuple[UUID, UUID], list[tuple[RecordResult, PriceRecord]]] = defaultdict(
        list
    )
    for result, record in rows:
        by_store_product[(result.store_id, result.product_id)].append((result, record))
    per_store: dict[UUID, list[RecordResult]] = defaultdict(list)
    for (store_id, _), items in by_store_product.items():
        best = min(
            items,
            key=lambda item: (
                -kst_day(item[1].observed_at).toordinal(),
                _value(item[0]),
                str(item[0].record_id),
            ),
        )
        per_store[store_id].append(best[0])
    return [
        min(per_store[s], key=lambda r: (_value(r), str(r.product_id)))
        for s in sorted(per_store, key=str)
    ]


def _sample(count: int) -> SampleStatus:
    if count == 0:
        return SampleStatus.NONE
    if count == 1:
        return SampleStatus.SINGLE
    if count == 2:
        return SampleStatus.LOW_SAMPLE
    return SampleStatus.OK


def _stats(
    kind: ComparisonType,
    bucket: Bucket,
    vkind: ValueKind,
    candidates: list[tuple[RecordResult, PriceRecord]],
) -> GroupStats:
    reps = _representatives(candidates)
    rep_ids = {r.record_id for r in reps}
    values = [_value(r) for r in reps]
    count = len(values)
    many = count >= 2
    lowest = min(values) if many else None
    highest = max(values) if many else None
    return GroupStats(
        comparison_type=kind,
        bucket=bucket,
        value_kind=ValueKind.UNIT_PRICE if kind != ComparisonType.EXACT else vkind,
        sample=_sample(count),
        store_count=count,
        representatives=tuple(sorted((r.record_id for r in reps), key=str)),
        not_representative=tuple(
            sorted(
                (res.record_id for res, _ in candidates if res.record_id not in rep_ids), key=str
            )
        ),
        single=values[0] if count == 1 else None,
        lowest=lowest,
        highest=highest,
        average=sum(values, Fraction(0)) / count if many else None,
        lowest_stores=tuple(
            sorted((r.store_id for r in reps if many and r.value == lowest), key=str)
        ),
        highest_stores=tuple(
            sorted((r.store_id for r in reps if many and r.value == highest), key=str)
        ),
    )


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        raise ValueError("관측·기록 기간·행사 기간은 시간대가 있는 시각이어야 합니다")
    return value.astimezone(UTC)


def to_utc(record: PriceRecord) -> PriceRecord:
    """기록의 모든 시각을 UTC로. 같은 ZoneInfo끼리의 뺄셈·비교는 벽시계 연산이라 일광 절약 시간에
    한 시간이 어긋난다(재리뷰 2 S1-R1-1). 계산은 UTC 시각끼리만 한다."""
    promo = record.promotion
    times = [record.observed_at, record.valid_from, record.valid_until]
    if promo is not None:
        times += [promo.valid_from, promo.valid_until]
    if all(t is None or t.tzinfo is UTC for t in times):
        return record  # 이미 바꾼 기록. 장바구니는 같은 기록을 여러 번 계산한다
    if promo is not None:
        promo = replace(
            promo, valid_from=_utc(promo.valid_from), valid_until=_utc(promo.valid_until)
        )
    observed = _utc(record.observed_at)
    assert observed is not None
    return replace(
        record,
        observed_at=observed,
        valid_from=_utc(record.valid_from),
        valid_until=_utc(record.valid_until),
        promotion=promo,
    )


def compare(data: ComparisonInput, now: datetime) -> ComparisonResult:
    """now: 현재 스냅숏의 평가 시각(보완 3-8). 시스템 시계는 읽지 않는다."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now는 시간대가 있는 시각이어야 합니다")
    now = now.astimezone(UTC)
    products = {p.id: p for p in data.products}
    base = products.get(data.base_product_id)
    if base is None:
        raise ValueError("기준 상품이 입력에 없습니다")
    vkind = value_kind(base)

    rows: list[tuple[RecordResult, PriceRecord]] = []
    for record in sorted((to_utc(r) for r in data.records), key=lambda r: str(r.id)):
        product = products.get(record.product_id)
        if product is None or product.group_id != base.group_id:
            continue  # 같은 상품군 밖의 기록은 비교 대상이 아니다
        kind = comparison_type(product, base)
        priced = valid_amount(record.sale_price)
        value = comparison_value(record, product, kind, base) if priced else None
        excluded = exclusion(record, product, value, now)
        result = RecordResult(
            record_id=record.id,
            store_id=record.store_id,
            product_id=record.product_id,
            comparison_type=kind,
            bucket=BUCKET_OF[record.price_type],
            price_type=record.price_type,
            sale_price=record.sale_price,
            regular_price=record.regular_price,
            conditions=record.conditions,
            status=status(record, now),
            freshness=freshness(record, now),
            excluded=excluded,
            value=value if excluded is None else None,
            unit_price=record_unit_price(record, product, kind, base) if priced else None,
            unit_amount=Fraction(record.sale_price, multiplier(record)) if priced else None,
            discount_rate=discount_rate(record),
        )
        rows.append((result, record))

    groups = [
        _stats(
            kind,
            bucket,
            vkind,
            [
                (res, rec)
                for res, rec in rows
                if res.excluded is None and res.comparison_type == kind and res.bucket == bucket
            ],
        )
        for kind in ComparisonType
        for bucket in Bucket
    ]

    similar = tuple(
        SimilarDifference(
            product_id=p.id,
            differs=tuple(
                name
                for name, a, b in zip(_ATTRIBUTES, _attributes(p), _attributes(base), strict=True)
                if a != b
            ),
            comparable=comparable(p, base),
        )
        for p in sorted(data.products, key=lambda x: str(x.id))
        if p.group_id == base.group_id
        and p.active
        and comparison_type(p, base) == ComparisonType.SIMILAR
    )
    return ComparisonResult(
        now=now,
        base_product_id=base.id,
        base_quantity=base.base_quantity,
        base_unit=base.base_unit,
        per_unit_label=base.quantity_unit if vkind == ValueKind.PER_UNIT else None,
        base_has_quantity=base.quantity is not None,
        records=tuple(res for res, _ in rows),
        groups=tuple(groups),
        similar=similar,
    )
