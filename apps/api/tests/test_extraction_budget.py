"""AI 비용 계산·호출 훅 (T14a, docs/api/contract.md 5.8.4절). DB 없이 도는 단위 테스트."""

import uuid
from decimal import Decimal

import pytest

from app.modules.collection.ai_input import AiImage
from app.modules.extraction.budget import (
    BASE_INPUT_TOKENS,
    PER_IMAGE_INPUT_TOKENS,
    PRICES,
    Price,
    budget_for,
    cost_micro,
    key_fingerprint,
    max_cost,
)
from app.modules.extraction.provider import (
    MAX_OUTPUT_TOKENS,
    MockExtractor,
    MockFailure,
    Reply,
    Usage,
    mock_response,
)
from app.modules.extraction.service import Models, run_models

VALID = mock_response(1)
BROKEN = '{"document": {}, "items": "x"}'


def images(count: int = 1) -> list[AiImage]:
    return [AiImage(uuid.uuid4(), n, b"jpeg") for n in range(1, count + 1)]


def test_prices_are_per_million_tokens_in_micro_usd() -> None:
    luna, terra = PRICES["gpt-6-luna"], PRICES["gpt-6.1-terra"]
    assert cost_micro(luna, 1_000_000, 0) == 100_000  # $0.10
    assert cost_micro(luna, 0, 1_000_000) == 500_000  # $0.50
    assert cost_micro(terra, 1_000_000, 1_000_000) == 6_000_000  # $1 + $5


def test_small_cost_is_rounded_up_not_to_zero() -> None:
    luna = PRICES["gpt-6-luna"]
    assert cost_micro(luna, 1, 0) == 1  # 0.1 micro → 1
    assert cost_micro(luna, 0, 0) == 0
    # T13 스모크 실측(입력 2,287·출력 238) = 228.7 + 119 = 347.7 → 348
    assert cost_micro(luna, 2287, 238) == 348


@pytest.mark.parametrize("count", [1, 10])
def test_max_cost_uses_image_count_and_output_cap(count: int) -> None:
    price = Price(Decimal("1"), Decimal("5"))
    tokens_in = BASE_INPUT_TOKENS + PER_IMAGE_INPUT_TOKENS * count
    assert max_cost(price, count) == tokens_in * 1 + MAX_OUTPUT_TOKENS * 5
    # 스모크 실측(1장 2,287 입력)보다 예상 입력이 크다
    assert BASE_INPUT_TOKENS + PER_IMAGE_INPUT_TOKENS > 2287


def test_budget_limit_is_floored_micro_usd() -> None:
    budget = budget_for(Decimal("5"), ["gpt-6-luna"])
    assert budget is not None and budget.limit_micro == 5_000_000
    tiny = budget_for(Decimal("0.0000019"), ["gpt-6-luna"])
    assert tiny is not None and tiny.limit_micro == 1


def test_key_fingerprint_is_short_hash_without_key() -> None:
    fp = key_fingerprint("sk-secret")
    assert len(fp) == 12 and "secret" not in fp
    assert fp != key_fingerprint("sk-secret2") and fp == key_fingerprint("sk-secret")


# ── run_models 훅: 호출마다 정산, 대체 전 확인 ──

Call = tuple[int, str, Usage | None, bool]


def recorder(seen: list[Call]):
    def settle(call_no: int, model: str, usage: Usage | None, sent: bool) -> None:
        seen.append((call_no, model, usage, sent))

    return settle


def test_settle_is_called_for_each_call_with_usage() -> None:
    seen: list[Call] = []
    mock = MockExtractor([Reply(BROKEN, Usage(7, 1)), Reply(VALID, Usage(9, 2))])
    outcome = run_models(mock, images(), Models("main", "fb"), recorder(seen), lambda: True)
    assert outcome.output is not None and outcome.calls == 2 and outcome.model == "fb"
    assert seen == [(1, "main", Usage(7, 1), True), (2, "fb", Usage(9, 2), True)]


def test_failure_settles_with_its_usage_and_sent_flag() -> None:
    seen: list[Call] = []
    mock = MockExtractor([MockFailure("network_error", None, sent=False)])
    outcome = run_models(mock, images(), Models("main", "fb"), recorder(seen))
    assert outcome.failure == "network_error" and outcome.calls == 1
    assert seen == [(1, "main", None, False)]


def test_no_fallback_call_when_attempt_is_no_longer_current() -> None:
    """대체 호출 직전에 만료·새 시도로 바뀌었으면 대체 모델을 부르지 않는다(stale)."""
    mock = MockExtractor([BROKEN, VALID])
    outcome = run_models(mock, images(), Models("main", "fb"), None, lambda: False)
    assert outcome.stale and outcome.output is None and outcome.failure is None
    assert outcome.calls == 1 and [m for m, _ in mock.calls] == ["main"]


def test_fallback_check_is_not_asked_without_structure_error() -> None:
    asked: list[bool] = []

    def may() -> bool:
        asked.append(True)
        return True

    run_models(MockExtractor([VALID]), images(), Models("main", "fb"), None, may)
    run_models(MockExtractor([MockFailure("timeout")]), images(), Models("main", "fb"), None, may)
    assert asked == []
