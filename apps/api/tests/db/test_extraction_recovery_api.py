# ruff: noqa: F811 — pytest 픽스처(env)를 가져와 같은 이름 인자로 받는다
"""T14a 추출 처리 안정화: 재시도·되돌리기·만료·늦은 응답·비용 원장·연결 반납.

docs/api/contract.md 5.8절, T14 테스트 전략(.codex-out/T14-test-plan.md) T14a P0.
외부 AI는 부르지 않는다(Mock provider). 만료 시각은 `service.clock`으로 고정한다.
"""

import threading
import time
import typing
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast
from zoneinfo import ZoneInfo

import psycopg
import pytest

from app.db.connection import Connector
from app.modules.collection.ai_input import AiImage, AiInputBlocked, BlockReason
from app.modules.extraction import repository as extraction_repository
from app.modules.extraction import service
from app.modules.extraction.budget import Budget, Price
from app.modules.extraction.provider import (
    MOCK_USAGE,
    FailureReason,
    MockExtractor,
    MockFailure,
    Reply,
    Usage,
)
from app.modules.extraction.service import Models, Setup
from tests.db.helpers import INTEGRITY, violates
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    C,
    Env,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    err,
    real_storage,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_extraction_api import (
    extractor,
    item,
    ready_flyer,
    response,
    start,
    status_of,
    to_processing,
)
from tests.db.test_redaction_api import api_conn, put, ready, redacted

pytestmark = collection_pytestmark

ALL_REASONS = [
    *typing.get_args(FailureReason),
    "invalid_structure",
    "no_items",
    "save_failed",
    "expired",
    *typing.get_args(BlockReason),
]
BROKEN = '{"document": {}, "items": "x"}'
# 입력 토큰당 1 micro, 출력 0: 이미지 1장 호출 1회의 최대 예상액 = (4000 + 4000) * 1 = 8000
PRICE = Price(Decimal("1"), Decimal("0"))
ONE_CALL = 8000


def budget(limit: int) -> Budget:
    return Budget(limit, {"main": PRICE, "fb": PRICE})


def current_attempt(env: Env, cid: str) -> uuid.UUID | None:
    """수집의 현재 시도(관리자 화면이 응답에서 읽는 값). 부작용 없이 DB에서 직접 읽는다."""
    with env.migration_connect() as conn:
        row = conn.execute(
            "select current_attempt_id from app.collections where id = %s", (cid,)
        ).fetchone()
    return None if row is None else cast(uuid.UUID | None, row[0])


LATEST = object()  # 요청 직전의 현재 시도를 보낸다


def _ref(env: Env, cid: str, attempt: object) -> dict[str, str | None]:
    if attempt is LATEST:
        attempt = current_attempt(env, cid)
    return {"attempt_id": None if attempt is None else str(attempt)}


def retry(env: Env, cid: str, attempt: object = LATEST):
    return env.client.post(f"{C}/{cid}/extraction/retry", json=_ref(env, cid, attempt))


def revert(env: Env, cid: str, attempt: object = LATEST):
    return env.client.post(f"{C}/{cid}/extraction/revert", json=_ref(env, cid, attempt))


def failed_with(env: Env, reason: str) -> str:
    """FAILED(reason) 수집. 시도 기록 없이 DB에 직접 만든다(재시도 판정만 볼 때)."""
    cid, _ = ready_flyer(env)
    to_processing(env, cid)
    with env.migration_connect() as conn:
        conn.execute(
            "update app.collections set status = 'FAILED', processed_at = now(),"
            " failure_reason = %s where id = %s",
            (reason, cid),
        )
    return cid


def attempt_rows(env: Env, cid: str) -> list[tuple[Any, ...]]:
    with env.migration_connect() as conn:
        return conn.execute(
            "select id, called, key_fingerprint, outcome, failure_reason"
            " from app.extraction_attempts where collection_id = %s order by started_at, id",
            (cid,),
        ).fetchall()


def usage_rows(env: Env, cid: str) -> list[tuple[Any, ...]]:
    """(attempt_id, call_no, status, reserved, cost) — 시도 순·호출 순."""
    with env.migration_connect() as conn:
        return conn.execute(
            "select u.attempt_id, u.call_no, u.status, u.reserved_micro, u.cost_micro"
            " from app.ai_usage_logs u join app.extraction_attempts a on a.id = u.attempt_id"
            " where a.collection_id = %s order by a.started_at, u.call_no",
            (cid,),
        ).fetchall()


def ledger(env: Env) -> tuple[int, int]:
    """이번 KST 달의 (예약, 사용) micro-USD. 다른 테스트의 기록도 있으므로 차이로 비교한다."""
    with env.migration_connect() as conn:
        row = conn.execute(
            "select coalesce(sum(reserved_micro), 0), coalesce(sum(used_micro), 0)"
            " from app.ai_budget_months"
            " where month = date_trunc('month', now() at time zone 'Asia/Seoul')::date"
        ).fetchone()
    assert row is not None
    return int(cast(int, row[0])), int(cast(int, row[1]))


def started_at(env: Env, cid: str) -> datetime:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select processing_started_at from app.collections where id = %s", (cid,)
        ).fetchone()
    assert row is not None
    return cast(datetime, row[0])


