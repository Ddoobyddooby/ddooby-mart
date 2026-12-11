"""첫 관리자(및 추가 관리자) 생성. 서버 전용 — API 프로세스는 이 코드를 부르지 않는다.

    pnpm admin:create --email admin@example.com --display-name "관리자"

1. Supabase Admin API(`SUPABASE_SECRET_KEY`)로 이메일 확인된 Auth 사용자를 만든다
2. 소유자 연결(`ADMIN_SETUP_DATABASE_URL`)로 `app.admin_users`에 행을 넣는다.
   API 실행 역할(app_api)은 이 표에 쓰기 권한이 없다
3. 2가 실패하면 1에서 만든 Auth 사용자를 지운다

비밀번호는 인자로 받지 않는다. 터미널이면 두 번 입력(화면에 표시 안 함), 아니면 표준 입력 첫 줄
(`--password-stdin`). 비밀번호·키·연결 문자열은 출력·로그에 남기지 않는다.
"""

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

import psycopg
from pydantic import SecretStr

from app.core.config import get_settings

MIN_PASSWORD_LENGTH = 12  # supabase/config.jsonc auth.minimum_password_length와 같게 둔다
HTTP_TIMEOUT_SECONDS = 10


class AdminSetupError(Exception):
    """사용자에게 보여 줄 수 있는 실패. 비밀 값을 담지 않는다."""


@dataclass(frozen=True)
class AdminSetupConfig:
    supabase_url: str
    secret_key: SecretStr
    database_url: SecretStr


HttpCall = Callable[[str, str, SecretStr, dict[str, Any] | None], tuple[int, Any]]


def http_call(
    method: str, url: str, key: SecretStr, body: dict[str, Any] | None
) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    secret = key.get_secret_value()
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "apikey": secret,
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            status: int = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except urllib.error.URLError:
        raise AdminSetupError("Supabase Auth에 연결할 수 없습니다") from None
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def load_config() -> AdminSetupConfig:
    settings = get_settings()
    missing = [
        name
        for name, value in [
            ("SUPABASE_URL", settings.supabase_url),
            ("SUPABASE_SECRET_KEY", settings.supabase_secret_key),
            ("ADMIN_SETUP_DATABASE_URL", settings.admin_setup_database_url),
        ]
        if not value
    ]
    if missing:
        raise AdminSetupError(f"apps/api/.env에 값이 없습니다: {', '.join(missing)}")
    assert settings.supabase_url and settings.supabase_secret_key
    assert settings.admin_setup_database_url
    return AdminSetupConfig(
        settings.supabase_url, settings.supabase_secret_key, settings.admin_setup_database_url
    )


def validate(email: str, password: str, display_name: str) -> None:
    if "@" not in email or len(email) > 254:
        raise AdminSetupError("이메일 형식이 올바르지 않습니다")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AdminSetupError(f"비밀번호는 {MIN_PASSWORD_LENGTH}자 이상이어야 합니다")
    if not 1 <= len(display_name.strip()) <= 100:
        raise AdminSetupError("표시 이름은 1~100자여야 합니다")


def create_admin(
    config: AdminSetupConfig,
    email: str,
    password: str,
    display_name: str,
    call: HttpCall = http_call,
) -> uuid.UUID:
    validate(email, password, display_name)
    base = f"{config.supabase_url.rstrip('/')}/auth/v1/admin/users"
    status, body = call(
        "POST",
        base,
        config.secret_key,
        {"email": email, "password": password, "email_confirm": True},
    )
    if status not in (200, 201) or not isinstance(body, dict) or "id" not in body:
        code = cast(dict[str, object], body).get("error_code") if isinstance(body, dict) else None
        if code == "email_exists":
            raise AdminSetupError("이미 등록된 이메일입니다")
        raise AdminSetupError(f"Auth 사용자 생성 실패 (HTTP {status}, {code or '-'})")
    user_id = uuid.UUID(str(cast(dict[str, object], body)["id"]))
    try:
        with psycopg.connect(config.database_url.get_secret_value(), connect_timeout=5) as conn:
            conn.execute(
                "insert into app.admin_users (user_id, display_name) values (%s, %s)",
                (user_id, display_name.strip()),
            )
    except psycopg.Error as exc:
        failure = f"admin_users 추가 실패({type(exc).__name__})"
        if delete_auth_user(base, user_id, config.secret_key, call):
            raise AdminSetupError(f"{failure}. 만든 Auth 사용자는 지웠습니다") from None
        # 리뷰 S3-4: 삭제를 확인하지 못하면 남은 사용자를 알린다(비밀번호·키는 출력하지 않는다).
        raise AdminSetupError(
            f"{failure}. Auth 사용자 삭제도 실패해 user_id={user_id} 가 남아 있습니다. "
            "Studio(Authentication > Users)에서 지우거나 "
            f"DELETE {base}/{user_id} 를 서버 전용 키로 호출해 정리하세요"
        ) from None
    return user_id


def delete_auth_user(base: str, user_id: uuid.UUID, key: SecretStr, call: HttpCall) -> bool:
    try:
        status, _ = call("DELETE", f"{base}/{user_id}", key, None)
    except AdminSetupError:
        return False
    return 200 <= status < 300


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("비밀번호: ")
    if getpass.getpass("비밀번호 확인: ") != first:
        raise AdminSetupError("두 비밀번호가 다릅니다")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="관리자 계정 생성(서버 전용)")
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument(
        "--password-stdin", action="store_true", help="표준 입력 첫 줄을 비밀번호로 읽는다"
    )
    args = parser.parse_args(argv)
    try:
        config = load_config()
        password = read_password(args.password_stdin)
        user_id = create_admin(config, args.email, password, args.display_name, call=http_call)
    except AdminSetupError as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1
    print(f"관리자 생성 완료 user_id={user_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
