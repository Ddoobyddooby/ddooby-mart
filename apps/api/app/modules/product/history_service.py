"""5.20 상품 가격 이력. 비교 값은 5.4 엔진의 환산을 그대로 쓴다."""

from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from uuid import UUID

from app.db.connection import Conn
from app.modules.comparison import engine
from app.modules.comparison.model import ComparisonType, PriceRecord, PriceType
from app.modules.comparison.output import decimal2
from app.modules.comparison.price_check import CheckMode
from app.modules.product import repository
from app.modules.product.history import Period, ProductHistory
from app.modules.product.history_loader import load_history
from app.modules.region.service import not_found

LIMIT = 500
_MONTHS: dict[Period, int] = {"3m": 3, "1y": 12}


def first_day(to: date, period: Period) -> date:
    """달력으로 N개월 전 같은 날의 다음 날. 같은 날이 없으면 그 달의 마지막 날을 쓴다."""
    year, month0 = divmod(to.year * 12 + to.month - 1 - _MONTHS[period], 12)
    day = min(to.day, monthrange(year, month0 + 1)[1])
    return date(year, month0 + 1, day) + timedelta(days=1)


def _kst_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), engine.KST).astimezone(UTC)


def _on_chart(records: list[PriceRecord], values: dict[UUID, Fraction]) -> set[UUID]:
    """마트·KST 날짜마다 값이 가장 낮은 1건. 같으면 5.4의 D1처럼 가격 id 순(관측 시각은 안 본다).

    기간이 끝난 일반가도 후보라서 오늘 점은 5.17의 현재 대표가와 다를 수 있다.
    """
    best: dict[tuple[UUID, date], tuple[Fraction, str, UUID]] = {}
    for r in records:
        if r.id not in values:
            continue
        key = (r.store_id, engine.kst_day(r.observed_at))
        rank = (values[r.id], str(r.id), r.id)
        if key not in best or rank < best[key]:
            best[key] = rank
    return {price_id for _, _, price_id in best.values()}


def get_history(
    conn: Conn, product_id: UUID, region: str, period: Period, now: datetime
) -> ProductHistory:
    if now.utcoffset() is None:
        raise ValueError("now는 시간대가 있는 시각이어야 합니다")
    now = now.astimezone(UTC)
    to = engine.kst_day(now)
    start = first_day(to, period)
    region_id = repository.region_id(conn, region)
    if region_id is None:
        raise not_found()
    data = load_history(
        conn,
        product_id,
        region_id,
        now=now,
        observed_max=now + engine.FUTURE_SKEW,
        since=_kst_midnight(start),
        until=_kst_midnight(to + timedelta(days=1)),
        limit=LIMIT,
    )
    if data is None:
        raise not_found()
    base = data.product
    by_amount = base.quantity is not None
    # id 오름차순으로 놓고 관측 내림차순으로 안정 정렬한다
    ordered = sorted(data.records, key=lambda r: str(r.id))
    ordered.sort(key=lambda r: r.observed_at, reverse=True)
    values: dict[UUID, Fraction] = {}
    for r in ordered:
        if r.price_type == PriceType.REGULAR:
            value = engine.comparison_value(r, base, ComparisonType.EXACT, base)
            if value is not None:
                values[r.id] = value
    chart = _on_chart(ordered, values)

    def shown_value(r: PriceRecord) -> Decimal | None:
        if r.id not in values:
            return None
        return Decimal(r.sale_price) if by_amount else decimal2(values[r.id])

    records: list[dict[str, object]] = []
    for r in ordered[:LIMIT]:
        valid_from, valid_until = engine.effective_period(r)
        records.append(
            dict(
                price_id=r.id,
                store_id=r.store_id,
                store_name=data.stores[r.store_id],
                price_type=r.price_type,
                sale_price=Decimal(r.sale_price),
                value=shown_value(r),
                on_chart=r.id in chart,
                observed_at=r.observed_at,
                observed_on=engine.kst_day(r.observed_at),
                source_type=data.sources[r.id],
                quantity=r.quantity,
                quantity_unit=r.quantity_unit,
                pack_count=r.pack_count,
                buy_count=r.buy_count,
                free_count=r.free_count,
                conditions=dict(r.conditions),
                valid_from=valid_from,
                valid_until=valid_until,
            )
        )
    before = data.latest_before
    return ProductHistory.model_validate(
        {
            "as_of": now,
            "period": period,
            "from": start,
            "to": to,
            "mode": CheckMode.AMOUNT if by_amount else CheckMode.UNIT_PRICE,
            "base_quantity": None if by_amount else base.base_quantity,
            "base_unit": None if by_amount else base.base_unit,
            "records": records,
            "truncated": data.total > LIMIT,
            "latest_before": None if before is None else engine.kst_day(before),
        }
    )
