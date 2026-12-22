"""AI 추출 실행·재시도·되돌리기·조회 (T13·T14a, docs/api/contract.md 5.7·5.8절).

호출 순서(contract 5.7.1·5.8.2):
1. 수집이 `UPLOADED`이고 표시용 `ai_ready`인지 본다(가림 안 된 영수증 등은 상태를 바꾸지 않고 409)
2. 한 트랜잭션에서 수집 행을 잠그고 → 시도 행 → `PROCESSING` 조건부 전이 → (예산이 있으면) 월 원장을
   잠가 기본·대체 호출의 최대 예상비용을 예약하고 **커밋**한다. 예산이 모자라면 전부 롤백(409,
   상태 그대로). 진 요청은 409이고 관문·외부 호출을 하지 않는다. 커밋 결과가 불명이면 503
3. 커밋 뒤 `load_ai_inputs(..., allowed_statuses={"PROCESSING"})`. 차단이면 외부 호출 0회,
   `FAILED` + 차단 사유, 예약 해제. 통과하면 "이 시도로 아직 처리 중"을 잠금 안에서 확인하고
   `called`를 기록한다
   (여기서부터 수집당 3회 한도에 센다)
4. **DB 연결을 닫고** 기본 모델 1회. 호출마다 새 연결로 정산한다. 구조 오류일 때만 대체 모델 1회 —
   그 전에 수집 행 잠금 안에서 만료를 판정하고 이 시도가 아직 현재일 때만 송신을 승인(APPROVED)한다
5. 새 연결로 결과를 저장한다. 수집이 아직 **이 시도로** `PROCESSING`일 때만(만료 뒤 늦은 응답 거부)

`FAILED`·`PENDING_REVIEW`로 바꿀 때 수집이 이 시도로 처리 중이 아니면 덮어쓰지 않고 로그만 남긴다.
"""

import logging
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime
from typing import get_args

import psycopg

from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Row
from app.db.integrity import transient_errors
from app.modules.collection import repository as collections
from app.modules.collection.ai_input import AiImage, AiInputBlocked, BlockReason, load_ai_inputs
from app.modules.collection.storage import Storage
from app.modules.extraction import repository, review
from app.modules.extraction.budget import Budget, max_cost, usage_cost
from app.modules.extraction.output import ExtractionOutput, StructureError, parse_output
from app.modules.extraction.provider import DocumentExtractor, ProviderFailure, Usage

logger = logging.getLogger(__name__)

PROCESSING = "PROCESSING"
MAX_ATTEMPTS = 3
# 문서 값·후보를 보여 주는 상태(REJECTED는 읽기만, T16)
REVIEWED = ("PENDING_REVIEW", "REJECTED", "COMPLETED")
# 관문 차단 사유: 재시도가 아니라 되돌리기(FAILED → UPLOADED, 횟수 차감 없음)
GATE_REASONS = frozenset(get_args(BlockReason))
# 재시도 가능(FAILED → PROCESSING). auth_error는 키가 바뀌었을 때만(_check_retry)
RETRYABLE = frozenset(
    {
        "timeout",
        "rate_limit",
        "upstream_error",
        "network_error",
        "save_failed",
        "expired",
        "invalid_structure",
        "no_items",
    }
)

Connect = Callable[[], AbstractContextManager[Conn]]
Settle = Callable[[int, str, Usage | None, bool], None]


def clock() -> datetime | None:
    """만료 판정·비용 귀속 월의 기준 시각. None = DB now(). 테스트만 바꾼다(만료·KST 월 경계)."""
    return None


@dataclass(frozen=True)
class Models:
    primary: str
    fallback: str | None

    def chain(self) -> list[str]:
        if self.fallback and self.fallback != self.primary:
            return [self.primary, self.fallback]
        return [self.primary]


@dataclass(frozen=True)
class Setup:
    """provider + 모델 + 예산(None = 비용 회계 없음, Mock 기본) + 키 지문(None = 키 없음)."""

    extractor: DocumentExtractor
    models: Models
    budget: Budget | None = None
    key_fingerprint: str | None = None


@dataclass(frozen=True)
class Outcome:
    output: ExtractionOutput | None
    failure: str | None
    model: str
    calls: int = 1
    stale: bool = False  # 대체 호출 전에 이 시도가 만료·교체됨(결과를 쓰지 않는다)


@dataclass(frozen=True)
class Attempt:
    id: uuid.UUID
    collection_id: uuid.UUID


def _conflict(kind: str, message: str) -> AppError:
    detail = ErrorDetail(loc=["path", "id"], message=message, type=kind)
    return AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], [detail])


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", DEFAULT_MESSAGES[404])


