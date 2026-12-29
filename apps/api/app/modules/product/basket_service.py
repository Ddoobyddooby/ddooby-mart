"""5.22 장바구니 마트별 총액. 가격을 새로 판정하지 않고 상품마다 5.17과 같은 계산을 쓴다.

- 합계에 쓰는 가격: 누구나 담은 수량만큼 살 수 있는 일반가·행사가(`_usable`)만 5.4 엔진에 넣어
  마트별 대표를 고른다. 쓸 수 없는 기록이 대표 자리에서 쓸 수 있는 기록을 밀어내면 안 된다
- 지난 가격·합계에 넣지 않은 가격: 5.17의 가격 묶음(`exact_prices`)을 마트별로 나눈다
- 기록 규격이 상품과 다른 가격은 어디에도 싣지 않는다. 응답에 가격마다의 규격이 없어 다른 양임을
  알릴 수 없다(5.17은 규격을 함께 보여 주므로 싣는다)
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.db.connection import Conn
from app.modules.comparison import engine
from app.modules.comparison.model import (
    Bucket,
    ComparisonInput,
    ComparisonType,
    PriceRecord,
    PriceStatus,
    PriceType,
)
from app.modules.product import repository, search
from app.modules.product.basket import (
    BasketComparison,
    BasketItem,
    BasketLine,
    BasketOffer,
    BasketPast,
    BasketPrice,
    BasketProduct,
    BasketRequest,
    BasketRequestItem,
    BasketStore,
    ItemStatus,
)
from app.modules.product.price_loader import PublicInput, load_basket
from app.modules.product.price_service import exact_prices
from app.modules.promotion import offers
from app.modules.region.service import not_found


def _usable(kind: PriceType, description: object, purchase_limit: object, quantity: int) -> bool:
    """누구나 이 수량을 살 수 있는 가격인가. 조건 설명이 붙은 행사가는 조건을 확인해야 한다."""
    return (
        kind in (PriceType.REGULAR, PriceType.PROMOTION)
        and description is None
        and (not isinstance(purchase_limit, int) or quantity <= purchase_limit)
    )


@dataclass
class _Cell:
    """한 마트의 한 상품."""

    price: BasketPrice | None = None
    past: BasketPast | None = None
    offers: list[BasketOffer] = field(default_factory=list[BasketOffer])
    deadlines: list[datetime | None] = field(default_factory=list[datetime | None])


def _price(snapshot: PublicInput, r: PriceRecord, quantity: int, now: datetime) -> BasketPrice:
    return BasketPrice.model_validate(
        dict(
            price_id=r.id,
            price_type=r.price_type,
            sale_price=Decimal(r.sale_price),
            subtotal=Decimal(r.sale_price * quantity),
            observed_at=r.observed_at,
            freshness=engine.freshness(r, now),
            valid_until=engine.effective_period(r)[1],
            source_type=snapshot.sources[r.id],
        )
    )


def _cells(snapshot: PublicInput, quantity: int, now: datetime) -> dict[UUID, _Cell]:
    """상품 1개를 마트별로. 규격이 있는 활성 상품만 넣는다."""
    (base,) = snapshot.data.products
    records = {r.id: engine.to_utc(r) for r in snapshot.data.records if engine.same_spec(r, base)}
    same = replace(snapshot, data=replace(snapshot.data, records=tuple(records.values())))
    exact = exact_prices(same, base, now, [])
    usable: list[PriceRecord] = []
    for r in records.values():
        terms = dict(r.conditions)
        if _usable(r.price_type, terms.get("description"), terms.get("purchase_limit"), quantity):
            usable.append(r)
    result = engine.compare(ComparisonInput(base.id, (base,), tuple(usable)), now)
    chosen: dict[UUID, PriceRecord] = {}
    # 행사가를 나중에 넣어 일반가를 덮는다(일반가가 더 싸도 진행 중인 행사가를 쓴다)
    for bucket in (Bucket.REGULAR, Bucket.PROMOTION):
        ids = result.group(ComparisonType.EXACT, bucket).representatives
        chosen.update({records[i].store_id: records[i] for i in ids})

    cells: dict[UUID, _Cell] = defaultdict(_Cell)
    for store_id, r in chosen.items():
        cell = cells[store_id]
        cell.price = _price(snapshot, r, quantity, now)
        cell.deadlines.append(offers.display_until(r, cell.price.valid_until))
    for p in exact.past:
        if p.store_id not in chosen:
            cells[p.store_id].past = BasketPast(
                price_id=p.price_id, sale_price=p.sale_price, observed_at=p.observed_at
            )
    for group in exact.groups:  # 5.17 묶음 순서
        for p in sorted(group.prices, key=lambda p: (p.sale_price, p.price_id)):
            terms = p.conditions
            if _usable(p.price_type, terms.description, terms.purchase_limit, quantity):
                continue
            cell = cells[p.store_id]
            cell.offers.append(BasketOffer.model_validate(p, from_attributes=True))
            cell.deadlines.append(offers.display_until(records[p.price_id], p.valid_until))
    return cells


def _with(snapshot: PublicInput, records: Sequence[PriceRecord]) -> PublicInput:
    return replace(snapshot, data=replace(snapshot.data, records=tuple(records)))


def _split_upcoming(
    snapshot: PublicInput, now: datetime
) -> tuple[PublicInput, list[tuple[datetime, PriceRecord]]]:
    """시작 전 기록을 떼어 시작이 이른 순으로 준다. 엔진이 어차피 빼는 기록이라 결과는 같다."""
    rest: list[PriceRecord] = []
    upcoming: list[tuple[datetime, PriceRecord]] = []
    for r in snapshot.data.records:
        start = engine.effective_period(r)[0]
        if start is not None and engine.period_state(r, now) == PriceStatus.UPCOMING:
            upcoming.append((start, r))
        else:
            rest.append(r)
    return _with(snapshot, rest), sorted(upcoming, key=lambda item: item[0])


def _next_start(
    snapshot: PublicInput, upcoming: list[tuple[datetime, PriceRecord]], quantity: int
) -> datetime | None:
    """시작하면 price나 offers에 실릴 수 있는 가격 중 가장 이른 시작(5.22 refresh_at).

    기록 1건만 넣고 시작 시각에 같은 계산을 해 본다. 철회·비활성·규격 같은 조건을 여기에 다시
    적지 않는다.
    """
    for start, r in upcoming:
        if any(c.price or c.offers for c in _cells(_with(snapshot, [r]), quantity, start).values()):
            return start
    return None


def _status(snapshot: PublicInput | None) -> ItemStatus:
    if snapshot is None:
        return "UNAVAILABLE"
    return "NO_QUANTITY" if snapshot.data.products[0].quantity is None else "OK"


def _store(
    store_id: UUID, name: str, items: Sequence[BasketRequestItem], cells: dict[UUID, _Cell]
) -> BasketStore:
    lines: list[BasketLine] = []
    for item in items:
        cell = cells.get(item.product_id) or _Cell()
        lines.append(
            BasketLine(
                product_id=item.product_id,
                quantity=item.quantity,
                price=cell.price,
                past=cell.past,
                offers=cell.offers,
            )
        )
    priced = [line.price for line in lines if line.price is not None]
    return BasketStore(
        store_id=store_id,
        store_name=name,
        complete=len(priced) == len(items),
        priced_count=len(priced),
        # 정수 합. Decimal 덧셈은 문맥 정밀도의 영향을 받는다. 가격이 없으면 0원이 아니다(BR-006)
        total=Decimal(sum(int(p.subtotal) for p in priced)) if priced else None,
        lowest=False,
        difference=None,
        oldest_observed_at=min((p.observed_at for p in priced), default=None),
        lines=lines,
    )


def _rank(stores: list[BasketStore]) -> list[BasketStore]:
    """모두 살 수 있는 마트만 총액으로 견준다. 나머지는 부분 합계로 순위를 매기지 않는다."""
    totals = [s.total for s in stores if s.complete and s.total is not None]
    if len(totals) >= 2:
        best = min(totals)
        for s in stores:
            if s.complete and s.total is not None:
                s.lowest = s.total == best
                s.difference = s.total - best
    return sorted(
        stores,
        key=lambda s: (
            not s.complete,
            s.total if s.complete and s.total is not None else Decimal(0),
            -s.priced_count,
            s.store_name,
            s.store_id,
        ),
    )


def compare_basket(conn: Conn, body: BasketRequest, now: datetime) -> BasketComparison:
    region_id = repository.region_id(conn, body.region)
    if region_id is None:
        raise not_found()
    data = load_basket(conn, [item.product_id for item in body.items], region_id, now)
    items: list[BasketItem] = []
    by_store: dict[UUID, dict[UUID, _Cell]] = defaultdict(dict)
    deadlines: list[datetime | None] = []
    for item in body.items:
        snapshot = data.products.get(item.product_id)
        status = _status(snapshot)
        items.append(
            BasketItem(
                product_id=item.product_id,
                status=status,
                product=None
                if snapshot is None
                else BasketProduct.model_validate(snapshot.catalog[item.product_id]),
            )
        )
        if snapshot is None or status != "OK":
            continue
        current, upcoming = _split_upcoming(snapshot, now)
        for store_id, cell in _cells(current, item.quantity, now).items():
            by_store[store_id][item.product_id] = cell
            deadlines.extend(cell.deadlines)
        deadlines.append(_next_start(snapshot, upcoming, item.quantity))
    return BasketComparison(
        as_of=now,
        refresh_at=search.earliest(deadlines),
        item_count=len(items),
        items=items,
        stores=_rank(
            [_store(sid, data.stores[sid], body.items, cells) for sid, cells in by_store.items()]
        ),
        stores_without_prices=len(data.stores) - len(by_store),
    )
