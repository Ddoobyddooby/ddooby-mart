"""AI 추출 provider·대체 모델 규칙 (T13·T14a, docs/api/contract.md 5.7.2·5.8.4절).

실제 네트워크는 쓰지 않는다. OpenAI 구현은 httpx2 `MockTransport`로 요청을 캡처해
실제 응답 해석기까지 통과시킨다(전송 횟수·`store=false`·이미지 바이트·키 위치·사유 구분).
"""

import base64
import json
import logging
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx2
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.collection.ai_input import AiImage
from app.modules.extraction import router as extraction_router
from app.modules.extraction.budget import key_fingerprint
from app.modules.extraction.output import parse_output
from app.modules.extraction.provider import (
    MOCK_USAGE,
    RESPONSES_URL,
    MockExtractor,
    MockFailure,
    OpenAIExtractor,
    ProviderFailure,
    Reply,
    Usage,
    mock_response,
)
from app.modules.extraction.service import Models, run_models

KEY = "sk-test-SECRET-KEY-123"


def images(count: int = 2) -> list[AiImage]:
    return [
        AiImage(uuid.uuid4(), n, f"JPEG-BYTES-{n}-".encode() + bytes([n]) * 8)
        for n in range(1, count + 1)
    ]


def completed(text: str, **extra: Any) -> dict[str, Any]:
    return {
        "status": "completed",
        "output": [
            {"type": "reasoning", "summary": []},
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text}],
            },
        ],
        "usage": {"input_tokens": 1234, "output_tokens": 56},
        **extra,
    }


VALID = mock_response(2)


class Capture:
    def __init__(self, handler: Callable[[httpx2.Request], httpx2.Response]) -> None:
        self.requests: list[httpx2.Request] = []
        self._handler = handler

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._handler(request)

    def extractor(self) -> OpenAIExtractor:
        return OpenAIExtractor(KEY, transport=httpx2.MockTransport(self))

    def body(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


def answer(status: int = 200, body: object = None, text: str | None = None) -> Capture:
    def handler(_: httpx2.Request) -> httpx2.Response:
        if text is not None:
            return httpx2.Response(status, text=text)
        return httpx2.Response(status, json=body if body is not None else completed(VALID))

    return Capture(handler)


# ═════════════════════════════ 요청 모양 ═════════════════════════════


def test_request_sends_gateway_bytes_in_position_order_with_store_false() -> None:
    capture = answer()
    sent = images(3)
    reply = capture.extractor().request(sent, "model-a")
    assert reply.text == VALID
    assert reply.usage == Usage(1234, 56)
    assert len(capture.requests) == 1
    request = capture.requests[0]
    assert str(request.url) == RESPONSES_URL and request.method == "POST"
    body = capture.body()
    assert body["store"] is False
    assert body["model"] == "model-a"
    assert body["text"]["format"]["type"] == "json_schema"
    assert body["text"]["format"]["strict"] is True
    content = body["input"][0]["content"]
    labels = [c["text"] for c in content if c["type"] == "input_text"]
    urls = [c["image_url"] for c in content if c["type"] == "input_image"]
    assert labels == ["이미지 1", "이미지 2", "이미지 3"]
    decoded = [base64.b64decode(u.removeprefix("data:image/jpeg;base64,")) for u in urls]
    assert decoded == [i.jpeg_bytes for i in sent]
    assert all(u.startswith("data:image/jpeg;base64,") for u in urls)
    # 이미지 경로·Storage 주소·사용자 지정 URL이 요청에 없다
    raw = request.content.decode()
    for banned in ("originals/", "display/", "redacted/", "storage/v1", "http://", "tools"):
        assert banned not in raw.replace(RESPONSES_URL, "")


def test_key_only_in_authorization_header() -> None:
    capture = answer()
    capture.extractor().request(images(1), "m")
    request = capture.requests[0]
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in request.content.decode()
    assert KEY not in str(request.url)
    assert KEY not in repr(capture.extractor())


def test_instructions_treat_image_text_as_data() -> None:
    capture = answer()
    capture.extractor().request(images(1), "m")
    instructions = capture.body()["instructions"]
    assert "자료" in instructions and "따르지" in instructions
    assert "null" in instructions


# ═════════════════════════════ 장애 사유 ═════════════════════════════


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (429, "rate_limit"),
        (401, "auth_error"),
        (403, "auth_error"),
        (500, "upstream_error"),
        (503, "upstream_error"),
        (400, "upstream_error"),
    ],
)
def test_http_status_maps_to_reason_with_single_attempt(status: int, reason: str) -> None:
    capture = answer(status, {"error": {"message": f"boom {KEY}"}})
    with pytest.raises(ProviderFailure) as raised:
        capture.extractor().request(images(), "m")
    assert raised.value.reason == reason
    assert len(capture.requests) == 1  # 자동 재시도 없음


