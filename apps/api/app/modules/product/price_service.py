"""5.17 공개 가격 비교. 통계와 기록 판정은 5.4, 판매 조건은 5.14, 일반가 요약은 5.16을 따른다."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from uuid import UUID

from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.db.connection import Conn
from app.modules.comparison import engine, price_check
from app.modules.comparison.model import (
    ComparisonInput,
    ComparisonResult,
    ComparisonType,
    Exclusion,
    PriceRecord,
    PriceType,
    ProductInfo,
    RecordResult,
    ValueKind,
)
from app.modules.comparison.output import decimal2, percent1, price_check_output, won
from app.modules.product import repository, search
from app.modules.product.checks import PriceCheck, PriceCheckRequest
from app.modules.product.price_loader import PublicInput, load_public
from app.modules.product.prices import (
    PriceGroup,
    ProductPrices,
    RelatedProduct,
    RelatedProducts,
    StorePrice,
)
from app.modules.promotion import offers
from app.modules.region.service import not_found

EXACT = ComparisonType.EXACT


def _price(
    snapshot: PublicInput,
    record: PriceRecord,
    result: RecordResult,
    value: Fraction | None,
    representative: bool,
) -> StorePrice:
    start, end = engine.effective_period(record)
    rate = result.discount_rate
    return StorePrice.model_validate(
        dict(
            price_id=record.id,
            store_id=record.store_id,
            store_name=snapshot.stores[record.store_id],
            price_type=record.price_type,
            sale_price=Decimal(record.sale_price),
            regular_price=None if record.regular_price is None else Decimal(record.regular_price),
            discount_rate=None if rate is None else percent1(rate * 100),
            value=_decimal(value),
            quantity=record.quantity,
            quantity_unit=record.quantity_unit,
            pack_count=record.pack_count,
            buy_count=record.buy_count,
            free_count=record.free_count,
            conditions=dict(record.conditions),
            observed_at=record.observed_at,
            freshness=result.freshness,
            valid_from=start,
            valid_until=end,
            source_type=snapshot.sources[record.id],
            representative=representative,
        )
    )


def _decimal(value: Fraction | None) -> Decimal | None:
    return None if value is None else decimal2(value)


@dataclass(frozen=True)
class Exact:
    """같은 상품(EXACT)의 가격 묶음.

    `regular`는 REGULAR 묶음을 낸 계산이다. 5.18은 이것으로 판단해 목록과 같은 대표를 쓴다.
    """

    groups: list[PriceGroup]
    past: list[StorePrice]
    regular: ComparisonResult


def exact_prices(
    snapshot: PublicInput, base: ProductInfo, now: datetime, deadlines: list[datetime | None]
) -> Exact:
    groups: list[PriceGroup] = []
    regular: ComparisonResult | None = None
    past: dict[UUID, StorePrice] = {}
    by_type: dict[PriceType, dict[UUID, PriceRecord]] = defaultdict(dict)
    for r in snapshot.data.records:
        if r.product_id == base.id:
            by_type[r.price_type][r.id] = r
    # CONDITIONAL 전체가 아닌 각 판매 유형 안에서 마트 대표를 뽑는다.
    for kind in PriceType:
        if kind not in by_type:
            continue
        records = by_type[kind]
        result = engine.compare(ComparisonInput(base.id, (base,), tuple(records.values())), now)
        stats = result.group(EXACT, engine.BUCKET_OF[kind])
        if kind == PriceType.REGULAR:
            regular = result
        reps = set(stats.representatives)
        current = {records[i].store_id for i in reps}
        deals: dict[tuple[object, ...], PriceRecord] = {}
        rows = {row.record_id: row for row in result.records}
        for row in result.records:
            r = records[row.record_id]
            if (
                kind == PriceType.REGULAR
                and row.excluded == Exclusion.STALE
                and r.store_id not in current
            ):
                # stale이 unit_incompatible보다 우선한다. 환산 불가 행은 최신 선택 전에 뺀다.
                value = engine.comparison_value(r, base, EXACT, base)
                previous = past.get(r.store_id)
                if value is not None and (previous is None or r.observed_at > previous.observed_at):
                    past[r.store_id] = _price(snapshot, r, row, value, False)
            if kind == PriceType.REGULAR:
                if r.id not in reps:
                    continue
            elif not offers.displayable(row.excluded):
                continue
            elif row.value is None and None in engine.effective_period(r):
                # 새로 표시하는 환산 불가 거래는 5.14처럼 기간 양끝이 있어야 한다.
                continue
            key = offers.deal_key(r)
            if key not in deals or offers.deal_rank(r) < offers.deal_rank(deals[key]):
                deals[key] = r
        if not deals:
            continue
        prices: list[StorePrice] = []

        for r in sorted(
            deals.values(),
            key=lambda record: (
                rows[record.id].value is None,
                rows[record.id].value or Fraction(0),
                snapshot.stores[record.store_id],
                record.id,
            ),
        ):
            price = _price(snapshot, r, rows[r.id], rows[r.id].value, r.id in reps)
            prices.append(price)
            deadlines.append(offers.display_until(r, price.valid_until))
        groups.append(
            PriceGroup(
                bucket=kind,
                sample=stats.sample,
                store_count=stats.store_count,
                value=_decimal(stats.single),
                lowest=_decimal(stats.lowest),
                highest=_decimal(stats.highest),
                average=_decimal(stats.average),
                average_sale_price=(
                    won(Fraction(sum(records[i].sale_price for i in reps), len(reps)))
                    if kind == PriceType.REGULAR and base.quantity is not None and len(reps) >= 2
                    else None
                ),
                prices=prices,
            )
        )
    if regular is None:
        # 일반가 기록이 없으면 빈 입력의 계산(NONE). 통계 규칙은 그대로다.
        regular = engine.compare(ComparisonInput(base.id, (base,), ()), now)
    return Exact(groups, sorted(past.values(), key=lambda p: p.observed_at, reverse=True), regular)


def _related(
    snapshot: PublicInput, base: ProductInfo, now: datetime, deadlines: list[datetime | None]
) -> tuple[RelatedProducts, RelatedProducts]:
    regulars: dict[UUID, list[PriceRecord]] = defaultdict(list)
    deals: dict[tuple[object, ...], PriceRecord] = {}
    products = {p.id: p for p in snapshot.data.products}
    for r in snapshot.data.records:
        if r.product_id == base.id:
            continue
        if r.price_type == PriceType.REGULAR:
            regulars[r.product_id].append(r)
            continue
        product = products[r.product_id]
        start, end = engine.effective_period(r)
        if start is None or end is None:
            continue
        value = engine.comparison_value(r, product, EXACT, product)
        if offers.displayable(engine.exclusion(r, product, value, now)):
            key = offers.deal_key(r)
            if key not in deals or offers.deal_rank(r) < offers.deal_rank(deals[key]):
                deals[key] = r
    deal_ends: dict[UUID, list[datetime | None]] = defaultdict(list)
    for r in deals.values():
        deal_ends[r.product_id].append(offers.display_until(r, engine.effective_period(r)[1]))

    classification = engine.compare(ComparisonInput(base.id, snapshot.data.products, ()), now)
    differs = {d.product_id: d.differs for d in classification.similar}
    ranked: dict[ComparisonType, list[tuple[bool, Fraction, str, UUID, search.Regular]]] = (
        defaultdict(list)
    )
    for pid, records in regulars.items():
        product = products[pid]
        regular = search.regular_summary(product, records, snapshot.sources, now)
        if regular is None:
            continue
        kind = engine.comparison_type(product, base)
        converted = engine.comparison_value(regular.record, product, kind, base)
        ranked[kind].append(
            (
                converted is None,
                converted or Fraction(0),
                snapshot.catalog[pid]["name"],
                pid,
                regular,
            )
        )

    def section(kind: ComparisonType) -> RelatedProducts:
        items: list[RelatedProduct] = []
        for missing, amount, _, pid, regular in sorted(ranked[kind])[:20]:
            deadlines.append(regular.refresh_at)
            deadlines.extend(deal_ends.get(pid, []))
            items.append(
                RelatedProduct.model_validate(
                    {
                        **snapshot.catalog[pid],
                        "regular": regular.summary,
                        "on_deal": pid in deal_ends,
                        "value": None if missing else decimal2(amount),
                        "comparable": not missing,
                        "differs": differs.get(pid, ()),
                    }
                )
            )
        return RelatedProducts(total=len(ranked[kind]), items=items)

    return section(ComparisonType.UNIT), section(ComparisonType.SIMILAR)


def _load(
    conn: Conn, product_id: UUID, region: str, now: datetime
) -> tuple[PublicInput, ProductInfo]:
    region_id = repository.region_id(conn, region)
    if region_id is None:
        raise not_found()
    snapshot = load_public(conn, product_id, region_id, now)
    base = next((p for p in snapshot.data.products if p.id == product_id), None)
    if base is None:
        raise not_found()
    return snapshot, base


def _value_basis(base: ProductInfo) -> dict[str, object]:
    kind = engine.value_kind(base)
    per_unit = kind == ValueKind.PER_UNIT
    return dict(
        value_kind=kind,
        base_quantity=Decimal(1) if per_unit else base.base_quantity,
        base_unit=base.quantity_unit if per_unit else base.base_unit,
    )


def get_prices(conn: Conn, product_id: UUID, region: str, now: datetime) -> ProductPrices:
    snapshot, base = _load(conn, product_id, region, now)
    deadlines: list[datetime | None] = []
    exact = exact_prices(snapshot, base, now, deadlines)
    unit, similar = _related(snapshot, base, now, deadlines)
    return ProductPrices.model_validate(
        dict(
            as_of=now,
            refresh_at=search.earliest(deadlines),
            **_value_basis(base),
            groups=exact.groups,
            past=exact.past,
            unit=unit,
            similar=similar,
        )
    )


# check_price 오류 코드 → 요청 위치(5.18). 메시지에 입력값을 넣지 않는다
_CHECK_LOC = {
    "invalid_amount": "amount",
    "quantity_required": "quantity",
    "invalid_quantity": "quantity",
    "unit_incompatible": "quantity_unit",
}


def check(conn: Conn, body: PriceCheckRequest, now: datetime) -> PriceCheck:
    """5.18. 판단은 5.17 REGULAR 묶음을 낸 계산(같은 대표 기록)으로 한다.

    unit·similar(`_related`)는 계산하지 않는다.
    """
    snapshot, base = _load(conn, body.product_id, body.region, now)
    deadlines: list[datetime | None] = []
    exact = exact_prices(snapshot, base, now, deadlines)
    try:
        result = price_check.check_price(
            exact.regular, int(body.amount), body.quantity, body.quantity_unit
        )
    except price_check.PriceCheckError as exc:
        detail = ErrorDetail(loc=["body", _CHECK_LOC[exc.code]], message=str(exc), type=exc.code)
        raise AppError(422, "VALIDATION_ERROR", DEFAULT_MESSAGES[422], [detail]) from None
    regular = next((g for g in exact.groups if g.bucket == PriceType.REGULAR), None)
    prices = [] if regular is None else regular.prices
    # 판단과 목록이 같은 대표 기록이어야 한다(5.18 "같은 시각의 같은 자료")
    assert {p.price_id for p in prices} == set(result.representatives)
    assert len(prices) == result.store_count
    deals = [p for g in exact.groups if g.bucket != PriceType.REGULAR for p in g.prices]
    shown = price_check_output(result)
    return PriceCheck.model_validate(
        dict(
            as_of=now,
            refresh_at=search.earliest(deadlines),
            **_value_basis(base),
            **{k: shown[k] for k in _CHECK_FIELDS},
            prices=prices,
            deals=deals,
        )
    )


_CHECK_FIELDS = (
    "mode",
    "input",
    "sample",
    "store_count",
    "value",
    "lowest",
    "highest",
    "average",
    "ratio_percent",
    "judgement",
    "difference",
)
