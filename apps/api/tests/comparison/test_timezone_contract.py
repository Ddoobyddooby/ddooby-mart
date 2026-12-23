from dataclasses import replace

import pytest

from tests.comparison.factories import N, promo_record, run


@pytest.mark.parametrize(
    "field",
    ["observed_at", "valid_from", "valid_until", "promotion.valid_from", "promotion.valid_until"],
)
def test_naive_times_rejected(field: str) -> None:
    record = promo_record(1, 1, 1200)
    naive = N.replace(tzinfo=None)
    if field.startswith("promotion."):
        assert record.promotion is not None
        record = replace(
            record, promotion=replace(record.promotion, **{field.split(".")[1]: naive})
        )
    else:
        record = replace(record, **{field: naive})
    with pytest.raises(ValueError, match="시간대"):
        run([record])