def _raises(exc: Exception) -> Capture:
    def handler(_: httpx2.Request) -> httpx2.Response:
        raise exc

    return Capture(handler)


@pytest.mark.parametrize(
    ("exc", "reason", "sent"),
    [
        (httpx2.ReadTimeout("t"), "timeout", True),
        (httpx2.ConnectTimeout("t"), "timeout", False),
        (httpx2.PoolTimeout("t"), "timeout", False),
        (httpx2.ConnectError("c"), "network_error", False),
        (httpx2.RemoteProtocolError("server disconnected"), "network_error", True),
        (httpx2.ReadError("reset"), "network_error", True),
    ],
)
def test_transport_errors_map_to_reason(exc: Exception, reason: str, sent: bool) -> None:
    """연결을 맺기 전 실패만 '보내지 않음'(정산에서 예약 해제). 그 밖은 보냈을 수 있다(T14a)."""
    capture = _raises(exc)
    with pytest.raises(ProviderFailure) as raised:
        capture.extractor().request(images(), "m")
    assert raised.value.reason == reason
    assert raised.value.sent is sent and raised.value.usage is None
    assert len(capture.requests) == 1


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (
            {
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
                "output": completed(VALID)["output"],
            },
            "incomplete",
        ),
        (
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "refusal", "refusal": "no"}],
                    }
                ],
            },
            "refusal",
        ),
        (
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [
                            {"type": "output_text", "text": VALID},
                            {"type": "refusal", "refusal": "no"},
                        ],
                    }
                ],
            },
            "refusal",
        ),
        ({"status": "completed", "output": []}, "empty_response"),
        (
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "   "}],
                    }
                ],
            },
            "empty_response",
        ),
        ({"status": "failed", "output": []}, "upstream_error"),
        ({"output": completed(VALID)["output"]}, "upstream_error"),
        ([1, 2], "upstream_error"),
    ],
)
def test_terminal_status_checked_before_parsing(body: object, reason: str) -> None:
    """불완전·거부 응답 안에 유효해 보이는 JSON이 있어도 채택하지 않는다."""
    with pytest.raises(ProviderFailure) as raised:
        answer(200, body).extractor().request(images(), "m")
    assert raised.value.reason == reason


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"status": "incomplete", "output": completed(VALID)["output"]}, "incomplete"),
        (
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "refusal", "refusal": "no"}],
                    }
                ],
            },
            "refusal",
        ),
        ({"status": "completed", "output": []}, "empty_response"),
    ],
)
def test_failed_reply_keeps_usage_for_settlement(body: dict[str, Any], reason: str) -> None:
    """거부·불완전·빈 응답도 과금된다: 사용량을 실패에 담는다(T14a 정산)."""
    with pytest.raises(ProviderFailure) as raised:
        answer(
            200, {**body, "usage": {"input_tokens": 10, "output_tokens": 2}}
        ).extractor().request(images(), "m")
    assert raised.value.reason == reason
    assert raised.value.usage == Usage(10, 2) and raised.value.sent is True


MISSING = object()