def _not_extractable() -> AppError:
    return _conflict("not_extractable", "추출을 시작할 수 있는 상태(UPLOADED)가 아닙니다.")


def run_models(
    extractor: DocumentExtractor,
    images: Sequence[AiImage],
    models: Models,
    settle: Settle | None = None,
    may_fallback: Callable[[], bool] | None = None,
) -> Outcome:
    """기본 모델 → (구조 오류일 때만) 대체 모델. 호출은 최대 2회, 순환 없음.

    `settle(call_no, model, usage, sent)`: 호출이 끝날 때마다(성공·실패 모두). `may_fallback()`:
    대체 호출 직전에 False면 멈춘다(stale)."""
    chain = models.chain()
    for call_no, model in enumerate(chain, start=1):
        if call_no > 1 and may_fallback is not None and not may_fallback():
            return Outcome(None, None, chain[call_no - 2], call_no - 1, stale=True)
        try:
            reply = extractor.request(images, model)
        except ProviderFailure as failure:
            if settle is not None:
                settle(call_no, model, failure.usage, failure.sent)
            return Outcome(None, failure.reason, model, call_no)
        if settle is not None:
            settle(call_no, model, reply.usage, True)
        try:
            output = parse_output(reply.text, len(images))
        except StructureError:
            logger.warning("ai_invalid_structure model=%s", model)
            continue
        if not output.items:
            return Outcome(None, "no_items", model, call_no)
        return Outcome(output, None, model, call_no)
    return Outcome(None, "invalid_structure", chain[-1], len(chain))


# ───────────────────────────── 만료 ─────────────────────────────


def expire_stale(conn: Conn, collection_id: uuid.UUID | None) -> int:
    """`PROCESSING` 10분 초과 → `FAILED expired`(조건부, 여러 번 불러도 한 번). None이면 전부."""
    with transient_errors(), conn.transaction():
        count = repository.expire(conn, collection_id, clock())
    if count:
        logger.warning("ai_extraction_expired collection_id=%s count=%s", collection_id, count)
    return count


# ───────────────────────────── 시작·재시도·되돌리기 ─────────────────────────────


def _check_retry(row: Row, setup: Setup) -> None:
    reason = row["failure_reason"]
    if row["status"] != "FAILED":
        raise _conflict("not_retryable", "재시도할 수 있는 상태(FAILED)가 아닙니다.")
    if reason in GATE_REASONS:
        raise _conflict(
            "revert_required", "외부 전송 전에 막힌 실패입니다. 되돌린 뒤 고쳐서 다시 시작하세요."
        )
    if reason == "auth_error":
        if setup.key_fingerprint is None or setup.key_fingerprint == row["failed_key"]:
            raise _conflict("key_unchanged", "API 키가 바뀌지 않아 재시도할 수 없습니다.")
    elif reason not in RETRYABLE:
        raise _conflict("not_retryable", "재시도할 수 없는 실패 사유입니다.")


def _reserve(
    conn: Conn, setup: Setup, budget: Budget, attempt_id: uuid.UUID, month: date, images: int
) -> None:
    """기본·대체 호출의 최대 예상비용을 월 원장 잠금 안에서 함께 예약한다.

    같은 잔액을 두 요청이 함께 쓰지 못한다."""
    amounts = [
        (call_no, model, max_cost(budget.prices[model], images))
        for call_no, model in enumerate(setup.models.chain(), start=1)
    ]
    total = sum(amount for _, _, amount in amounts)
    ledger = repository.lock_month(conn, month)
    if ledger["used_micro"] + ledger["reserved_micro"] + total > budget.limit_micro:
        logger.warning("ai_budget_exceeded month=%s", month)
        raise _conflict("budget_exceeded", "이번 달 AI 비용 한도에 도달해 추출할 수 없습니다.")
    repository.add_to_month(conn, month, total, 0)
    for call_no, model, amount in amounts:
        repository.insert_reservation(conn, attempt_id, call_no, month, model, amount)


def _check_attempt(row: Row, expected: uuid.UUID | None) -> None:
    """요청이 본 현재 시도와 잠금 안의 현재 시도가 같아야 한다(같은 실패에 대한 중복 요청 차단).
    시도 기록 전의 옛 행·되돌린 뒤처럼 현재 시도가 없으면 null로 맞춘다."""
    if row["current_attempt_id"] != expected:
        raise _conflict(
            "attempt_mismatch", "그 사이 시도가 바뀌었습니다. 최신 상태를 다시 읽고 요청하세요."
        )