def at(monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    monkeypatch.setattr(service, "clock", lambda: moment)


# ═════════════════════════════ 재시도 판정 ═════════════════════════════


@pytest.mark.parametrize("reason", ALL_REASONS)
def test_retry_decision_for_every_failure_reason(env: Env, reason: str) -> None:
    """재시도 가능 사유만 FAILED → PROCESSING. 거부는 시도·예약·전송 0."""
    cid = failed_with(env, reason)
    before = ledger(env)
    with extractor(env, response(item()), budget=budget(10**12)) as mock:
        r = retry(env, cid)
    if reason in service.RETRYABLE:
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "PENDING_REVIEW" and body["failure_reason"] is None
        assert body["attempts_used"] == 1 and len(mock.calls) == 1
        return
    if reason in service.GATE_REASONS:
        expected = "revert_required"
    elif reason == "auth_error":
        expected = "key_unchanged"  # 키 지문 없음(Mock) = 바뀌지 않음
    else:
        expected = "not_retryable"  # refusal·incomplete·empty_response
    assert err(r) == (409, "CONFLICT", expected)
    assert mock.calls == [] and status_of(env, cid) == ("FAILED", reason)
    assert attempt_rows(env, cid) == [] and ledger(env) == before


def test_retry_refused_unless_failed(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env) as mock:
        assert err(retry(env, cid)) == (409, "CONFLICT", "not_retryable")  # UPLOADED
        assert start(env, cid).json()["status"] == "PENDING_REVIEW"
        assert err(retry(env, cid)) == (409, "CONFLICT", "not_retryable")  # PENDING_REVIEW
        # 설정(get_setup) 확인이 존재 확인보다 앞선다(시작과 같다, 5.7.1): AI가 켜진 상태에서 404
        assert retry(env, str(uuid.uuid4())).status_code == 404
    assert len(mock.calls) == 1


def test_auth_error_retry_only_after_key_change(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env, MockFailure("auth_error"), fingerprint="a" * 12):
        assert start(env, cid).json()["failure_reason"] == "auth_error"
    with extractor(env, response(item()), fingerprint="a" * 12) as same:
        assert err(retry(env, cid)) == (409, "CONFLICT", "key_unchanged")
    assert same.calls == []
    with extractor(env, response(item()), fingerprint="b" * 12) as changed:
        r = retry(env, cid)
    assert r.json()["status"] == "PENDING_REVIEW" and len(changed.calls) == 1
    assert [a["failure_reason"] for a in r.json()["attempts"]] == ["auth_error", None]
    assert [row[2] for row in attempt_rows(env, cid)] == ["a" * 12, "b" * 12]


# ═════════════════════════════ 시도 한도·이력 ═════════════════════════════


def test_three_called_attempts_then_exhausted_with_history(env: Env) -> None:
    cid, _ = ready_flyer(env)
    script = ["{", "{", MockFailure("timeout"), MockFailure("rate_limit"), response(item())]
    with extractor(env, *script) as mock:
        first = start(env, cid).json()  # 구조 오류 → 대체 → invalid_structure: 호출 2회, 시도 1회
        assert first["failure_reason"] == "invalid_structure" and first["attempts_used"] == 1
        second = retry(env, cid).json()
        assert second["failure_reason"] == "timeout" and second["attempts_used"] == 2
        third = retry(env, cid).json()
        assert third["failure_reason"] == "rate_limit" and third["attempts_used"] == 3
        r = retry(env, cid)
    assert err(r) == (409, "CONFLICT", "attempts_exhausted")
    assert len(mock.calls) == 4 and status_of(env, cid) == ("FAILED", "rate_limit")
    assert third["attempts_limit"] == 3
    assert [
        (a["called"], a["outcome"], a["failure_reason"], a["extraction_model"])
        for a in third["attempts"]
    ] == [
        (True, "FAILED", "invalid_structure", "fb"),
        (True, "FAILED", "timeout", "main"),
        (True, "FAILED", "rate_limit", "main"),
    ]
    # DB도 막는다: 외부 호출까지 간 시도 3회면 PROCESSING으로 못 간다
    with (
        api_conn(env) as conn,
        violates(cast(Any, conn), INTEGRITY, "collections_status_transition"),
    ):
        conn.execute(
            "update app.collections set status = 'PROCESSING', processing_started_at = now(),"
            " processed_at = null, failure_reason = null, extraction_model = null where id = %s",
            (cid,),
        )


def test_new_processing_does_not_carry_previous_result(env: Env) -> None:
    """재시도로 PROCESSING이 되면 이전 사유·모델·완료 시각을 비운다(처리 중 조회)."""
    cid = failed_with(env, "timeout")
    seen: dict[str, Any] = {}

    @dataclass
    class Peek:
        calls: list[str] = field(default_factory=list[str])

        def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
            self.calls.append(model)
            with api_conn(env) as conn:  # 처리 중 상태를 다른 연결로 본다
                seen.update(service.get(cast(Any, conn), uuid.UUID(cid)))
            return Reply(response(item()), MOCK_USAGE)

    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    app.dependency_overrides[get_setup] = lambda: Setup(Peek(), Models("main", None))
    try:
        assert retry(env, cid).json()["status"] == "PENDING_REVIEW"
    finally:
        del app.dependency_overrides[get_setup]
    assert seen["status"] == "PROCESSING" and seen["failure_reason"] is None
    assert seen["processed_at"] is None and seen["extraction_model"] is None
    assert seen["items"] == [] and seen["document"] is None


def test_concurrent_retry_has_one_winner(env: Env) -> None:
    cid = failed_with(env, "timeout")
    mock = MockExtractor([response(item())])
    errors: list[Exception] = []

    def loser() -> None:
        try:
            service.retry(
                Connector(env.api_login.url),
                real_storage(),
                Setup(mock, Models("main", None)),
                uuid.UUID(cid),
                None,
            )
        except Exception as exc:
            errors.append(exc)

    with api_conn(env) as mover:
        mover.execute("begin")
        mover.execute("select 1 from app.collections where id = %s for update", (cid,))
        thread = threading.Thread(target=loser)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive()  # 승자의 행 잠금을 기다린다
        assert extraction_repository.begin_processing(
            cast(Any, mover), uuid.UUID(cid), None, "FAILED"
        )
        mover.execute("commit")
        thread.join(10)
    assert len(errors) == 1 and getattr(errors[0], "status_code", None) == 409
    assert mock.calls == [] and status_of(env, cid) == ("PROCESSING", None)


# ═════════════════════════════ 관문 차단 → 되돌리기 ═════════════════════════════


def test_gate_block_reverts_without_counting_then_restarts(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = service.load_ai_inputs
    gate_calls: list[str] = []

    def block_once(conn: Any, storage: Any, collection_id: uuid.UUID, **kw: Any) -> Any:
        gate_calls.append(str(collection_id))
        if len(gate_calls) == 1:
            raise AiInputBlocked("redaction_required", collection_id)
        return real(conn, storage, collection_id, **kw)

    monkeypatch.setattr(service, "load_ai_inputs", block_once)
    cid, _ = ready_flyer(env)
    before = ledger(env)
    with extractor(env, response(item()), budget=budget(10**12)) as mock:
        failed = start(env, cid).json()
        assert failed["failure_reason"] == "redaction_required" and failed["attempts_used"] == 0
        assert ledger(env) == before  # 보내지 않았으니 예약 전부 해제
        assert [row[2] for row in usage_rows(env, cid)] == ["RELEASED", "RELEASED"]
        assert err(retry(env, cid)) == (409, "CONFLICT", "revert_required")
        reverted = revert(env, cid)
        assert reverted.status_code == 200, reverted.text
        body = reverted.json()
        assert body["status"] == "UPLOADED" and body["failure_reason"] is None
        assert body["processing_started_at"] is None and body["processed_at"] is None
        assert [(a["called"], a["failure_reason"]) for a in body["attempts"]] == [
            (False, "redaction_required")
        ]
        assert err(revert(env, cid)) == (409, "CONFLICT", "not_revertible")
        done = start(env, cid).json()
    assert done["status"] == "PENDING_REVIEW" and done["attempts_used"] == 1
    assert len(mock.calls) == 1


def test_revert_allows_fixing_redaction(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """가림 복구 경로가 실제로 열린다: 되돌린 뒤 가림을 바꿀 수 있고 다시 시작할 수 있다."""
    cid, ids = ready(env, "RECEIPT", 1)
    first = redacted(env, cid, ids[0])["redaction"]["id"]

    def blocked(conn: Any, storage: Any, collection_id: uuid.UUID, **_: Any) -> Any:
        raise AiInputBlocked("redaction_required", collection_id)

    monkeypatch.setattr(service, "load_ai_inputs", blocked)
    with extractor(env):
        assert start(env, cid).json()["failure_reason"] == "redaction_required"
    assert put(env, cid, ids[0], base=first).status_code == 409  # FAILED에서는 못 바꾼다
    assert revert(env, cid).json()["status"] == "UPLOADED"
    assert put(env, cid, ids[0], base=first).status_code == 200


def test_revert_refused_for_non_gate_reason(env: Env) -> None:
    cid = failed_with(env, "timeout")
    assert err(revert(env, cid)) == (409, "CONFLICT", "not_revertible")
    assert status_of(env, cid) == ("FAILED", "timeout")
    assert revert(env, str(uuid.uuid4())).status_code == 404


# ═════════════════════════════ 만료 ═════════════════════════════


@pytest.mark.parametrize(
    ("offset", "expired"),
    [
        (timedelta(minutes=9, seconds=59), False),
        (timedelta(minutes=10), False),  # 정확히 10분은 유지
        (timedelta(minutes=10, microseconds=1), True),
        (timedelta(minutes=10, seconds=1), True),
    ],
)
def test_processing_expires_only_after_ten_minutes(
    env: Env, monkeypatch: pytest.MonkeyPatch, offset: timedelta, expired: bool
) -> None:
    cid, _ = ready_flyer(env)
    to_processing(env, cid)
    begun = started_at(env, cid)
    at(monkeypatch, begun + offset)
    body = env.client.get(f"{C}/{cid}/extraction").json()
    if not expired:
        assert body["status"] == "PROCESSING"
        return
    assert body["status"] == "FAILED" and body["failure_reason"] == "expired"
    first = body["processed_at"]
    at(monkeypatch, begun + offset + timedelta(minutes=5))
    again = env.client.get(f"{C}/{cid}/extraction").json()
    assert again["processed_at"] == first  # 한 번만 반영


@pytest.mark.parametrize("entry", ["detail", "extraction", "start", "retry", "revert"])
def test_every_entry_point_applies_expiry(
    env: Env, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    """워커 없이 그 수집의 조회·시작·재시도·되돌리기 요청이 만료를 반영한다."""
    cid, _ = ready_flyer(env)
    to_processing(env, cid)
    at(monkeypatch, started_at(env, cid) + timedelta(minutes=11))
    with extractor(env, response(item())) as mock:
        if entry == "detail":
            assert env.client.get(f"{C}/{cid}").json()["status"] == "FAILED"
        elif entry == "extraction":
            assert env.client.get(f"{C}/{cid}/extraction").json()["status"] == "FAILED"
        elif entry == "start":
            assert err(start(env, cid)) == (409, "CONFLICT", "not_extractable")
        elif entry == "retry":  # 만료 → 바로 재시도(expired는 재시도 가능)
            assert retry(env, cid).json()["status"] == "PENDING_REVIEW"
        else:
            assert err(revert(env, cid)) == (409, "CONFLICT", "not_revertible")
    if entry == "retry":
        assert len(mock.calls) == 1
    else:
        assert mock.calls == [] and status_of(env, cid) == ("FAILED", "expired")


def test_expiry_marks_the_attempt(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = failed_with(env, "timeout")
    with api_conn(env) as conn, conn.transaction():
        attempt = service.begin_attempt(
            conn, Setup(MockExtractor(), Models("main", None)), uuid.UUID(cid), True
        )
    at(monkeypatch, started_at(env, cid) + timedelta(minutes=10, seconds=1))
    assert env.client.get(f"{C}/{cid}").json()["status"] == "FAILED"
    assert attempt_rows(env, cid) == [(attempt.id, False, None, "FAILED", "expired")]


# ═════════════════════════════ 늦은 응답(시도 식별자) ═════════════════════════════


@dataclass
class Superseding:
    """첫 호출 도중 A를 만료시키고 B(재시도)를 시작한 뒤 A의 응답을 돌려준다."""

    env: Env
    cid: str
    replies: list[Reply]
    setup_b: Setup
    calls: list[str] = field(default_factory=list[str])
    b_attempt: list[uuid.UUID] = field(default_factory=list[uuid.UUID])

    def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
        self.calls.append(model)
        if len(self.calls) == 1:
            cid = uuid.UUID(self.cid)
            a = current_attempt(self.env, self.cid)
            with api_conn(self.env) as conn:
                with conn.transaction():
                    later = datetime.now(UTC) + timedelta(hours=1)
                    assert extraction_repository.expire(cast(Any, conn), cid, later) == 1
                b = service.begin_attempt(cast(Any, conn), self.setup_b, cid, True, a)
                self.b_attempt.append(b.id)
        return self.replies[len(self.calls) - 1]


@pytest.mark.parametrize(
    "replies",
    [
        [Reply(response(item()), Usage(100, 0))],  # A 성공
        [Reply(BROKEN, Usage(100, 0)), Reply(response(item()), Usage(1, 0))],  # A 구조 오류 → 대체
    ],
)
def test_late_result_of_expired_attempt_never_overwrites_new_attempt(
    env: Env, replies: list[Reply]
) -> None:
    cid, _ = ready_flyer(env)
    plan = budget(10**12)
    late = Superseding(env, cid, replies, Setup(MockExtractor(), Models("main", "fb"), plan))
    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    app.dependency_overrides[get_setup] = lambda: Setup(late, Models("main", "fb"), plan)
    try:
        r = start(env, cid)
    finally:
        del app.dependency_overrides[get_setup]
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PROCESSING"  # B가 처리 중. A의 후보·상태를 쓰지 않았다
    assert late.calls == ["main"]  # A는 대체 호출을 하지 않는다
    with env.migration_connect() as conn:
        row = conn.execute(
            "select current_attempt_id, (select count(*) from app.collection_items i"
            " where i.collection_id = c.id) from app.collections c where id = %s",
            (cid,),
        ).fetchone()
    assert row is not None and row[0] == late.b_attempt[0] and row[1] == 0
    rows = attempt_rows(env, cid)
    assert [(r[3], r[4]) for r in rows] == [("FAILED", "expired"), (None, None)]
    usage = usage_rows(env, cid)
    # A: 보낸 호출 1회만 실제 토큰으로 한 번 정산, 대체 예약은 해제. B 예약은 그대로
    assert [(u[1], u[2], u[4]) for u in usage] == [
        (1, "SETTLED", 100),
        (2, "RELEASED", None),
        (1, "RESERVED", None),
        (2, "RESERVED", None),
    ]


# ═════════════════════════════ 비용 원장 ═════════════════════════════


def test_budget_allows_exactly_up_to_limit_and_refuses_beyond(env: Env) -> None:
    cid, _ = ready_flyer(env)
    other, _ = ready_flyer(env)
    reserved, used = ledger(env)
    with extractor(
        env,
        Reply(response(item()), Usage(1000, 50)),
        fallback=None,
        budget=budget(reserved + used + ONE_CALL),
    ):
        assert start(env, cid).json()["status"] == "PENDING_REVIEW"  # 한도와 같으면 허용
    assert ledger(env) == (reserved, used + 1000)  # 예약 8000 → 실제 1000으로 정산
    reserved, used = ledger(env)
    with extractor(
        env, response(item()), fallback=None, budget=budget(reserved + used + ONE_CALL - 1)
    ) as mock:
        r = start(env, other)
    assert err(r) == (409, "CONFLICT", "budget_exceeded")
    assert mock.calls == [] and status_of(env, other) == ("UPLOADED", None)
    assert attempt_rows(env, other) == [] and ledger(env) == (reserved, used)


@pytest.mark.parametrize(
    ("script", "expected_rows", "used_delta"),
    [
        # 기본 성공: 대체 예약 해제
        ([Reply("OK", Usage(10, 0))], [(1, "SETTLED", 10), (2, "RELEASED", None)], 10),
        # 구조 오류 → 대체 성공: 두 호출 모두 실제 토큰
        (
            [Reply(BROKEN, Usage(5, 0)), Reply("OK", Usage(7, 0))],
            [(1, "SETTLED", 5), (2, "SETTLED", 7)],
            12,
        ),
        # 실제액 > 예약액도 그대로 반영
        (
            [Reply("OK", Usage(ONE_CALL + 1, 0))],
            [(1, "SETTLED", ONE_CALL + 1), (2, "RELEASED", None)],
            ONE_CALL + 1,
        ),
        # 거부 응답에도 사용량이 있으면 실제 토큰
        ([MockFailure("refusal", Usage(3, 0))], [(1, "SETTLED", 3), (2, "RELEASED", None)], 3),
        # 보냈는데 사용량 없음(4xx·5xx·끊김): 예약액을 사용으로
        (
            [MockFailure("upstream_error")],
            [(1, "SETTLED", ONE_CALL), (2, "RELEASED", None)],
            ONE_CALL,
        ),
        # 보내지 않음(연결 실패): 해제
        (
            [MockFailure("network_error", None, sent=False)],
            [(1, "RELEASED", None), (2, "RELEASED", None)],
            0,
        ),
    ],
)
def test_settlement_per_call(
    env: Env, script: list[Any], expected_rows: list[tuple[Any, ...]], used_delta: int
) -> None:
    steps = [
        Reply(response(item()), s.usage) if isinstance(s, Reply) and s.text == "OK" else s
        for s in script
    ]
    cid, _ = ready_flyer(env)
    reserved, used = ledger(env)
    with extractor(env, *steps, budget=budget(10**12)):
        assert start(env, cid).status_code == 200
    assert [(u[1], u[2], u[4]) for u in usage_rows(env, cid)] == expected_rows
    assert [u[3] for u in usage_rows(env, cid)] == [ONE_CALL, ONE_CALL]
    assert ledger(env) == (reserved, used + used_delta)


def test_unknown_result_keeps_reservation_as_used(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """호출 뒤 예상 밖 예외(500)·만료: 보냈을 수 있는 기본 호출 예약은 남기고(사용으로 본다),
    승인 전 대체 예약만 만료가 해제한다."""
    cid, _ = ready_flyer(env)
    reserved, used = ledger(env)

    def broken(*_: Any) -> None:
        raise RuntimeError("settle crashed")

    monkeypatch.setattr(service, "_settle", broken)
    with extractor(env, response(item()), budget=budget(10**12)):
        r = start(env, cid)
    assert r.status_code == 500
    assert [(u[1], u[2]) for u in usage_rows(env, cid)] == [(1, "RESERVED"), (2, "RESERVED")]
    assert ledger(env) == (reserved + 2 * ONE_CALL, used)
    at(monkeypatch, started_at(env, cid) + timedelta(minutes=11))
    assert env.client.get(f"{C}/{cid}/extraction").json()["failure_reason"] == "expired"
    assert [(u[1], u[2]) for u in usage_rows(env, cid)] == [(1, "RESERVED"), (2, "RELEASED")]
    assert ledger(env) == (reserved + ONE_CALL, used)


def test_reservations_for_the_last_balance_are_serialized(env: Env) -> None:
    """다른 요청이 같은 달 원장을 잡고 있으면 기다렸다가 그 예약을 보고 판정한다(이중 사용 없음)."""
    cid, _ = ready_flyer(env)
    reserved, used = ledger(env)
    limit = reserved + used + ONE_CALL  # 한 건만 들어간다
    mock = MockExtractor([response(item())])
    errors: list[Exception] = []

    def contender() -> None:
        try:
            service.start(
                Connector(env.api_login.url),
                real_storage(),
                Setup(mock, Models("main", None), budget(limit)),
                uuid.UUID(cid),
            )
        except Exception as exc:
            errors.append(exc)

    with env.migration_connect() as holder:
        month = holder.execute(
            "select date_trunc('month', now() at time zone 'Asia/Seoul')::date"
        ).fetchone()
        assert month is not None
        holder.execute(
            "insert into app.ai_budget_months (month) values (%s) on conflict do nothing",
            (month[0],),
        )
        holder.commit()
        holder.execute(
            "select 1 from app.ai_budget_months where month = %s for update", (month[0],)
        )
        thread = threading.Thread(target=contender)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive()  # 원장 잠금을 기다린다
        holder.execute(  # 먼저 온 요청이 마지막 잔액을 예약했다고 치고 커밋
            "update app.ai_budget_months set reserved_micro = reserved_micro + %s where month = %s",
            (ONE_CALL, month[0]),
        )
        holder.commit()
        thread.join(10)
        holder.execute(  # 흉내 낸 예약을 되돌린다(다른 테스트의 차이 계산을 흐리지 않게)
            "update app.ai_budget_months set reserved_micro = reserved_micro - %s where month = %s",
            (ONE_CALL, month[0]),
        )
    assert len(errors) == 1 and getattr(errors[0], "status_code", None) == 409
    assert mock.calls == [] and status_of(env, cid) == ("UPLOADED", None)


def test_usage_endpoint_reports_current_month(env: Env) -> None:
    reserved, used = ledger(env)
    body = env.client.get("/api/v1/admin/ai-usage").json()
    assert body["month"] == datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m")
    assert (body["reserved_micro"], body["used_micro"]) == (reserved, used)
    assert body["budget_micro"] is None  # Mock 설정: OpenAI 예산 없음


# ═════════════════════════════ 외부 호출 중 DB 연결 ═════════════════════════════


def test_no_db_connection_is_held_during_model_calls(env: Env) -> None:
    """기본·대체 호출 도중 API 역할의 DB 세션이 하나도 없다(전이 커밋 → 반납 → 호출 → 새 연결)."""
    cid, _ = ready_flyer(env)
    sessions: list[int] = []

    @dataclass
    class Counting:
        replies: list[str]
        calls: list[str] = field(default_factory=list[str])

        def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
            self.calls.append(model)
            # 방금 닫은 세션이 잠깐 남아 보일 수 있어 1초까지 다시 본다. 연결을 쥐고 있었다면
            # 호출 내내 남아 있으므로 0이 되지 않는다
            count = -1
            for _ in range(20):
                with env.migration_connect() as conn:
                    row = conn.execute(
                        "select count(*) from pg_stat_activity where usename = %s"
                        " and application_name = 'ddooby-mart-api'",
                        (env.api_login.role,),
                    ).fetchone()
                assert row is not None
                count = int(cast(int, row[0]))
                if count == 0:
                    break
                time.sleep(0.05)
            sessions.append(count)
            return Reply(self.replies[len(self.calls) - 1], MOCK_USAGE)

    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    counting = Counting([BROKEN, response(item())])
    app.dependency_overrides[get_setup] = lambda: Setup(
        counting, Models("main", "fb"), budget(10**12)
    )
    try:
        assert start(env, cid).json()["status"] == "PENDING_REVIEW"
    finally:
        del app.dependency_overrides[get_setup]
    assert counting.calls == ["main", "fb"] and sessions == [0, 0]


# ═════════════════════════════ KST 월 경계 ═════════════════════════════

# 과거 시각으로 고정한다: 만료 판정(시계 - 실제 시작 시각)이 음수라 만료되지 않고,
# 이번 달 원장과도 섞이지 않는다
DEC_LAST = datetime(2025, 12, 31, 14, 59, 59, tzinfo=UTC)  # KST 2025-12-31 23:59:59
JAN_FIRST = datetime(2025, 12, 31, 15, 0, 0, tzinfo=UTC)  # KST 2026-01-01 00:00:00
DEC, JAN = date(2025, 12, 1), date(2026, 1, 1)


def month_ledger(env: Env, month: date) -> tuple[int, int]:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select coalesce(sum(reserved_micro), 0), coalesce(sum(used_micro), 0)"
            " from app.ai_budget_months where month = %s",
            (month,),
        ).fetchone()
    assert row is not None
    return int(cast(int, row[0])), int(cast(int, row[1]))


def months_of(env: Env, cid: str) -> list[date]:
    """시도 귀속 월 + 호출 기록 월(시도 순·호출 순)."""
    with env.migration_connect() as conn:
        rows = conn.execute(
            "select a.budget_month from app.extraction_attempts a where a.collection_id = %s"
            " union all (select u.budget_month from app.ai_usage_logs u"
            " join app.extraction_attempts a on a.id = u.attempt_id"
            " where a.collection_id = %s order by u.call_no)",
            (cid, cid),
        ).fetchall()
    return [cast(date, r[0]) for r in rows]


@pytest.mark.parametrize(
    ("moment", "month", "other"), [(DEC_LAST, DEC, JAN), (JAN_FIRST, JAN, DEC)]
)
def test_budget_month_follows_kst_calendar(
    env: Env, monkeypatch: pytest.MonkeyPatch, moment: datetime, month: date, other: date
) -> None:
    at(monkeypatch, moment)
    cid, _ = ready_flyer(env)
    mine, others = month_ledger(env, month), month_ledger(env, other)
    with extractor(env, Reply(response(item()), Usage(10, 0)), budget=budget(10**12)):
        assert start(env, cid).json()["status"] == "PENDING_REVIEW"
    assert months_of(env, cid) == [month, month, month]
    assert month_ledger(env, month) == (mine[0], mine[1] + 10)
    assert month_ledger(env, other) == others
    assert env.client.get("/api/v1/admin/ai-usage").json()["month"] == month.strftime("%Y-%m")


def test_attempt_crossing_month_settles_in_start_month(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """12월 마지막 초에 시작해 1월에 끝난 시도: 기본·대체 모두 12월에 정산, 1월 원장은 그대로."""
    now = [DEC_LAST]
    monkeypatch.setattr(service, "clock", lambda: now[0])
    cid, _ = ready_flyer(env)

    @dataclass
    class Crossing:
        calls: list[str] = field(default_factory=list[str])

        def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
            self.calls.append(model)
            if len(self.calls) == 1:
                now[0] = JAN_FIRST + timedelta(seconds=1)  # 기본 호출 도중 달이 바뀐다
                return Reply(BROKEN, Usage(5, 0))
            return Reply(response(item()), Usage(7, 0))

    dec, jan = month_ledger(env, DEC), month_ledger(env, JAN)
    crossing = Crossing()
    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    app.dependency_overrides[get_setup] = lambda: Setup(
        crossing, Models("main", "fb"), budget(10**12)
    )
    try:
        assert start(env, cid).json()["status"] == "PENDING_REVIEW"
    finally:
        del app.dependency_overrides[get_setup]
    assert crossing.calls == ["main", "fb"]
    assert months_of(env, cid) == [DEC, DEC, DEC]
    assert [(u[1], u[2], u[4]) for u in usage_rows(env, cid)] == [
        (1, "SETTLED", 5),
        (2, "SETTLED", 7),
    ]
    assert month_ledger(env, DEC) == (dec[0], dec[1] + 12)
    assert month_ledger(env, JAN) == jan
    assert env.client.get("/api/v1/admin/ai-usage").json()["month"] == "2026-01"


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Kiritimati", "America/Los_Angeles"])
def test_budget_month_ignores_session_time_zone(
    env: Env, monkeypatch: pytest.MonkeyPatch, zone: str
) -> None:
    cid, _ = ready_flyer(env)
    setup = Setup(MockExtractor(), Models("main", None), budget(10**12))
    with api_conn(env) as conn:
        conn.execute("select set_config('TimeZone', %s, false)", (zone,))
        # DB now() 기준도 세션 시간대와 무관하게 KST 달이다
        kst_now = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m")
        assert extraction_repository.current_usage(cast(Any, conn), None)["month"] == kst_now
        for moment, month in [(DEC_LAST, "2025-12"), (JAN_FIRST, "2026-01")]:
            assert extraction_repository.current_usage(cast(Any, conn), moment)["month"] == month
        at(monkeypatch, JAN_FIRST)
        attempt = service.begin_attempt(cast(Any, conn), setup, uuid.UUID(cid), False)
        row = conn.execute(
            "select budget_month from app.extraction_attempts where id = %s", (attempt.id,)
        ).fetchone()
    assert row is not None and row["budget_month"] == JAN
    assert months_of(env, cid) == [JAN, JAN]


# ═════════════════════════════ 예약 커밋 결과 불명 ═════════════════════════════


@pytest.mark.parametrize("committed", [True, False])
def test_reservation_commit_unknown_never_sends(
    env: Env, monkeypatch: pytest.MonkeyPatch, committed: bool
) -> None:
    """전이·예약 트랜잭션의 COMMIT 응답을 잃으면 503, 관문·외부 호출 0회.

    실제로 커밋됐으면 PROCESSING + 예약이 남고 만료 때 해제된다(외부 호출 전, called = false),
    커밋되지 않았으면 아무것도 남지 않는다."""
    real = service.begin_attempt
    gate_calls: list[uuid.UUID] = []

    def lost(conn: Any, setup: Any, collection_id: uuid.UUID, retry: bool) -> Any:
        if committed:
            real(conn, setup, collection_id, retry)
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        with conn.transaction():  # 바깥 트랜잭션째 롤백 = 커밋되지 않음
            real(conn, setup, collection_id, retry)
            raise psycopg.OperationalError("server closed the connection unexpectedly")

    def spy(conn: Any, storage: Any, collection_id: uuid.UUID, **_: Any) -> Any:
        gate_calls.append(collection_id)
        raise AssertionError("관문을 부르면 안 된다")

    cid, _ = ready_flyer(env)
    monkeypatch.setattr(service, "begin_attempt", lost)
    monkeypatch.setattr(service, "load_ai_inputs", spy)
    before = ledger(env)
    with extractor(env, budget=budget(10**12)) as mock:
        r = start(env, cid)
    assert r.status_code == 503 and r.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert gate_calls == [] and mock.calls == []
    if not committed:
        assert status_of(env, cid) == ("UPLOADED", None)
        assert attempt_rows(env, cid) == [] and ledger(env) == before
        return
    assert status_of(env, cid) == ("PROCESSING", None)
    assert [(u[1], u[2]) for u in usage_rows(env, cid)] == [(1, "RESERVED"), (2, "RESERVED")]
    assert ledger(env) == (before[0] + 2 * ONE_CALL, before[1])
    at(monkeypatch, started_at(env, cid) + timedelta(minutes=11))
    assert env.client.get(f"{C}/{cid}/extraction").json()["failure_reason"] == "expired"
    assert [(u[1], u[2]) for u in usage_rows(env, cid)] == [(1, "RELEASED"), (2, "RELEASED")]
    assert ledger(env) == before


# ═════════════════════════════ 리뷰 1차: 같은 실패에 대한 중복 재시도 ═════════════════════════════


@pytest.mark.parametrize("fast_failure", ["rate_limit", "timeout"])
def test_duplicate_retry_of_same_failure_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch, fast_failure: FailureReason
) -> None:
    """같은 화면의 재시도 두 건: 요청 2가 만료 판정 직후 멈춘 사이 요청 1이 B로 전이하고
    바로 실패해도 요청 2는 B의 실패를 재시도하지 않는다(409 attempt_mismatch,
    예약·관문·호출 0). B를 새로 읽은 뒤 명시적인 3번째 시도는 된다."""
    cid, _ = ready_flyer(env)
    plan = budget(10**12)
    mock = MockExtractor([MockFailure("timeout"), MockFailure(fast_failure), response(item())])
    real_gate = service.load_ai_inputs
    gate_calls: list[uuid.UUID] = []

    def gate(conn: Any, storage: Any, collection_id: uuid.UUID, **kw: Any) -> Any:
        gate_calls.append(collection_id)
        return real_gate(conn, storage, collection_id, **kw)

    monkeypatch.setattr(service, "load_ai_inputs", gate)
    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    app.dependency_overrides[get_setup] = lambda: Setup(mock, Models("main", None), plan)
    try:
        assert start(env, cid).json()["failure_reason"] == "timeout"  # 시도 A, 1회
        a = current_attempt(env, cid)
        assert a is not None

        paused, resume = threading.Event(), threading.Event()
        real_expire = service.expire_stale
        errors: list[Exception] = []
        second: list[threading.Thread] = []

        def expire_then_pause(conn: Any, collection_id: Any) -> int:
            count = real_expire(conn, collection_id)
            if second and threading.current_thread() is second[0]:
                paused.set()
                assert resume.wait(10)
            return count

        def request_two() -> None:
            try:
                service.retry(
                    Connector(env.api_login.url),
                    real_storage(),
                    Setup(mock, Models("main", None), plan),
                    uuid.UUID(cid),
                    a,
                )
            except Exception as exc:
                errors.append(exc)

        monkeypatch.setattr(service, "expire_stale", expire_then_pause)
        second.append(threading.Thread(target=request_two))
        second[0].start()
        assert paused.wait(10)
        first = retry(env, cid, a).json()  # 요청 1: B로 전이 → 바로 실패
        assert first["failure_reason"] == fast_failure and first["attempts_used"] == 2
        usage_before = usage_rows(env, cid)  # 패자 재개 직전(대체 모델 없음 → 시도당 예약 1건)
        resume.set()
        second[0].join(10)
        assert len(errors) == 1 and getattr(errors[0], "status_code", None) == 409
        detail = cast(Any, errors[0]).details[0]
        assert detail.type == "attempt_mismatch"
        assert len(mock.calls) == 2 and len(gate_calls) == 2
        assert len(attempt_rows(env, cid)) == 2 and usage_rows(env, cid) == usage_before
        assert status_of(env, cid) == ("FAILED", fast_failure)

        b = current_attempt(env, cid)
        assert b is not None and b != a
        assert err(retry(env, cid, a)) == (409, "CONFLICT", "attempt_mismatch")  # 옛 화면
        third = retry(env, cid, b).json()  # B를 새로 읽은 뒤 명시적 3번째
    finally:
        del app.dependency_overrides[get_setup]
    assert third["status"] == "PENDING_REVIEW" and third["attempts_used"] == 3
    assert third["current_attempt_id"] == str(current_attempt(env, cid))
    assert len(mock.calls) == 3


def test_attempt_ref_for_rows_without_attempt_and_revert(env: Env) -> None:
    """현재 시도가 없는 행(옛 T13 행·되돌린 뒤)은 null로 맞춘다. 되돌리기도 같은 대조를 한다."""
    cid = failed_with(env, "timeout")  # current_attempt_id null
    other = uuid.uuid4()
    with extractor(env, response(item())) as mock:
        assert err(retry(env, cid, other)) == (409, "CONFLICT", "attempt_mismatch")
        assert mock.calls == []
        assert retry(env, cid, None).json()["status"] == "PENDING_REVIEW"
    gate = failed_with(env, "redaction_required")
    assert err(revert(env, gate, other)) == (409, "CONFLICT", "attempt_mismatch")
    assert revert(env, gate, None).json()["status"] == "UPLOADED"
    body = env.client.post(f"{C}/{gate}/extraction/revert", json={})
    assert body.status_code == 422  # attempt_id는 필수(null은 명시)


# ═════════════════════════════ 리뷰 1차: 조회 스냅샷 ═════════════════════════════


def _processing_attempt(env: Env, cid: str, called: bool) -> uuid.UUID:
    with api_conn(env) as conn:
        a = service.begin_attempt(
            cast(Any, conn), Setup(MockExtractor(), Models("main", None)), uuid.UUID(cid), False
        )
        if called:
            extraction_repository.mark_called(cast(Any, conn), a.id, None)
    return a.id


@pytest.mark.parametrize("event", ["called", "finished", "retried"])
def test_read_is_one_snapshot(env: Env, monkeypatch: pytest.MonkeyPatch, event: str) -> None:
    """수집을 읽은 뒤 시도 이력을 읽기 전에 다른 연결이 호출 표시·완료·재시도를 커밋해도
    응답은 섞이지 않는다."""
    cid, _ = ready_flyer(env)
    collection = uuid.UUID(cid)
    a = _processing_attempt(env, cid, called=event != "called")
    if event == "retried":
        with api_conn(env) as conn:
            assert extraction_repository.mark_failed(cast(Any, conn), collection, a, "timeout", "m")

    def commit_event() -> None:
        with api_conn(env) as conn:
            c = cast(Any, conn)
            if event == "called":
                extraction_repository.mark_called(c, a, None)
            elif event == "finished":
                assert extraction_repository.mark_failed(c, collection, a, "timeout", "m")
            else:
                setup = Setup(MockExtractor(), Models("main", None))
                service.begin_attempt(c, setup, collection, True, a)

    real = extraction_repository.attempts
    fired: list[bool] = []

    def attempts_after_event(conn: Any, collection_id: uuid.UUID) -> Any:
        if not fired:
            fired.append(True)
            commit_event()
        return real(conn, collection_id)

    monkeypatch.setattr(extraction_repository, "attempts", attempts_after_event)
    body = env.client.get(f"{C}/{cid}/extraction").json()
    assert fired == [True]
    attempts = body["attempts"]
    assert body["attempts_used"] == sum(1 for x in attempts if x["called"])
    assert body["current_attempt_id"] == str(a) and [x["id"] for x in attempts] == [str(a)]
    if event == "called":
        assert body["status"] == "PROCESSING" and body["attempts_used"] == 0
    elif event == "finished":
        assert body["status"] == "PROCESSING" and attempts[0]["outcome"] is None
    else:
        assert body["status"] == "FAILED" and attempts[0]["failure_reason"] == "timeout"
    after = env.client.get(f"{C}/{cid}/extraction").json()  # 다음 조회는 커밋을 본다
    assert after != body


# ═════════════════════════════ 리뷰 1차: 대체 호출 승인 vs 만료 ═════════════════════════════


def _later() -> datetime:
    return datetime.now(UTC) + timedelta(hours=1)


def _call_status(env: Env, cid: str, call_no: int) -> str:
    return next(u[2] for u in usage_rows(env, cid) if u[1] == call_no)


@pytest.mark.parametrize("expiry_first", [True, False])
def test_fallback_approval_and_expiry_are_serialized(env: Env, expiry_first: bool) -> None:
    """만료가 먼저면 대체 승인 0건(대체 예약은 만료가 해제), 승인이 먼저면 APPROVED로
    진행 중 호출이라 만료가 해제하지 않고 그 호출의 실제 비용으로 정산한다.
    어느 쪽이든 결과는 저장하지 않는다."""
    cid, _ = ready_flyer(env)
    collection = uuid.UUID(cid)
    seen: list[str] = []

    @dataclass
    class Racing:
        calls: list[str] = field(default_factory=list[str])

        def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
            self.calls.append(model)
            expire_now = (len(self.calls) == 1) == expiry_first
            if len(self.calls) == 2:
                seen.append(_call_status(env, cid, 2))  # 승인 기록
            if expire_now:
                with api_conn(env) as conn, conn.transaction():
                    assert extraction_repository.expire(cast(Any, conn), collection, _later()) == 1
                seen.append(_call_status(env, cid, 2))  # 만료 직후 대체 예약
            if len(self.calls) == 1:
                return Reply(BROKEN, Usage(5, 0))
            return Reply(response(item()), Usage(7, 0))

    reserved, used = ledger(env)
    racing = Racing()
    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    app.dependency_overrides[get_setup] = lambda: Setup(
        racing, Models("main", "fb"), budget(10**12)
    )
    try:
        body = start(env, cid).json()
    finally:
        del app.dependency_overrides[get_setup]
    assert body["status"] == "FAILED" and body["failure_reason"] == "expired"
    assert body["items"] == []
    settled = [(u[1], u[2], u[4]) for u in usage_rows(env, cid)]
    if expiry_first:
        assert racing.calls == ["main"] and seen == ["RELEASED"]
        assert settled == [(1, "SETTLED", 5), (2, "RELEASED", None)]
        assert ledger(env) == (reserved, used + 5)
    else:
        assert racing.calls == ["main", "fb"] and seen == ["APPROVED", "APPROVED"]
        assert settled == [(1, "SETTLED", 5), (2, "SETTLED", 7)]
        assert ledger(env) == (reserved, used + 12)


def test_fallback_approval_waits_for_collection_lock(env: Env) -> None:
    """승인은 수집 행 잠금을 잡는다: 다른 연결이 행을 쥐고 있으면 기다린다(만료와 같은 잠금)."""
    cid, _ = ready_flyer(env)
    collection = uuid.UUID(cid)
    locked_at: list[float] = []

    @dataclass
    class Blocked:
        calls: list[str] = field(default_factory=list[str])

        def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
            self.calls.append(model)
            if len(self.calls) == 1:
                holder = api_conn(env)
                holder.execute("begin")
                holder.execute("select 1 from app.collections where id = %s for update", (cid,))
                locked_at.append(time.monotonic())
                threading.Timer(0.5, lambda: (holder.execute("rollback"), holder.close())).start()
                return Reply(BROKEN, Usage(5, 0))
            # 승인(대체 호출 직전)은 잠금이 풀린 뒤에야 났다
            assert time.monotonic() - locked_at[0] >= 0.45
            return Reply(response(item()), Usage(7, 0))

    blocked = Blocked()
    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    app.dependency_overrides[get_setup] = lambda: Setup(
        blocked, Models("main", "fb"), budget(10**12)
    )
    try:
        assert start(env, cid).json()["status"] == "PENDING_REVIEW"
    finally:
        del app.dependency_overrides[get_setup]
    assert blocked.calls == ["main", "fb"] and str(collection) == cid


# ═════════════════════════════ 리뷰 1차: 보내지 않은 시도의 만료 ═════════════════════════════


def test_expiry_releases_reservations_of_attempt_never_sent(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """관문 단계의 예상 밖 예외(called = false)로 끝난 시도는 만료 때 예약을 모두 해제한다."""

    def crash(conn: Any, storage: Any, collection_id: uuid.UUID, **_: Any) -> Any:
        raise RuntimeError("storage client crashed")

    monkeypatch.setattr(service, "load_ai_inputs", crash)
    cid, _ = ready_flyer(env)
    reserved, used = ledger(env)
    with extractor(env, budget=budget(10**12)) as mock:
        assert start(env, cid).status_code == 500
    assert mock.calls == [] and [r[1] for r in attempt_rows(env, cid)] == [False]
    assert ledger(env) == (reserved + 2 * ONE_CALL, used)
    at(monkeypatch, started_at(env, cid) + timedelta(minutes=11))
    assert env.client.get(f"{C}/{cid}/extraction").json()["failure_reason"] == "expired"
    assert [(u[1], u[2]) for u in usage_rows(env, cid)] == [(1, "RELEASED"), (2, "RELEASED")]
    assert ledger(env) == (reserved, used)


# ═════════════════════════════ 재리뷰 1: 되돌리기 응답 ═════════════════════════════


def test_revert_response_is_built_under_its_own_lock(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """되돌리기 응답을 만드는 동안 새 시작 전이는 수집 행 잠금에서 기다린다.
    응답은 UPLOADED·현재 시도 null이고, 그 뒤 조회만 새 시도를 보인다."""
    cid = failed_with(env, "redaction_required")
    real = service._read_snapshot  # pyright: ignore[reportPrivateUsage]
    started: list[uuid.UUID] = []
    waited: list[bool] = []
    starter: list[threading.Thread] = []

    def begin_new() -> None:
        with api_conn(env) as conn:
            setup = Setup(MockExtractor(), Models("main", None))
            started.append(service.begin_attempt(cast(Any, conn), setup, uuid.UUID(cid), False).id)

    def snapshot_while_racing(conn: Any, collection_id: uuid.UUID) -> Any:
        if not starter:
            starter.append(threading.Thread(target=begin_new))
            starter[0].start()
            starter[0].join(0.5)
            waited.append(starter[0].is_alive())  # 되돌리기의 행 잠금을 기다린다
        return real(conn, collection_id)

    monkeypatch.setattr(service, "_read_snapshot", snapshot_while_racing)
    body = revert(env, cid, None).json()
    starter[0].join(10)
    assert waited == [True] and len(started) == 1
    assert body["status"] == "UPLOADED" and body["current_attempt_id"] is None
    assert body["processing_started_at"] is None and body["failure_reason"] is None
    after = env.client.get(f"{C}/{cid}/extraction").json()
    assert after["status"] == "PROCESSING" and after["current_attempt_id"] == str(started[0])