def message(status: object, part: str) -> dict[str, Any]:
    content = {
        "output_text": [{"type": "output_text", "text": VALID}],
        "refusal": [{"type": "refusal", "refusal": "no"}],
        "none": [],
    }[part]
    item: dict[str, Any] = {"type": "message", "content": content}
    return item if status is MISSING else {**item, "status": status}


@pytest.mark.parametrize("part", ["output_text", "refusal", "none"])
@pytest.mark.parametrize("status", ["incomplete", "in_progress", MISSING, None, "done"])
def test_unfinished_message_in_completed_response_is_rejected(status: object, part: str) -> None:
    """최상위가 completed여도 메시지가 끝나지 않았으면 채택하지 않는다.

    끝났는지 알 수 없는 메시지(없음·null·모르는 값)의 거부는 refusal이다. upstream_error로 두면
    재시도할 수 있어 같은 거부에 과금이 되풀이된다.

    앞에 끝난 메시지가 있어도 같다. 과금된 호출이라 사용량은 실패에 남는다(정산)."""
    if status in ("incomplete", "in_progress"):
        reason = "incomplete"
    else:
        reason = "refusal" if part == "refusal" else "upstream_error"
    body = completed(VALID)
    body["output"].append(message(status, part))
    capture = answer(200, body)
    with pytest.raises(ProviderFailure) as raised:
        capture.extractor().request(images(), "m")
    assert raised.value.reason == reason
    assert raised.value.usage == Usage(1234, 56) and raised.value.sent is True
    assert len(capture.requests) == 1


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("pair", "reason"),
    [
        ((message(MISSING, "output_text"), message("incomplete", "output_text")), "incomplete"),
        ((message("done", "refusal"), message("in_progress", "none")), "incomplete"),
        ((message(MISSING, "output_text"), message("completed", "refusal")), "refusal"),
        ((message(None, "output_text"), message(MISSING, "refusal")), "refusal"),
        ((message(MISSING, "output_text"), message("completed", "output_text")), "upstream_error"),
    ],
)
def test_message_order_does_not_change_reason(
    pair: tuple[dict[str, Any], dict[str, Any]], reason: str, reverse: bool
) -> None:
    body = {"status": "completed", "output": list(reversed(pair)) if reverse else list(pair)}
    with pytest.raises(ProviderFailure) as raised:
        answer(200, body).extractor().request(images(), "m")
    assert raised.value.reason == reason


@pytest.mark.parametrize(
    ("status", "kind"), [(MISSING, "missing"), (None, "missing"), (f"odd {KEY}", "unknown")]
)
@pytest.mark.parametrize("part", ["output_text", "refusal"])
def test_log_tells_missing_message_status_apart(
    caplog: pytest.LogCaptureFixture, status: object, kind: str, part: str
) -> None:
    """다른 upstream_error와 구분할 종류만 남긴다. 받은 값과 내용은 적지 않는다."""
    body = {"status": "completed", "output": [message(status, part)]}
    with pytest.raises(ProviderFailure):
        answer(200, body).extractor().request(images(), "m")
    assert f"ai_message_status_invalid model=m kind={kind}" in caplog.text
    assert KEY not in caplog.text and "product_name" not in caplog.text


def test_other_upstream_errors_do_not_log_message_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bodies: list[dict[str, Any]] = [
        {"output": []},
        {"status": "failed", "output": [message(MISSING, "none")]},
    ]
    for body in bodies:
        with pytest.raises(ProviderFailure):
            answer(200, body).extractor().request(images(), "m")
    assert "reason=upstream_error" in caplog.text
    assert "ai_message_status_invalid" not in caplog.text


