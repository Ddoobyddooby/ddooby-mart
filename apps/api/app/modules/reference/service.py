"""참고 시세 수집·조회 (T18, docs/api/contract.md 5.11절).

수집 순서(외부 호출 중에는 DB 연결을 쥐지 않는다 — contract 5.8.5와 같은 원칙):
1. 설정·요청을 먼저 검사한다. 꺼짐·키 없음·미지원이면 **상태를 바꾸기 전에** 503(외부 호출 0회)
2. 한 트랜잭션: 오래 남은 RUNNING 만료 → RUNNING 기록 삽입. 같은 출처가 이미 수집 중이면 409
3. **연결을 닫고** 외부 호출 1회(재시도 없음)
4. 새 연결·한 트랜잭션: 품목·가격 upsert + 기록을 SUCCEEDED로. 어느 한 행이라도 저장하지 못하면 전체
   롤백하고 기록만 FAILED(save_failed)로 남긴다 — 반쯤 적용된 수집은 보이지 않는다
5. 외부 실패(시간 초과·인증·형식 오류·빈 응답 등)는 저장값을 건드리지 않고 기록만 FAILED로 남긴다.
   마지막으로 성공한 기준일의 값이 그대로 조회된다
HTTP 응답은 수집이 실패해도 200이고 본문의 `status`·`error_code`가 결과다(관리자 화면이 사유를
본다).
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

import psycopg

from app.core.cursor import decode_cursor
from app.core.errors import DEFAULT_MESSAGES, AppError, ErrorDetail
from app.core.listing import page
from app.db.connection import Conn, Connector, Row
from app.db.integrity import transient_errors
from app.modules.admin.actor import admin_id
from app.modules.admin.repository import AdminUser
from app.modules.reference import repository
from app.modules.reference.provider import (
    ATTRIBUTION,
    FetchParams,
    Observation,
    ReferenceFailure,
    ReferenceSource,
    Source,
    kst_today,
)
from app.modules.reference.schemas import SyncRequest

logger = logging.getLogger(__name__)

LOG_CURSOR = "reference-sync-logs"
ITEM_CURSOR = "reference-items"
PRICE_CURSOR = "reference-prices"
SOURCES: dict[str, Source] = {"kamis": "KAMIS", "kca": "KCA"}
RUNNING_INDEX = "source_sync_logs_one_running"


class Superseded(Exception):
    """저장하려는 수집 기록이 더는 RUNNING이 아니다(10분 만료로 FAILED expired가 됨)."""


@dataclass(frozen=True)
class Registry:
    """설정에서 만든 출처 목록. `origin`은 이 서버가 읽고 쓰는 자료의 종류(live·mock)."""

    origin: str
    sources: dict[Source, ReferenceSource]


def unavailable() -> AppError:
    return AppError(503, "REFERENCE_UNAVAILABLE", DEFAULT_MESSAGES[503])


def _invalid(field: str, message: str, kind: str) -> AppError:
    detail = ErrorDetail(loc=["body", field], message=message, type=kind)
    return AppError(422, "VALIDATION_ERROR", DEFAULT_MESSAGES[422], [detail])


def check_params(source: Source, body: SyncRequest) -> FetchParams:
    """출처별 요청 검사. KAMIS는 파라미터가 없다. KCA는 금요일 조사일 + 업체·상품 중 하나."""
    if source == "KAMIS":
        for name in ("inspect_day", "entp_id", "good_id"):
            if getattr(body, name) is not None:
                raise _invalid(name, "KAMIS 수집에서는 쓰지 않는 값입니다.", "unsupported")
        return FetchParams()
    if body.inspect_day is None:
        raise _invalid("inspect_day", "조사일(금요일)이 필요합니다.", "missing")
    if body.inspect_day.weekday() != 4:
        raise _invalid("inspect_day", "조사일은 금요일이어야 합니다.", "not_friday")
    if body.inspect_day > kst_today():
        raise _invalid("inspect_day", "오늘(KST) 이후 날짜는 쓸 수 없습니다.", "future")
    if body.entp_id is None and body.good_id is None:
        raise _invalid("entp_id", "업체 ID와 상품 ID 중 하나가 필요합니다.", "missing")
    return FetchParams(body.inspect_day, body.entp_id, body.good_id)


def _start(connect: Connector, admin: AdminUser, source: Source, origin: str) -> uuid.UUID:
    with connect() as conn, transient_errors():
        try:
            with conn.transaction():
                repository.expire_stale(conn, source, origin)
                return repository.insert_log(conn, source, origin, admin_id(conn, admin))
        except psycopg.errors.UniqueViolation as exc:
            if exc.diag.constraint_name != RUNNING_INDEX:
                raise
            detail = ErrorDetail(
                loc=["path", "source"],
                message="같은 출처의 수집이 진행 중입니다.",
                type="sync_in_progress",
            )
            raise AppError(409, "CONFLICT", DEFAULT_MESSAGES[409], [detail]) from None


def _fail(connect: Connector, log_id: uuid.UUID, code: str) -> None:
    with connect() as conn, conn.transaction():
        repository.finish_failed(conn, log_id, code)


def _save(
    connect: Connector, source: Source, origin: str, log_id: uuid.UUID, found: list[Observation]
) -> None:
    """품목·가격 upsert와 SUCCEEDED 기록을 한 트랜잭션에. 순서를 고정해 교착을 피한다."""
    ordered = sorted(found, key=lambda o: (o.item_key, o.scope_code, o.observed_on))
    inserted = updated = 0
    with connect() as conn, conn.transaction():
        item_ids: dict[str, uuid.UUID] = {}
        for obs in ordered:
            if obs.item_key not in item_ids:
                item_ids[obs.item_key] = repository.upsert_item(conn, source, origin, obs)
            outcome = repository.upsert_price(
                conn, item_ids[obs.item_key], source, origin, obs, log_id
            )
            inserted += outcome == "inserted"
            updated += outcome == "updated"
        # 기록을 SUCCEEDED로 바꾸지 못하면(이미 만료) 이 트랜잭션의 upsert를 모두 롤백한다.
        # 늦게 끝난 수집이 값을 덮지 못하게 하고, 만료 판정(FAILED expired)은 그대로 둔다
        if not repository.finish_ok(
            conn, log_id, max(o.observed_on for o in ordered), len(ordered), inserted, updated
        ):
            raise Superseded


def sync(
    connect: Connector,
    registry: Registry,
    admin: AdminUser,
    source: Source,
    body: SyncRequest,
) -> Row:
    params = check_params(source, body)
    adapter = registry.sources.get(source)
    if adapter is None:
        logger.warning("reference_unavailable source=%s", source)
        raise unavailable()
    log_id = _start(connect, admin, source, registry.origin)
    failure: str | None = None
    found: list[Observation] = []
    try:
        found = adapter.fetch(params)
    except ReferenceFailure as exc:
        failure = exc.code
    except Exception as exc:  # 어댑터 버그가 RUNNING을 남기지 않게. 메시지·URL은 남기지 않는다
        logger.error("reference_fetch_crashed source=%s error_type=%s", source, type(exc).__name__)
        failure = "upstream_error"
    if failure is None:
        try:
            _save(connect, source, registry.origin, log_id, found)
        except Superseded:
            logger.warning("reference_sync_superseded source=%s", source)
        except AppError:
            raise  # DB 연결 불가 등: RUNNING이 남으면 10분 뒤 만료된다
        except psycopg.Error as exc:
            logger.error(
                "reference_save_failed source=%s error_type=%s", source, type(exc).__name__
            )
            failure = "save_failed"
    if failure is not None:
        _fail(connect, log_id, failure)
    with connect() as conn:
        row = repository.get_log(conn, log_id)
    assert row is not None
    return row


LOG_FIELDS = (
    "id",
    "source",
    "origin",
    "status",
    "observed_on",
    "item_count",
    "inserted_count",
    "updated_count",
    "unchanged_count",
    "error_code",
    "requested_by_name",
    "started_at",
    "finished_at",
)


def status(conn: Conn, registry: Registry) -> list[dict[str, object]]:
    """KAMIS·KCA 각각의 수집 가능 여부·마지막 성공·마지막 시도(5.15). 지금 origin 기록만 본다."""
    found: dict[str, dict[str, object]] = {
        source: {
            "source": source,
            "attribution": ATTRIBUTION[source],
            "enabled": source in registry.sources,
            "last_success": None,
            "last_attempt": None,
        }
        for source in ("KAMIS", "KCA")
    }
    for row in repository.latest_logs(conn, registry.origin):
        if row["id"] is None:
            continue
        log = {name: row[name] for name in LOG_FIELDS}
        entry = found[row["picked_source"]]
        if row["id"] == row["attempt_id"]:
            entry["last_attempt"] = log
        if row["id"] == row["success_id"]:
            entry["last_success"] = log
    return list(found.values())


def list_logs(
    conn: Conn, source: Source | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        at, log_id = decode_cursor(cursor, LOG_CURSOR, ["timestamp", "uuid"])
        assert isinstance(at, datetime) and isinstance(log_id, uuid.UUID)
        after = (at, log_id)
    rows = repository.list_logs(conn, source, after, limit + 1)
    return page(rows, limit, LOG_CURSOR, lambda r: [r["started_at"], r["id"]])


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_items(
    conn: Conn, origin: str, source: Source | None, q: str | None, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    after = None
    if cursor:
        at, item_id = decode_cursor(cursor, ITEM_CURSOR, ["timestamp", "uuid"])
        assert isinstance(at, datetime) and isinstance(item_id, uuid.UUID)
        after = (at, item_id)
    text = q.strip() if q and q.strip() else None
    rows = repository.list_items(
        conn, origin, source, _like(text) if text else None, after, limit + 1
    )
    rows, next_cursor = page(rows, limit, ITEM_CURSOR, lambda r: [r["created_at"], r["id"]])
    return [dict(r, attribution=ATTRIBUTION[r["source"]]) for r in rows], next_cursor


def list_prices(
    conn: Conn, origin: str, item_id: uuid.UUID, cursor: str | None, limit: int
) -> tuple[list[Row], str | None]:
    if not repository.item_exists(conn, item_id, origin):
        raise AppError(404, "NOT_FOUND", DEFAULT_MESSAGES[404])
    after = None
    if cursor:
        on, scope, price_id = decode_cursor(cursor, PRICE_CURSOR, ["str", "str", "uuid"])
        assert isinstance(on, str) and isinstance(scope, str) and isinstance(price_id, uuid.UUID)
        try:
            after = (datetime.fromisoformat(on).date(), scope, price_id)
        except ValueError:
            from app.core.cursor import invalid_cursor

            raise invalid_cursor() from None
    rows = repository.list_prices(conn, item_id, after, limit + 1)
    rows, next_cursor = page(
        rows,
        limit,
        PRICE_CURSOR,
        lambda r: [r["observed_on"].isoformat(), r["scope_code"], r["id"]],
    )
    return [dict(r, attribution=ATTRIBUTION[r["source"]]) for r in rows], next_cursor
