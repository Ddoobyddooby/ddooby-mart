"""DB 준비 상태 확인. 읽기 전용 트랜잭션에서 `SELECT 1`만 실행한다.

시간 예산과 자원 정리 (docs/api/contract.md 6절):
- 호출자는 연결+쿼리 전체를 최대 `READY_BUDGET_SECONDS`(3초)만 기다리고 넘으면 `unavailable`.
- 기한이 되면 호출자가 확인용 연결의 **소켓을 직접 shutdown**한다. 쿼리를 기다리던 작업
  스레드는 곧바로 연결 오류로 끝나 연결을 닫고 확인 슬롯을 돌려준다. 상대(DB)가 TCP를
  열어 둔 채 응답만 멈춰도 자원이 남지 않고, 다음 요청은 새 확인을 시작한다.
- 연결 단계는 libpq `connect_timeout`(2초, 호스트마다)이 끝낸다. 그 안에 기한이 지나면
  연결이 만들어지는 즉시 작업 스레드가 스스로 닫는다.
- 서버 쪽 제한: `statement_timeout` 1초, TCP keepalive.
- 확인 작업은 동시에 하나만 돈다. 앞선 작업이 정리 중이면 새 연결 없이 바로 `unavailable`.

psycopg의 취소 처리(서버에 취소 요청 후 최대 5초씩 대기)는 쓰지 않는다.
"""

import logging
import os
import socket
import threading
from enum import StrEnum

import psycopg

logger = logging.getLogger(__name__)

READY_BUDGET_SECONDS = 3.0
CONNECT_TIMEOUT_SECONDS = 2  # libpq는 정수 초만 받는다
STATEMENT_TIMEOUT_MS = 1000
# 기한에 소켓을 닫은 뒤 작업이 끝나기를 기다리는 시간. 예산 안에 포함한다.
CLEANUP_GRACE_SECONDS = 0.25

_inflight = threading.Lock()


class DatabaseStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"


def _shutdown_socket(conn: psycopg.Connection[tuple[object, ...]]) -> None:
    """다른 스레드가 기다리는 연결의 소켓을 끊는다. 기다리던 쪽은 EOF를 받고 깨어난다."""
    try:
        fd = conn.pgconn.socket
        dup = socket.socket(fileno=os.dup(fd))
    except (OSError, psycopg.Error):
        return
    try:
        dup.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    finally:
        dup.close()


class ReadyProbe:
    """작업 스레드와 호출자가 공유하는 상태. 기한 처리와 연결 등록이 엇갈려도 안전하게."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conn: psycopg.Connection[tuple[object, ...]] | None = None
        self._expired = False
        self.result: DatabaseStatus | None = None
        self.done = threading.Event()

    def attach(self, conn: psycopg.Connection[tuple[object, ...]]) -> bool:
        with self._lock:
            if self._expired:
                return False
            self._conn = conn
            return True

    def detach(self) -> None:
        # 연결을 닫기 전에 호출한다. 닫힌 뒤 재사용될 수 있는 fd를
        # expire()가 건드리지 않게 한다.
        with self._lock:
            self._conn = None

    def expire(self) -> None:
        # shutdown을 잠금 안에서 해서, 작업 스레드가 연결을 닫는 것과 엇갈리지 않게 한다.
        with self._lock:
            self._expired = True
            if self._conn is not None:
                _shutdown_socket(self._conn)

    def run(self, database_url: str) -> None:
        self.result = self._check(database_url)

    def _check(self, database_url: str) -> DatabaseStatus:
        try:
            conn = psycopg.connect(
                database_url,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                application_name="ddooby-mart-api-health",
                options=(
                    f"-c statement_timeout={STATEMENT_TIMEOUT_MS}"
                    " -c default_transaction_read_only=on"
                ),
                keepalives=1,
                keepalives_idle=2,
                keepalives_interval=1,
                keepalives_count=2,
            )
        except Exception as exc:
            return _failed(exc)
        try:
            if not self.attach(conn):
                return DatabaseStatus.UNAVAILABLE  # 기한이 지난 뒤 연결됨: 바로 닫는다
            conn.read_only = True
            conn.execute("SELECT 1").fetchone()
        except Exception as exc:
            return _failed(exc)
        finally:
            self.detach()
            conn.close()
        return DatabaseStatus.OK


def _failed(exc: Exception) -> DatabaseStatus:
    # 연결 문자열(비밀번호 포함)이 메시지에 섞일 수 있으므로 예외 종류만 남긴다.
    # 작업 스레드 안에서 잡아야 스레드 기본 훅이 메시지를 출력하지 않는다.
    logger.warning("db_ready_check_failed error_type=%s", type(exc).__name__)
    return DatabaseStatus.UNAVAILABLE


def _run_and_release(probe: ReadyProbe, database_url: str) -> None:
    try:
        probe.run(database_url)
    finally:
        _inflight.release()
        probe.done.set()


def check_database(database_url: str | None, budget: float | None = None) -> DatabaseStatus:
    if not database_url:
        return DatabaseStatus.NOT_CONFIGURED
    if not _inflight.acquire(blocking=False):
        logger.warning("db_ready_check_busy")
        return DatabaseStatus.UNAVAILABLE

    probe = ReadyProbe()
    started = False
    try:
        threading.Thread(
            target=_run_and_release,
            args=(probe, database_url),
            name="db-ready-check",
            daemon=True,
        ).start()
        started = True
    except Exception as exc:
        logger.warning("db_ready_check_start_failed error_type=%s", type(exc).__name__)
        return DatabaseStatus.UNAVAILABLE
    finally:
        if not started:
            # 스레드가 시작되지 않았으면 잠금을 넘겨받을 쪽이 없다. 여기서 돌려준다.
            _inflight.release()

    limit = READY_BUDGET_SECONDS if budget is None else budget
    wait_seconds = max(limit - CLEANUP_GRACE_SECONDS, 0.0)
    if probe.done.wait(wait_seconds) and probe.result is not None:
        return probe.result

    logger.warning("db_ready_check_timeout budget_seconds=%s", limit)
    probe.expire()
    if not probe.done.wait(CLEANUP_GRACE_SECONDS):
        logger.warning("db_ready_check_cleanup_pending")
    return DatabaseStatus.UNAVAILABLE


def wait_until_idle(timeout: float) -> bool:
    """진행 중인 확인 작업이 끝날 때까지 기다린다. 테스트 정리용."""
    if _inflight.acquire(timeout=timeout):
        _inflight.release()
        return True
    return False