def test_finished_messages_are_joined_and_other_items_need_no_status() -> None:
    """끝난 메시지는 지금처럼 이어 붙인다. 메시지가 아닌 항목(추론 등)의 상태는 보지 않는다."""
    body = completed(VALID[:10])
    body["output"][0]["status"] = "incomplete"
    body["output"] += completed(VALID[10:])["output"]
    assert answer(200, body).extractor().request(images(), "m") == Reply(VALID, Usage(1234, 56))


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {},
        {"input_tokens": 1},
        {"input_tokens": -1, "output_tokens": 2},
        {"input_tokens": 1.5, "output_tokens": 2},
        {"input_tokens": True, "output_tokens": 2},
        {"input_tokens": "1", "output_tokens": 2},
        [1, 2],
    ],
)
def test_untrusted_usage_is_dropped(usage: object) -> None:
    """사용량이 빠지거나 이상하면 None(정산은 예약액 — 0원으로 확정하지 않는다)."""
    body = completed(VALID)
    body["usage"] = usage
    assert answer(200, body).extractor().request(images(), "m").usage is None


def test_http_error_has_no_usage_but_was_sent() -> None:
    with pytest.raises(ProviderFailure) as raised:
        answer(500, {"error": {}}).extractor().request(images(), "m")
    assert raised.value.usage is None and raised.value.sent is True


def test_non_json_body_is_upstream_error() -> None:
    with pytest.raises(ProviderFailure) as raised:
        answer(200, text="<html>gateway</html>").extractor().request(images(), "m")
    assert raised.value.reason == "upstream_error"


def test_logs_have_no_key_response_or_image(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    leaked = f"{KEY} JPEG-BYTES data:image"
    for capture in (
        answer(200, completed(leaked)),
        answer(500, {"error": leaked}),
        answer(
            200,
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "status": "completed",
                        "content": [{"type": "refusal", "refusal": leaked}],
                    }
                ],
            },
        ),
        _raises(httpx2.ConnectError(leaked)),
    ):
        try:
            capture.extractor().request(images(), "m")
        except ProviderFailure as failure:
            assert KEY not in repr(failure) and KEY not in str(failure)
    text = caplog.text
    for banned in (KEY, "JPEG-BYTES", "data:image", "base64"):
        assert banned not in text
    assert "input_tokens=1234" in text  # 사용량은 숫자만 남긴다


# ═════════════════════════════ Mock ═════════════════════════════


def test_mock_default_is_deterministic_and_offline() -> None:
    sent = images(3)
    first, second = MockExtractor(), MockExtractor()
    assert first.request(sent, "mock") == second.request(sent, "mock")
    assert first.request(sent, "mock").usage == MOCK_USAGE
    out = parse_output(first.request(sent, "mock").text, 3)
    assert [i.evidence_images for i in out.items] == [[1], [2], [3]]
    assert all(i.product_name and i.product_name.startswith("[Mock]") for i in out.items)


def test_mock_script_replays_in_order_and_counts_calls() -> None:
    mock = MockExtractor([MockFailure("rate_limit"), VALID])
    with pytest.raises(ProviderFailure):
        mock.request(images(), "a")
    assert mock.request(images(), "b") == Reply(VALID, MOCK_USAGE)
    assert [model for model, _ in mock.calls] == ["a", "b"]
    with pytest.raises(AssertionError):
        mock.request(images(), "c")


# ═════════════════════════════ 대체 모델 규칙 ═════════════════════════════

BROKEN = '{"document": {}, "items": "x"}'
EMPTY = json.dumps({"document": json.loads(VALID)["document"], "items": []})


