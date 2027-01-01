"""기록 시각의 UTC 변환(재리뷰 2 S1-R1-1). 이미 UTC인 기록은 그대로 쓴다."""

from dataclasses import replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.comparison.engine import to_utc
from app.modules.comparison.model import PriceType
from tests.comparison.factories import promotion, record

NEW_YORK = ZoneInfo("America/New_York")
UTC_TIME = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
LOCAL = UTC_TIME.astimezone(NEW_YORK)  # 일광 절약 시간이 끝나 되풀이되는 시각


@pytest.mark.parametrize("field", ["observed_at", "valid_from", "valid_until"])
def test_one_local_time_in_the_record_is_converted(field: str) -> None:
    base = replace(
        record(1, 1, 1000), observed_at=UTC_TIME, valid_from=UTC_TIME, valid_until=UTC_TIME
    )
    changed = to_utc(replace(base, **{field: LOCAL}))
    assert getattr(changed, field).tzinfo is UTC
    assert changed == base


@pytest.mark.parametrize("field", ["valid_from", "valid_until"])
def test_one_local_time_in_the_promotion_is_converted(field: str) -> None:
    promo = promotion(UTC_TIME, UTC_TIME)
    base = replace(
        record(1, 1, 1000, price_type=PriceType.PROMOTION), observed_at=UTC_TIME, promotion=promo
    )
    changed = to_utc(replace(base, promotion=replace(promo, **{field: LOCAL})))
    assert changed.promotion is not None
    assert getattr(changed.promotion, field).tzinfo is UTC


def test_utc_record_is_kept() -> None:
    base = replace(record(1, 1, 1000), observed_at=UTC_TIME)
    assert to_utc(base) is base
