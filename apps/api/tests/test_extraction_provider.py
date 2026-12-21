"""AI 추출 provider·대체 모델 규칙 (T13, docs/api/contract.md 5.7.2절, T13 테스트 전략 3·4절).

실제 네트워크는 쓰지 않는다. OpenAI 구현은 httpx2 `MockTransport`로 요청을 캡처해
실제 응답 해석기까지 통과시킨다(전송 횟수·`store=false`·이미지 바이트·키 위치·사유 구분).
"""

import base64
import json
import logging
import uuid
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.collection.ai_input import AiImage
from app.modules.extraction import router as extraction_router
from app.modules.extraction.output import parse_output
from app.modules.extraction.provider import (
    RESPONSES_URL,
    MockExtractor,
    MockFailure,
    OpenAIExtractor,
    ProviderFailure,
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
    text = capture.extractor().request(sent, "model-a")
    assert text == VALID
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
    ("exc", "reason"),
    [
        (httpx2.ReadTimeout("t"), "timeout"),
        (httpx2.ConnectTimeout("t"), "timeout"),
        (httpx2.ConnectError("c"), "network_error"),
        (httpx2.RemoteProtocolError("server disconnected"), "network_error"),
        (httpx2.ReadError("reset"), "network_error"),
    ],
)
def test_transport_errors_map_to_reason(exc: Exception, reason: str) -> None:
    capture = _raises(exc)
    with pytest.raises(ProviderFailure) as raised:
        capture.extractor().request(images(), "m")
    assert raised.value.reason == reason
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
                "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}],
            },
            "refusal",
        ),
        (
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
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
                    {"type": "message", "content": [{"type": "output_text", "text": "   "}]}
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
                    {"type": "message", "content": [{"type": "refusal", "refusal": leaked}]}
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
    out = parse_output(first.request(sent, "mock"), 3)
    assert [i.evidence_images for i in out.items] == [[1], [2], [3]]
    assert all(i.product_name and i.product_name.startswith("[Mock]") for i in out.items)


def test_mock_script_replays_in_order_and_counts_calls() -> None:
    mock = MockExtractor([MockFailure("rate_limit"), VALID])
    with pytest.raises(ProviderFailure):
        mock.request(images(), "a")
    assert mock.request(images(), "b") == VALID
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
    sql = next(
        Path(__file__).parents[3].glob("supabase/migrations/*_t13_extraction.sql")
    ).read_text(encoding="utf-8")
    check = sql.split("collections_failure_reason_known", 1)[1].split("),", 1)[0]
    assert set(re.findall(r"'([a-z_]+)'", check)) == flat(ExtractionFailure)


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
            ai_extraction_model="cheap",
            ai_fallback_model="better",
        )
    )
    assert isinstance(setup.extractor, OpenAIExtractor)
    assert setup.models == Models("cheap", "better")