@pytest.mark.parametrize(
    ("script", "fallback", "models_called", "failure", "model"),
    [
        ([VALID], "fb", ["main"], None, "main"),
        # 구조 오류만 대체 1회, 성공하면 두 번째 결과 채택
        ([BROKEN, VALID], "fb", ["main", "fb"], None, "fb"),
        ([BROKEN, BROKEN], "fb", ["main", "fb"], "invalid_structure", "fb"),
        # 대체 불가(미설정·같은 모델)면 첫 실패 그대로
        ([BROKEN], None, ["main"], "invalid_structure", "main"),
        ([BROKEN], "main", ["main"], "invalid_structure", "main"),
        # 구조 실패 뒤 대체 모델 장애: 총 2회, 순환 없음, 마지막 사유
        ([BROKEN, MockFailure("rate_limit")], "fb", ["main", "fb"], "rate_limit", "fb"),
        # 장애·거부·불완전·빈 응답은 대체 모델로 넘기지 않는다
        ([MockFailure("timeout")], "fb", ["main"], "timeout", "main"),
        ([MockFailure("rate_limit")], "fb", ["main"], "rate_limit", "main"),
        ([MockFailure("refusal")], "fb", ["main"], "refusal", "main"),
        ([MockFailure("incomplete")], "fb", ["main"], "incomplete", "main"),
        ([MockFailure("empty_response")], "fb", ["main"], "empty_response", "main"),
        ([MockFailure("auth_error")], "fb", ["main"], "auth_error", "main"),
        # 빈 품목은 성공이 아니다(대체 모델로도 넘기지 않음)
        ([EMPTY], "fb", ["main"], "no_items", "main"),
    ],
)
def test_run_models(
    script: list[Any],
    fallback: str | None,
    models_called: list[str],
    failure: str | None,
    model: str,
) -> None:
    mock = MockExtractor(script)
    sent = images(2)
    outcome = run_models(mock, sent, Models("main", fallback))
    assert [m for m, _ in mock.calls] == models_called
    assert all(list(imgs) == sent for _, imgs in mock.calls)  # 두 모델 모두 같은 관문 바이트
    assert outcome.failure == failure and outcome.model == model
    assert (outcome.output is None) == (failure is not None)


def test_run_models_twice_gives_same_candidates() -> None:
    sent = images(2)
    a = run_models(MockExtractor(), sent, Models("mock", None))
    b = run_models(MockExtractor(), sent, Models("mock", None))
    assert a == b and a.output is not None


def test_openai_structure_error_then_fallback_over_http() -> None:
    """HTTP 대역으로 해석기까지: 구조 오류 → 대체 모델 1회 → 채택. 전송 총 2회."""
    responses = iter([completed(BROKEN), completed(VALID)])
    capture = Capture(lambda _: httpx2.Response(200, json=next(responses)))
    outcome = run_models(capture.extractor(), images(2), Models("main", "fb"))
    assert outcome.failure is None and outcome.model == "fb"
    assert [capture.body(i)["model"] for i in range(2)] == ["main", "fb"]
    assert all(capture.body(i)["store"] is False for i in range(2))


# ═════════════════════════════ 설정 ═════════════════════════════


def _settings(**values: Any) -> Settings:
    return Settings.model_construct(**values)


def test_default_provider_is_disabled() -> None:
    """기본은 꺼짐: 설정을 빠뜨린 운영에서 [Mock] 후보가 생기지 않는다(보완 요청 1)."""
    assert Settings.model_fields["ai_provider"].default == "disabled"
    # `.env.example`의 `AI_PROVIDER=`(빈 값)도 기본값으로 읽힌다(env_ignore_empty)
    assert Settings.model_config.get("env_ignore_empty") is True
    with pytest.raises(AppError) as raised:
        extraction_router.get_setup(_settings(ai_provider="disabled"))
    assert raised.value.status_code == 503 and raised.value.code == "AI_UNAVAILABLE"


def test_empty_provider_env_means_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "")
    assert Settings(_env_file=None).ai_provider == "disabled"  # pyright: ignore[reportCallIssue]


def test_mock_provider_only_when_explicit() -> None:
    setup = extraction_router.get_setup(_settings(ai_provider="mock"))
    assert isinstance(setup.extractor, MockExtractor)
    assert setup.models == Models("mock", None)


