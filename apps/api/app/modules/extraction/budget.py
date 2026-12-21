"""AI 비용 계산 (T14a, docs/api/contract.md 5.8.4절).

금액은 micro-USD 정수(1 USD = 1,000,000). 단가는 USD / 1M 토큰이라
토큰 수 곱하기 단가가 곧 micro-USD다.
작은 양수를 0으로 버리지 않도록 올림한다. 한도는 내림(보수적).
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from app.modules.extraction.provider import MAX_OUTPUT_TOKENS, Usage


@dataclass(frozen=True)
class Price:
    input_usd_per_m: Decimal
    output_usd_per_m: Decimal


# OpenAI Pricing(2026-12-21 확인, TASKS T13 스모크). 단가 없는 모델은 실호출하지 않는다(503)
PRICES: Mapping[str, Price] = {
    "gpt-6-luna": Price(Decimal("0.10"), Decimal("0.50")),
    "gpt-6.1-terra": Price(Decimal("1"), Decimal("5")),
}

# 호출 전 최대 예상 토큰. 근거: T13 스모크(합성 가격표 1장) 입력 2,287 토큰. 지시문·스키마 몫과
# 이미지 몫을 넉넉히 잡았다 — T20 실측으로 조정한다. 출력은 요청 상한(max_output_tokens)
BASE_INPUT_TOKENS = 4000
PER_IMAGE_INPUT_TOKENS = 4000


@dataclass(frozen=True)
class Budget:
    limit_micro: int
    prices: Mapping[str, Price]


def cost_micro(price: Price, input_tokens: int, output_tokens: int) -> int:
    total = input_tokens * price.input_usd_per_m + output_tokens * price.output_usd_per_m
    return int(total.to_integral_value(rounding=ROUND_CEILING))


def usage_cost(price: Price, usage: Usage) -> int:
    return cost_micro(price, usage.input_tokens, usage.output_tokens)


def max_cost(price: Price, image_count: int) -> int:
    return cost_micro(
        price, BASE_INPUT_TOKENS + PER_IMAGE_INPUT_TOKENS * image_count, MAX_OUTPUT_TOKENS
    )


def budget_for(monthly_usd: Decimal | None, models: list[str]) -> Budget | None:
    """설정 → 예산. 미설정·0 이하·유한하지 않음·1 micro 미만, 또는 단가 없는 모델이면 None
    (호출하는 쪽이 503으로 막는다 — 무제한으로 처리하지 않는다)."""
    if monthly_usd is None or not monthly_usd.is_finite() or monthly_usd <= 0:
        return None
    limit = int((monthly_usd * 1_000_000).to_integral_value(rounding=ROUND_FLOOR))
    if limit <= 0 or any(model not in PRICES for model in models):
        return None
    return Budget(limit, PRICES)


def key_fingerprint(api_key: str) -> str:
    """키의 sha256 앞 12자. auth_error 재시도 때 키가 바뀌었는지만 본다(키는 저장하지 않는다)."""
    return hashlib.sha256(api_key.encode()).hexdigest()[:12]
