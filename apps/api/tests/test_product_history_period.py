"""5.20 기간 계산(순수 함수)."""

from datetime import date

import pytest

from app.modules.product.history import Period
from app.modules.product.history_service import first_day


@pytest.mark.parametrize(
    ("to", "period", "expected"),
    [
        (date(2026, 12, 25), "3m", date(2026, 9, 26)),
        (date(2026, 12, 31), "3m", date(2026, 10, 1)),  # 9월은 30일까지
        (date(2026, 5, 31), "3m", date(2026, 3, 1)),  # 2월 28일의 다음 날
        (date(2028, 5, 31), "3m", date(2028, 3, 1)),  # 윤년: 2월 29일의 다음 날
        (date(2028, 5, 29), "3m", date(2028, 3, 1)),
        (date(2028, 5, 28), "3m", date(2028, 2, 29)),
        (date(2027, 1, 31), "3m", date(2026, 11, 1)),  # 해를 넘는다
        (date(2027, 3, 31), "3m", date(2027, 1, 1)),
        (date(2026, 12, 25), "1y", date(2025, 12, 26)),
        (date(2028, 2, 29), "1y", date(2027, 3, 1)),
        (date(2029, 2, 28), "1y", date(2028, 2, 29)),
        (date(2026, 12, 31), "1y", date(2026, 1, 1)),
    ],
)
def test_first_day(to: date, period: Period, expected: date) -> None:
    assert first_day(to, period) == expected