def begin_attempt(
    conn: Conn,
    setup: Setup,
    collection_id: uuid.UUID,
    retry: bool,
    expected: uuid.UUID | None = None,
) -> Attempt:
    """시작(retry=False)·재시도(retry=True, `expected` = 요청이 본 현재 시도) 전이 + 예약."""
    with transient_errors(), conn.transaction():
        row = repository.lock_collection(conn, collection_id)
        if row is None:
            raise not_found()
        if retry:
            _check_attempt(row, expected)
            _check_retry(row, setup)
        elif row["status"] != "UPLOADED":
            raise _not_extractable()
        if row["attempts_used"] >= MAX_ATTEMPTS:
            raise _conflict("attempts_exhausted", "추출 시도 3회를 모두 썼습니다.")
        attempt_id = uuid.uuid4()
        month = repository.insert_attempt(conn, attempt_id, collection_id, clock())
        if not repository.begin_processing(conn, collection_id, attempt_id, str(row["status"])):
            raise _not_extractable()
        if setup.budget is not None:
            _reserve(conn, setup, setup.budget, attempt_id, month, int(row["image_count"]))
    return Attempt(attempt_id, collection_id)


def start(
    connect: Connect, storage: Storage, setup: Setup, collection_id: uuid.UUID
) -> dict[str, object]:
    with connect() as conn:
        expire_stale(conn, collection_id)
        summary = collections.get_summary(conn, collection_id)
        if summary is None:
            raise not_found()
        if summary["status"] != "UPLOADED":
            raise _not_extractable()
        if not summary["ai_ready"]:
            raise _conflict(
                "not_ai_ready", "가림이 끝나지 않은 영수증 등 AI로 보낼 수 없는 이미지가 있습니다."
            )
        attempt = begin_attempt(conn, setup, collection_id, retry=False)
    return _run(connect, storage, setup, attempt)


def retry(
    connect: Connect,
    storage: Storage,
    setup: Setup,
    collection_id: uuid.UUID,
    expected: uuid.UUID | None,
) -> dict[str, object]:
    with connect() as conn:
        expire_stale(conn, collection_id)
        attempt = begin_attempt(conn, setup, collection_id, True, expected)
    return _run(connect, storage, setup, attempt)


def revert(
    connect: Connect, collection_id: uuid.UUID, expected: uuid.UUID | None
) -> dict[str, object]:
    with connect() as conn:
        expire_stale(conn, collection_id)
        with transient_errors(), conn.transaction():
            row = repository.lock_collection(conn, collection_id)
            if row is None:
                raise not_found()
            _check_attempt(row, expected)
            if row["status"] != "FAILED" or row["failure_reason"] not in GATE_REASONS:
                raise _conflict(
                    "not_revertible", "외부 전송 관문에서 막힌 FAILED만 되돌릴 수 있습니다."
                )
            repository.revert(conn, collection_id)
            # 응답도 같은 잠금 트랜잭션에서 만든다(커밋 직후 다른 요청의 새 시작이 섞이지 않게)
            return read_snapshot(conn, collection_id)


# ───────────────────────────── 처리 ─────────────────────────────


def _run(connect: Connect, storage: Storage, setup: Setup, attempt: Attempt) -> dict[str, object]:
    # 여기부터 수집은 PROCESSING으로 커밋됐다. 예상하지 못한 예외는 기록하지 않고 다시 던진다
    # (500/503, PROCESSING으로 남음 → 10분 뒤 만료, 남은 예약은 사용으로 본다). 찾을 수 있게
    # 수집 id·예외 종류만 남긴다(contract 5.7.1)
    try:
        return _process(connect, storage, setup, attempt)
    except Exception as exc:
        logger.error(
            "ai_extraction_aborted collection_id=%s error_type=%s",
            attempt.collection_id,
            type(exc).__name__,
        )
        raise


