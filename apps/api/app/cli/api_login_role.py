"""API 로그인 역할(app_api 부여)을 만드는 SQL을 출력한다.

비대화형 환경(CI·Preview)용 (T05 리뷰 S3-6).

    pnpm -s api:role-sql --role ddooby_api \\
      | docker exec -i supabase_db_ddooby-mart psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q

- 비밀번호는 인자·환경변수로 받지 않는다. 터미널이면 두 번 입력(화면 표시 안 함), 아니면
  `--password-stdin`으로 표준 입력 첫 줄(예: `< 비밀 파일`)
- 출력 SQL에는 평문이 아니라 SCRAM-SHA-256 검증값만 들어간다. psql 기록·서버 문장 로그·셸 기록에
  평문 비밀번호가 남지 않는다(PostgreSQL은 검증값 형식의 문자열을 그대로 저장한다)
- 역할이 이미 있으면 비밀번호만 바꾼다. 여러 번 실행해도 된다
"""

import argparse
import base64
import getpass
import hashlib
import hmac
import re
import secrets
import sys

from app.db.schema import API_GROUP_ROLE

SCRAM_ITERATIONS = 4096
MIN_PASSWORD_LENGTH = 16
_ROLE_RE = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_PRINTABLE_ASCII = re.compile(r"[\x21-\x7e]+")


class RoleSetupError(Exception):
    pass


def scram_sha256_verifier(password: str, salt: bytes | None = None) -> str:
    """PostgreSQL `pg_authid.rolpassword` 형식의 SCRAM-SHA-256 검증값.

    SASLprep을 피하려고 비밀번호는 공백 없는 출력 가능 ASCII로 제한한다
    (그 범위에서 SASLprep은 입력을 바꾸지 않는다).
    """
    if not _PRINTABLE_ASCII.fullmatch(password):
        raise RoleSetupError("비밀번호는 공백 없는 ASCII 문자만 쓴다")
    salt = salt or secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, SCRAM_ITERATIONS)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def b64(data: bytes) -> str:
        return base64.b64encode(data).decode()

    return f"SCRAM-SHA-256${SCRAM_ITERATIONS}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def role_sql(role: str, password: str) -> str:
    if not _ROLE_RE.fullmatch(role) or role in {"postgres", API_GROUP_ROLE}:
        raise RoleSetupError("역할 이름은 소문자·숫자·밑줄(postgres·app_api 제외)")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise RoleSetupError(f"비밀번호는 {MIN_PASSWORD_LENGTH}자 이상")
    verifier = scram_sha256_verifier(password)
    return (
        "do $$ begin\n"
        f"  if not exists (select from pg_roles where rolname = '{role}') then\n"
        f"    create role {role} login inherit;\n"
        # 이미 있는 역할의 위험 속성은 superuser만 바꿀 수 있어 검사만 한다(T04 migration과 같음)
        f"  elsif exists (select from pg_roles where rolname = '{role}'\n"
        "      and (rolsuper or rolbypassrls\n"
        "      or rolcreaterole or rolcreatedb or rolreplication)) then\n"
        f"    raise exception 'role {role} has unsafe attributes';\n"
        "  end if;\n"
        "end $$;\n"
        f"grant {API_GROUP_ROLE} to {role};\n"
        f"alter role {role} password '{verifier}';\n"
    )


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("API 역할 비밀번호: ")
    if getpass.getpass("비밀번호 확인: ") != first:
        raise RoleSetupError("두 비밀번호가 다르다")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="API 로그인 역할 생성 SQL 출력")
    parser.add_argument("--role", required=True)
    parser.add_argument("--password-stdin", action="store_true")
    args = parser.parse_args(argv)
    try:
        sys.stdout.write(role_sql(args.role, read_password(args.password_stdin)))
    except RoleSetupError as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
