"""DB 준비 상태 확인. 읽기 전용 트랜잭션에서 `SELECT 1`만 실행한다."""

import logging
from enum import StrEnum

import psycopg

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 2


class DatabaseStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"


def check_database(database_url: str | None) -> DatabaseStatus:
    if not database_url:
        return DatabaseStatus.NOT_CONFIGURED
    try:
        with psycopg.connect(
            database_url,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name="ddooby-mart-api-health",
        ) as conn:
            conn.read_only = True
            conn.execute("SELECT 1").fetchone()
    except psycopg.Error as exc:
        # 연결 문자열(비밀번호 포함)이 섞일 수 있으므로 예외 종류만 남긴다.
        logger.warning("DB 준비 상태 확인 실패: %s", type(exc).__name__)
        return DatabaseStatus.UNAVAILABLE
    return DatabaseStatus.OK