def _process(
    connect: Connect, storage: Storage, setup: Setup, attempt: Attempt
) -> dict[str, object]:
    cid = attempt.collection_id
    with connect() as conn:
        # 관문이 돌려준 바이트만 보낸다(contract 5.6.5)
        try:
            images = load_ai_inputs(conn, storage, cid, allowed_statuses={PROCESSING})
        except AiInputBlocked as blocked:
            _release_unused(conn, attempt, 0)
            _fail(conn, attempt, blocked.reason, None)
            return _read(conn, cid)
        with transient_errors(), conn.transaction():
            current = repository.lock_current(conn, cid, attempt.id)
            if current:
                repository.mark_called(conn, attempt.id, setup.key_fingerprint)
        if not current:
            _release_unused(conn, attempt, 0)
            logger.warning("ai_attempt_superseded collection_id=%s", cid)
            return _read(conn, cid)

    # 외부 호출 중에는 DB 연결을 쥐지 않는다(정산·대체 판정은 그때그때 새 연결)
    def settle(call_no: int, model: str, usage: Usage | None, sent: bool) -> None:
        if setup.budget is not None:
            with connect() as c:
                _settle(c, setup.budget, attempt, call_no, model, usage, sent)

    def may_fallback() -> bool:
        # 만료와 대체 송신 승인을 같은 수집 행 잠금으로 줄 세운다. 만료가 먼저면 승인 0건
        # (대체 예약은 만료가 해제), 승인이 먼저면 APPROVED로 남아 만료돼도 해제하지 않는다.
        # 승인 뒤 실제 송신까지의 간격은 DB로 없앨 수 없다(contract 5.8.2)
        with connect() as c, transient_errors(), c.transaction():
            if repository.expire(c, cid, clock()):
                logger.warning("ai_extraction_expired collection_id=%s count=1", cid)
            if not repository.lock_current(c, cid, attempt.id):
                return False
            repository.approve_fallback(c, attempt.id)
            return True

    outcome = run_models(setup.extractor, images, setup.models, settle, may_fallback)
    logger.info(
        "ai_extraction_done collection_id=%s model=%s failure=%s items=%s stale=%s",
        cid,
        outcome.model,
        outcome.failure,
        len(outcome.output.items) if outcome.output else 0,
        outcome.stale,
    )
    with connect() as conn:
        _release_unused(conn, attempt, outcome.calls)
        if outcome.stale:
            logger.warning("ai_result_discarded collection_id=%s", cid)
        elif outcome.output is None:
            assert outcome.failure is not None
            _fail(conn, attempt, outcome.failure, outcome.model)
        else:
            _save(conn, attempt, outcome)
        return _read(conn, cid)


def _settle(
    conn: Conn,
    budget: Budget,
    attempt: Attempt,
    call_no: int,
    model: str,
    usage: Usage | None,
    sent: bool,
) -> None:
    """호출 1회 정산(한 트랜잭션: 사용 기록 + 원장). 이미 정산·해제됐으면 아무것도 하지 않는다.

    사용량이 있으면 실제 토큰 비용. 없으면 보내지 않은 경우만 해제, 그 밖(4xx·5xx·끊김)은 예약액을
    쓴 것으로 본다(contract 5.8.4 — 0원으로 확정하지 않는다). 시도가 만료돼도 정산은 한다."""
    with conn.transaction():
        row = repository.lock_reservation(conn, attempt.id, call_no)
        if row is None:
            return
        month, reserved = row["budget_month"], int(row["reserved_micro"])
        repository.lock_month(conn, month)
        if usage is not None:
            cost = usage_cost(budget.prices[model], usage)
            repository.settle_reservation(
                conn, attempt.id, call_no, "SETTLED", cost, usage.input_tokens, usage.output_tokens
            )
        elif not sent:
            cost = 0
            repository.settle_reservation(conn, attempt.id, call_no, "RELEASED", None, None, None)
        else:
            cost = reserved
            repository.settle_reservation(conn, attempt.id, call_no, "SETTLED", cost, None, None)
        repository.add_to_month(conn, month, -reserved, cost)


def _release_unused(conn: Conn, attempt: Attempt, made_calls: int) -> None:
    """호출하지 않은 예약을 해제한다(관문 차단·대체 불필요). 호출한 예약은 정산이 맡는다."""
    with conn.transaction():
        for row in repository.reservations_after(conn, attempt.id, made_calls):
            reservation = repository.lock_reservation(conn, attempt.id, row["call_no"])
            if reservation is None:
                continue
            repository.lock_month(conn, reservation["budget_month"])
            repository.settle_reservation(
                conn, attempt.id, row["call_no"], "RELEASED", None, None, None
            )
            repository.add_to_month(
                conn, reservation["budget_month"], -int(reservation["reserved_micro"]), 0
            )


def _fail(conn: Conn, attempt: Attempt, reason: str, model: str | None) -> None:
    with transient_errors(), conn.transaction():
        recorded = repository.mark_failed(conn, attempt.collection_id, attempt.id, reason, model)
    if not recorded:
        logger.warning(
            "ai_failure_not_recorded collection_id=%s reason=%s", attempt.collection_id, reason
        )


