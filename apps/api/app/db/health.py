"""DB 준비 상태 확인. 읽기 전용 트랜잭션에서 `SELECT 1`만 실행한다.

시간 예산 (docs/api/contract.md 6절, 2026-12-10 사용자 결정으로 단순화):
- 호출자는 최대 `READY_BUDGET_SECONDS`(3초)만 기다리고, 넘으면 `unavailable`을 돌려준다.
  확인 작업 스레드는 기다리지 않고, 강제로 끊지도 않는다.
- 확인 작업은 동시에 하나만 돈다(single-flight). 앞선 작업이 남아 있으면 새 연결 없이 바로
  `unavailable`. 잠금은 스레드 시작 실패를 포함한 모든 경로에서 finally로 돌려준다.
- 작업 자체를 끝내는 제한은 DB 연결 옵션에만 맡긴다: `connect_timeout` 2초(호스트마다),
  서버 `statement_timeout` 1초, TCP keepalive, `tcp_user_timeout` 3초(Linux에서만 효과).
- 소켓·fd를 직접 다루지 않는다. 같은 프로세스의 다른 연결에 영향을 줄 수 있어서다(재리뷰 2).

남는 위험(2026-12-10 사용자 수용): TCP는 살아 있고 PostgreSQL만 응답하지 않으면 확인 작업
1개가 DB 또는 OS가 연결을 끊을 때까지 남고, 그동안 readiness는 503이다.
강제 정리 기한은 T10 timeout 정책에서 다시 본다.
"""

import logging
import threading
from enum import StrEnum

import psycopg

logger = logging.getLogger(__name__)

READY_BUDGET_SECONDS = 3.0
CONNECT_TIMEOUT_SECONDS = 2  # libpq는 정수 초만 받는다
STATEMENT_TIMEOUT_MS = 1000
# Linux TCP_USER_TIMEOUT: 보낸 데이터가 이 시간 동안 확인 응답(ACK)을 못 받으면 연결을 끊는다.
# 지원하지 않는 플랫폼(macOS·Windows)에서는 libpq가 무시한다.
TCP_USER_TIMEOUT_MS = 3000

_inflight = threading.Lock()


class DatabaseStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"


def probe_database(database_url: str) -> DatabaseStatus:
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
            tcp_user_timeout=TCP_USER_TIMEOUT_MS,
        ) as conn:
            conn.read_only = True
            conn.execute("SELECT 1").fetchone()
    except Exception as exc:
        # 연결 문자열(비밀번호 포함)이 메시지에 섞일 수 있으므로 예외 종류만 남긴다.
        # 작업 스레드 안에서 잡아야 스레드 기본 훅이 메시지를 출력하지 않는다.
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
    handed_off = False  # True면 잠금 해제는 작업 스레드의 finally가 맡는다

    def run() -> None:
        try:
            result.append(probe_database(database_url))
        finally:
            _inflight.release()
            done.set()

    try:
        threading.Thread(target=run, name="db-ready-check", daemon=True).start()
        handed_off = True
    except Exception as exc:
        logger.warning("db_ready_check_start_failed error_type=%s", type(exc).__name__)
        return DatabaseStatus.UNAVAILABLE
    finally:
        if not handed_off:
            _inflight.release()

    limit = READY_BUDGET_SECONDS if budget is None else budget
    if done.wait(limit) and result:
        return result[0]
    logger.warning("db_ready_check_timeout budget_seconds=%s", limit)
    return DatabaseStatus.UNAVAILABLE


def wait_until_idle(timeout: float) -> bool:
    """진행 중인 확인 작업이 끝날 때까지 기다린다. 테스트 정리용."""
    if _inflight.acquire(timeout=timeout):
        _inflight.release()
        return True
    return False