def test_block_reasons_match_failure_reasons_and_db_check() -> None:
    """관문 차단 사유 14종이 API 실패 사유와 DB CHECK(failure_reason_known)에 모두 있다."""
    import re
    import typing
    from pathlib import Path

    from app.modules.collection.ai_input import BlockReason
    from app.modules.extraction.schemas import ExtractionFailure

    def flat(tp: Any) -> set[str]:
        args = typing.get_args(tp)
        return {a for a in args if isinstance(a, str)} | {
            x for a in args if not isinstance(a, str) for x in flat(a)
        }

    blocks = flat(BlockReason)
    assert len(blocks) == 14
    assert blocks <= flat(ExtractionFailure)
    # 마지막으로 CHECK를 다시 만든 migration(T14a가 expired를 더했다)과 시도 기록의 CHECK
    sql = next(
        Path(__file__).parents[3].glob("supabase/migrations/*_t14a_extraction_recovery.sql")
    ).read_text(encoding="utf-8")
    for name in ("collections_failure_reason_known", "extraction_attempts_failure_reason_known"):
        check = sql.split(f"constraint {name}", 1)[1].split("),", 1)[0]
        assert set(re.findall(r"'([a-z_]+)'", check)) == flat(ExtractionFailure), name


@pytest.mark.parametrize(
    "values",
    [
        {"ai_provider": "openai", "openai_api_key": None, "ai_extraction_model": "m"},
        {"ai_provider": "openai", "openai_api_key": "k", "ai_extraction_model": None},
    ],
)
def test_openai_without_key_or_model_is_unavailable(values: dict[str, Any]) -> None:
    from pydantic import SecretStr

    if values["openai_api_key"]:
        values = {**values, "openai_api_key": SecretStr(values["openai_api_key"])}
    with pytest.raises(AppError) as raised:
        extraction_router.get_setup(_settings(ai_fallback_model=None, **values))
    assert raised.value.status_code == 503 and raised.value.code == "AI_UNAVAILABLE"


def test_openai_setup_uses_models_from_settings() -> None:
    from pydantic import SecretStr

    setup = extraction_router.get_setup(
        _settings(
            ai_provider="openai",
            openai_api_key=SecretStr(KEY),
            ai_extraction_model="gpt-6-luna",
            ai_fallback_model="gpt-6.1-terra",
            ai_monthly_budget_usd=Decimal("5"),
        )
    )
    assert isinstance(setup.extractor, OpenAIExtractor)
    assert setup.models == Models("gpt-6-luna", "gpt-6.1-terra")
    assert setup.budget is not None and setup.budget.limit_micro == 5_000_000
    assert setup.key_fingerprint == key_fingerprint(KEY) and KEY not in repr(setup)


@pytest.mark.parametrize(
    ("budget", "primary", "fallback"),
    [
        (None, "gpt-6-luna", None),  # 미설정
        (Decimal("0"), "gpt-6-luna", None),
        (Decimal("-1"), "gpt-6-luna", None),
        (Decimal("NaN"), "gpt-6-luna", None),
        (Decimal("Infinity"), "gpt-6-luna", None),
        (Decimal("0.0000001"), "gpt-6-luna", None),  # 1 micro 미만
        (Decimal("5"), "unpriced-model", None),  # 단가 없는 기본 모델
        (Decimal("5"), "gpt-6-luna", "unpriced-model"),  # 단가 없는 대체 모델
    ],
)
def test_openai_without_valid_budget_or_price_is_unavailable(
    budget: Decimal | None, primary: str, fallback: str | None
) -> None:
    """예산·단가가 없으면 실호출하지 않는다(무제한으로 처리하지 않음, T14a)."""
    from pydantic import SecretStr

    with pytest.raises(AppError) as raised:
        extraction_router.get_setup(
            _settings(
                ai_provider="openai",
                openai_api_key=SecretStr(KEY),
                ai_extraction_model=primary,
                ai_fallback_model=fallback,
                ai_monthly_budget_usd=budget,
            )
        )
    assert raised.value.status_code == 503 and raised.value.code == "AI_UNAVAILABLE"


def test_invalid_budget_string_fails_settings() -> None:
    """잘못된 문자열은 설정 읽기에서 실패한다(기동 거부)."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings.model_validate({"ai_monthly_budget_usd": "five dollars"})
