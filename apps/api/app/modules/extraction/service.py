"""AI 추출 실행·조회 (T13, docs/api/contract.md 5.7절).

호출 순서(T12 넘김, contract 5.6.5·5.7.1):
1. 수집이 `UPLOADED`이고 표시용 `ai_ready`인지 본다(가림 안 된 영수증 등은 상태를 바꾸지 않고 409)
2. `UPLOADED → PROCESSING` 조건부 전이를 **커밋**한다. 진 요청(동시 시작·재전달)은 409이고 관문·외부
   호출을 하지 않는다. 커밋 결과가 불명(연결 끊김)이면 503이고 외부 호출을 하지 않는다
3. 커밋 뒤 `load_ai_inputs(..., allowed_statuses={"PROCESSING"})`. 가린 본은 DB가 더 바꾸지 못한다.
   차단(`AiInputBlocked`)이면 외부 호출 0회, `FAILED` + 차단 사유
4. 기본 모델 1회. 구조 오류일 때만 대체 모델 1회(설정돼 있고 기본과 다를 때, 총 2회). 장애·거부·
   불완전·빈 응답은 대체 모델로 넘기지 않는다
5. 성공(품목 1개 이상)이면 한 트랜잭션에서 후보 저장 + `PENDING_REVIEW`.
   빈 품목은 `FAILED no_items`.
   저장이 실패하면 후보는 롤백되고 `FAILED save_failed`를 따로 기록한다

`FAILED`·`PENDING_REVIEW`로 바꿀 때 수집이 아직 `PROCESSING`인지 잠금 안에서 확인한다. 아니면
(T14 만료 등이 먼저 바꿈) 덮어쓰지 않고 로그만 남긴다. 처리 중 잠금·만료·비용 예약은 T14다.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.db.connection import Conn
from app.db.integrity import transient_errors
from app.modules.collection import repository as collections
from app.modules.collection.ai_input import AiImage, AiInputBlocked, load_ai_inputs
from app.modules.collection.storage import Storage
from app.modules.extraction import repository, review
from app.modules.extraction.output import ExtractionOutput, StructureError, parse_output
from app.modules.extraction.provider import DocumentExtractor, ProviderFailure

logger = logging.getLogger(__name__)

PROCESSING = "PROCESSING"


@dataclass(frozen=True)
class Models:
    primary: str
    fallback: str | None


@dataclass(frozen=True)
class Outcome:
    output: ExtractionOutput | None
    failure: str | None
    model: str


def _conflict(kind: str, message: str) -> AppError:
    detail = ErrorDetail(loc=["path", "id"], message=message, type=kind)
    return AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], [detail])


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", DEFAULT_MESSAGES[404])


def run_models(extractor: DocumentExtractor, images: Sequence[AiImage], models: Models) -> Outcome:
    """기본 모델 → (구조 오류일 때만) 대체 모델. 호출은 최대 2회, 순환 없음."""
    chain = [models.primary]
    if models.fallback and models.fallback != models.primary:
        chain.append(models.fallback)
    for model in chain:
        try:
            text = extractor.request(images, model)
        except ProviderFailure as failure:
            return Outcome(None, failure.reason, model)
        try:
            output = parse_output(text, len(images))
        except StructureError:
            logger.warning("ai_invalid_structure model=%s", model)
            continue
        if not output.items:
            return Outcome(None, "no_items", model)
        return Outcome(output, None, model)
    return Outcome(None, "invalid_structure", chain[-1])


def _fail(conn: Conn, collection_id: uuid.UUID, reason: str, model: str | None) -> None:
    with transient_errors(), conn.transaction():
        recorded = repository.mark_failed(conn, collection_id, reason, model)
    if not recorded:
        logger.warning("ai_failure_not_recorded collection_id=%s reason=%s", collection_id, reason)


def _save(conn: Conn, collection_id: uuid.UUID, outcome: Outcome) -> None:
    assert outcome.output is not None
    try:
        with conn.transaction():
            if not repository.lock_processing(conn, collection_id):
                logger.warning("ai_result_discarded collection_id=%s", collection_id)
                return
            repository.insert_items(conn, collection_id, outcome.output)
            repository.mark_pending_review(conn, collection_id, outcome.output, outcome.model)
    except psycopg.OperationalError:
        raise  # 연결 문제: 실패 기록도 못 한다(503, 처리 중으로 남으면 T14 만료)
    except psycopg.Error as exc:
        logger.warning(
            "ai_result_save_failed collection_id=%s error_type=%s",
            collection_id,
            type(exc).__name__,
        )
        _fail(conn, collection_id, "save_failed", outcome.model)


def start(
    conn: Conn,
    storage: Storage,
    extractor: DocumentExtractor,
    models: Models,
    collection_id: uuid.UUID,
) -> dict[str, object]:
    summary = collections.get_summary(conn, collection_id)
    if summary is None:
        raise not_found()
    if summary["status"] != "UPLOADED":
        raise _conflict("not_extractable", "추출을 시작할 수 있는 상태(UPLOADED)가 아닙니다.")
    if not summary["ai_ready"]:
        raise _conflict(
            "not_ai_ready", "가림이 끝나지 않은 영수증 등 AI로 보낼 수 없는 이미지가 있습니다."
        )

    with transient_errors(), conn.transaction():
        started = repository.begin_processing(conn, collection_id)
    if not started:
        raise _conflict("not_extractable", "추출을 시작할 수 있는 상태(UPLOADED)가 아닙니다.")

    # 여기부터 수집은 PROCESSING으로 커밋됐다. 예상하지 못한 예외는 기록하지 않고 다시 던진다
    # (500/503, PROCESSING으로 남음 → T14 만료). 찾을 수 있게 수집 id·예외 종류만 남긴다
    # (contract 5.7.1)
    try:
        return _process(conn, storage, extractor, models, collection_id)
    except Exception as exc:
        logger.error(
            "ai_extraction_aborted collection_id=%s error_type=%s",
            collection_id,
            type(exc).__name__,
        )
        raise


def _process(
    conn: Conn,
    storage: Storage,
    extractor: DocumentExtractor,
    models: Models,
    collection_id: uuid.UUID,
) -> dict[str, object]:
    # 관문이 돌려준 바이트만 보낸다(contract 5.6.5)
    try:
        images = load_ai_inputs(conn, storage, collection_id, allowed_statuses={PROCESSING})
    except AiInputBlocked as blocked:
        _fail(conn, collection_id, blocked.reason, None)
        return get(conn, collection_id)

    outcome = run_models(extractor, images, models)
    logger.info(
        "ai_extraction_done collection_id=%s model=%s failure=%s items=%s",
        collection_id,
        outcome.model,
        outcome.failure,
        len(outcome.output.items) if outcome.output else 0,
    )
    if outcome.output is None:
        assert outcome.failure is not None
        _fail(conn, collection_id, outcome.failure, outcome.model)
    else:
        _save(conn, collection_id, outcome)
    return get(conn, collection_id)


def get(conn: Conn, collection_id: uuid.UUID) -> dict[str, object]:
    row = repository.get_extraction(conn, collection_id)
    if row is None:
        raise not_found()
    document = None
    if row["status"] == "PENDING_REVIEW":
        values = {
            "store_name": row["extracted_store_name"],
            "observed_at": row["extracted_observed_at"],
            "promotion_start": row["extracted_promotion_start"],
            "promotion_end": row["extracted_promotion_end"],
        }
        document = {**values, "review_errors": review.document_errors(values)}
    # 후보는 PENDING_REVIEW 전이와 같은 트랜잭션에서만 생기고 T13에서 PENDING_REVIEW는 끝이다.
    # 그래서 첫 조회가 PENDING_REVIEW일 때만 후보를 읽으면 두 SELECT가 다른 시점이어도 섞이지 않는다
    items = (
        [
            {**item, "review_errors": review.item_errors(item)}
            for item in repository.items(conn, collection_id)
        ]
        if row["status"] == "PENDING_REVIEW"
        else []
    )
    return {**row, "document": document, "items": items}
