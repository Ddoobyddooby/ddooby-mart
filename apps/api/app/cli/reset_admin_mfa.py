"""관리자 2단계 인증 초기화(T05-F). 서버 전용 — API 프로세스는 이 코드를 부르지 않는다.

    pnpm admin:reset-mfa --email admin@example.com

관리자 한 명의 인증 앱을 모두 지우고 그 계정의 세션을 끝낸다. 다음 로그인에서 새로 등록한다.

소유자 연결(`ADMIN_SETUP_DATABASE_URL`)로 `auth.mfa_factors`·`auth.sessions`를 **한 트랜잭션**에서
지운다. Supabase Admin API에는 사용자 id로 세션을 끝내는 호출이 없고, 인증 앱을 하나씩 지우는
호출만으로는 세션이 `aal1`로 계속 갱신된다(2026-12-26 실측). 한 트랜잭션이라 일부만 지워진 상태가
남지 않는다. 이메일·연결 문자열은 출력하지 않는다.
"""

import argparse
import sys
import uuid
from dataclasses import dataclass

import psycopg
from pydantic import SecretStr

from app.cli.create_admin import AdminSetupError
from app.core.config import get_settings

STATEMENT_TIMEOUT_MS = 10_000


@dataclass(frozen=True)
class ResetResult:
    user_id: uuid.UUID
    factors: int
    sessions: int


def reset_mfa(database_url: SecretStr, email: str) -> ResetResult:
    try:
        with psycopg.connect(
            database_url.get_secret_value(),
            connect_timeout=5,
            options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
        ) as conn:
            # RLS가 행을 가리면 "지울 것 없음"으로 보이지 않고 오류가 나게 한다
            conn.execute("set local row_security = off")
            # 사용자 행을 잠가 초기화 중 새 세션·인증 앱이 끼어들지 못하게 한다(FK 검사가 기다린다)
            rows = conn.execute(
                "select u.id from auth.users u join app.admin_users a on a.user_id = u.id"
                " where lower(u.email) = lower(%s) for update of u",
                (email.strip(),),
            ).fetchall()
            if len(rows) != 1:
                raise AdminSetupError("그 이메일의 관리자를 한 명으로 찾지 못했습니다")
            user_id: uuid.UUID = rows[0][0]
            sessions = conn.execute(
                "delete from auth.sessions where user_id = %s", (user_id,)
            ).rowcount
            factors = conn.execute(
                "delete from auth.mfa_factors where user_id = %s", (user_id,)
            ).rowcount
            left = conn.execute(
                "select (select count(*) from auth.sessions where user_id = %(id)s)"
                " + (select count(*) from auth.mfa_factors where user_id = %(id)s)",
                {"id": user_id},
            ).fetchone()
            if left != (0,):
                raise AdminSetupError("인증 앱이나 세션이 남아 되돌렸습니다. 바뀐 것은 없습니다")
    except psycopg.Error as exc:
        raise AdminSetupError(
            f"초기화를 확인하지 못했습니다({type(exc).__name__}). 완료로 보지 말고 다시 실행하세요"
        ) from None
    return ResetResult(user_id, factors, sessions)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="관리자 2단계 인증 초기화(서버 전용)")
    parser.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    try:
        url = get_settings().admin_setup_database_url
        if url is None:
            raise AdminSetupError("apps/api/.env에 값이 없습니다: ADMIN_SETUP_DATABASE_URL")
        result = reset_mfa(url, args.email)
    except AdminSetupError as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1
    print(
        f"초기화 완료 user_id={result.user_id} 지운 인증 앱 {result.factors}개,"
        f" 끝낸 세션 {result.sessions}개\n"
        "이미 발급된 access token은 최대 15분 유효합니다."
        " 즉시 막으려면 admin_users.active를 false로 바꾸세요."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