def _save(conn: Conn, attempt: Attempt, outcome: Outcome) -> None:
    assert outcome.output is not None
    cid = attempt.collection_id
    try:
        with conn.transaction():
            if not repository.lock_current(conn, cid, attempt.id):
                logger.warning("ai_result_discarded collection_id=%s", cid)
                return
            repository.insert_items(conn, cid, outcome.output)
            repository.mark_pending_review(conn, cid, attempt.id, outcome.output, outcome.model)
    except psycopg.OperationalError:
        raise  # 연결 문제: 실패 기록도 못 한다(503, 처리 중으로 남으면 10분 뒤 만료)
    except psycopg.Error as exc:
        logger.warning(
            "ai_result_save_failed collection_id=%s error_type=%s", cid, type(exc).__name__
        )
        _fail(conn, attempt, "save_failed", outcome.model)


# ───────────────────────────── 조회 ─────────────────────────────


def get(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    expire_stale(conn, collection_id)
    return _read(conn, collection_id)


def _read(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    # 수집·사용 횟수·시도 이력·후보를 한 스냅샷으로 읽는다(그 사이 호출 표시·완료·재시도가 커밋돼도
    # 섞이지 않게)
    with transient_errors(), conn.transaction():
        conn.execute("set transaction isolation level repeatable read")
        return read_snapshot(conn, collection_id)


def item_view(row: Row) -> dict[str, object]:
    """후보 한 건의 응답 값. 검수 오류는 저장된 값에서 매번 계산한다."""
    matched = None
    if row["matched_product_id"] is not None:
        matched = {
            "id": row["matched_product_id"],
            "name": row["matched_name"],
            "brand": row["matched_brand"],
            "quantity": row["matched_quantity"],
            "quantity_unit": row["matched_quantity_unit"],
            "pack_count": row["matched_pack_count"],
            "active": row["matched_active"] is True,
        }
    return {
        **row,
        "matched_product": matched,
        "review_errors": review.item_errors(row),
        "approval_errors": review.approval_errors(row),
    }


def read_snapshot(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    row = repository.get_extraction(conn, collection_id)
    if row is None:
        raise not_found()
    document = None
    if row["status"] in REVIEWED:
        values = {
            "store_name": row["extracted_store_name"],
            "observed_at": row["extracted_observed_at"],
            "promotion_start": row["extracted_promotion_start"],
            "promotion_end": row["extracted_promotion_end"],
        }
        document = {**values, "review_errors": review.document_errors(values)}
    # 후보는 PENDING_REVIEW 전이와 같은 트랜잭션에서만 생긴다. 같은 스냅샷이라 수집 상태와 맞는다
    items = (
        [item_view(item) for item in repository.items(conn, collection_id)]
        if row["status"] in REVIEWED
        else []
    )
    return {
        **row,
        "attempts_limit": MAX_ATTEMPTS,
        "attempts": repository.attempts(conn, collection_id),
        "document": document,
        "items": items,
    }


ATTEMPT_CURSOR = "admin-extraction-attempts"


def _future_month() -> AppError:
    detail = ErrorDetail(
        loc=["query", "month"],
        message="아직 오지 않은 달은 조회할 수 없습니다.",
        type="future_month",
    )
    return AppError(422, "VALIDATION_ERROR", "입력값이 올바르지 않습니다.", [detail])


def usage(conn: Conn, budget: Budget | None, month: str | None = None) -> dict[str, object]:
    """월 비용 요약(5.15). 한 스냅샷(repeatable read)에서 원장·모델별·시도 수를 읽는다.

    `month`는 `YYYY-MM`(라우터가 형식 검사). 생략하면 이번 KST 달, 미래 달은 422. 지난달은 그때의
    한도를 저장하지 않으므로 `budget_micro`가 null이다."""
    with transient_errors(), conn.transaction():
        conn.execute("set transaction isolation level repeatable read, read only")
        current = repository.kst_month(conn, clock())
        target = current if month is None else date(int(month[:4]), int(month[5:]), 1)
        if target > current:
            raise _future_month()
        ledger = repository.month_usage(conn, target)
        models = repository.model_usage(conn, target)
        attempts = repository.attempt_counts(conn, target)
    is_current = target == current
    return {
        "month": target.strftime("%Y-%m"),
        "is_current": is_current,
        "budget_micro": budget.limit_micro if budget is not None and is_current else None,
        **ledger,
        "models": models,
        "attempts": attempts,
    }


def list_attempts(
    conn: Conn, outcome: str | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        at, attempt_id = decode_cursor(cursor, ATTEMPT_CURSOR, ["timestamp", "uuid"])
        assert isinstance(at, datetime) and isinstance(attempt_id, uuid.UUID)
        after = (at, attempt_id)
    rows = repository.list_attempts(conn, outcome, after, limit + 1)
    return page(rows, limit, ATTEMPT_CURSOR, lambda r: [r["started_at"], r["id"]])
