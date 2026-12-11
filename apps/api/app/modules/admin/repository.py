"""관리자 조회. API 실행 역할(DATABASE_URL, app_api 부여)로 `app.admin_users`를 읽기만 한다.

쓰기(관리자 추가·비활성화)는 이 경로에 없다.
첫 관리자는 `app.cli.create_admin`(소유자 연결)으로 만든다.
연결은 요청마다 새로 연다(연결 풀은 아직 없음, docs/DEVELOPMENT.md 미확인 항목).
"""

import logging
import uuid
from dataclasses import dataclass

import psycopg

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 2
STATEMENT_TIMEOUT_MS = 2000


class AdminLookupUnavailableError(Exception):
    """DB에 닿지 못했다 → 503. 메시지에 연결 정보를 담지 않는다."""


@dataclass(frozen=True)
class AdminUser:
    user_id: uuid.UUID
    display_name: str | None


def find_active_admin(database_url: str, user_id: uuid.UUID) -> AdminUser | None:
    try:
        with psycopg.connect(
            database_url,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name="ddooby-mart-api",
            options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
        ) as conn:
            conn.read_only = True
            row = conn.execute(
                "select display_name from app.admin_users where user_id = %s and active",
                (user_id,),
            ).fetchone()
    except psycopg.Error as exc:
        # 연결 문자열이 메시지에 섞일 수 있어 예외 종류만 남긴다.
        logger.warning("admin_lookup_failed error_type=%s", type(exc).__name__)
        raise AdminLookupUnavailableError from None
    if row is None:
        return None
    # display_name은 NULL 허용(T04). 응답도 null 그대로(2026-12-11 claude-main 결정).
    return AdminUser(user_id=user_id, display_name=str(row[0]) if row[0] is not None else None)
