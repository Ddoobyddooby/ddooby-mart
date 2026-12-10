"""DB 준비 상태 확인. 읽기 전용 트랜잭션에서 `SELECT 1`만 실행한다.

시간 예산 (docs/api/contract.md 6절):
- 호출자는 연결+쿼리 전체를 최대 `READY_BUDGET_SECONDS`(3초)만 기다린다.
  넘으면 확인 작업을 기다리지 않고 바로 `unavailable`을 돌려준다.
- 확인 작업 자체도 끝나게 하는 제한: libpq `connect_timeout` 2초(호스트마다),
  서버 쪽 `statement_timeout` 1초, TCP keepalive(응답 없는 연결 감지).
- 확인 작업은 동시에 하나만 돈다. 앞선 작업이 아직 끝나지 않았으면(=DB가 응답하지 않는 중)
  새 작업을 띄우지 않고 바로 `unavailable`. 멈춘 DB 때문에 스레드·연결이 쌓이지 않게 한다.

psycopg의 취소 처리는 서버에 취소를 요청하며 최대 5초씩 더 기다릴 수 있어서,
취소 대신 별도 daemon 스레드에서 실행하고 호출자 쪽 대기 시간만 자른다.
"""

import logging
import threading
from enum import StrEnum

import psycopg

logger = logging.getLogger(__name__)

READY_BUDGET_SECONDS = 3.0
CONNECT_TIMEOUT_SECONDS = 2  # libpq는 정수 초만 받는다
STATEMENT_TIMEOUT_MS = 1000

_inflight = threading.Lock()


class DatabaseStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"


def _probe(database_url: str) -> DatabaseStatus:
    try:
        with psycopg.connect(
            database_url,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name="ddooby-mart-api-health",
            options=(
                f"-c statement_timeout={STATEMENT_TIMEOUT_MS} -c default_transaction_read_only=on"
            ),
            keepalives=1,
            keepalives_idle=2,
            keepalives_interval=1,
            keepalives_count=2,
        ) as conn:
            conn.read_only = True
            conn.execute("SELECT 1").fetchone()
    except Exception as exc:
        # 연결 문자열(비밀번호 포함)이 메시지에 섞일 수 있으므로 예외 종류만 남긴다.
        # psycopg.Error 밖의 예외도 여기서 잡아야 스레드 기본 훅이 메시지를 출력하지 않는다.
        logger.warning("db_ready_check_failed error_type=%s", type(exc).__name__)
        return DatabaseStatus.UNAVAILABLE
    return DatabaseStatus.OK


def check_database(database_url: str | None, budget: float | None = None) -> DatabaseStatus:
    if not database_url:
        return DatabaseStatus.NOT_CONFIGURED
    if not _inflight.acquire(blocking=False):
        logger.warning("db_ready_check_busy")
        return DatabaseStatus.UNAVAILABLE

    result: list[DatabaseStatus] = []
    done = threading.Event()

    def run() -> None:
        try:
            result.append(_probe(database_url))
        finally:
            _inflight.release()
            done.set()

    threading.Thread(target=run, name="db-ready-check", daemon=True).start()
    limit = READY_BUDGET_SECONDS if budget is None else budget
    if not done.wait(limit) or not result:
        logger.warning("db_ready_check_timeout budget_seconds=%s", limit)
        return DatabaseStatus.UNAVAILABLE
    return result[0]


def wait_until_idle(timeout: float) -> bool:
    """진행 중인 확인 작업이 끝날 때까지 기다린다. 테스트 정리용."""
    if _inflight.acquire(timeout=timeout):
        _inflight.release()
        return True
    return False
