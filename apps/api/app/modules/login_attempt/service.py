"""로그인 시도 제한 (T05-F, docs/api/contract.md 5.21절).

- 시도를 **먼저 기록**하고 성공하면 지운다(release). 동시에 눌러도 한도를 넘지 못한다
- 잠금은 (목적, IP) 하나뿐이다. 이메일+IP 한도는 IP 한도 안의 부분집합이라 이 잠금이 둘 다
  직렬화한다. 요청마다 잠금 하나만 기다리므로 교착이 없다
- 이메일·IP는 서버 키로 만든 HMAC만 저장하고, 로그에는 목적만 남긴다
"""

import hashlib
import hmac
import math
import uuid
from ipaddress import IPv4Address, IPv6Address

from app.db.connection import Conn
from app.modules.login_attempt.schemas import (
    LoginAttemptAllowed,
    LoginAttemptBlocked,
    LoginAttemptIn,
    Purpose,
)

WINDOW_SECONDS = 15 * 60
EMAIL_IP_LIMIT = 5
IP_LIMIT = 20
KEEP_HOURS = 24
CLEANUP_BATCH = 1000  # 오래 쌓였어도 로그인 요청 하나가 오래 걸리지 않게

_CLEANUP_LOCK = "app.login_attempts:cleanup"


def normalize_email(email: str) -> str:
    """Supabase Auth(Go strings.ToLower)와 같은 글자 단위 소문자.

    Python의 lower()는 'İ'를 두 글자로 바꿔, Auth에는 같은 계정인데 다른 이메일로 세게 된다.
    """
    return "".join(char.lower()[0] for char in email.strip())


def normalize_ip(ip: IPv4Address | IPv6Address | None) -> str:
    """IPv6은 /64로 센다: 한 가입자가 /64 안의 주소를 마음대로 바꿀 수 있다."""
    if ip is None:
        return "unknown"
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped is None:
            return f"{IPv6Address(int(ip) >> 64 << 64)}/64"
        ip = ip.ipv4_mapped
    return str(ip)


def _hash(key: str, kind: str, value: str) -> bytes:
    return hmac.new(key.encode(), f"{kind}:{value}".encode(), hashlib.sha256).digest()


def start(conn: Conn, key: str, body: LoginAttemptIn) -> LoginAttemptAllowed | LoginAttemptBlocked:
    email_hash = _hash(key, "email", normalize_email(body.email))
    ip_hash = _hash(key, "ip", normalize_ip(body.client_ip))
    conn.execute(
        "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"app.login_attempts:{body.purpose}:{ip_hash.hex()}",),
    )
    # 잠금을 얻은 뒤의 새 문장이라 앞선 요청이 커밋한 기록이 보인다(READ COMMITTED)
    wait = _seconds_until_allowed(conn, body.purpose, email_hash, ip_hash)
    if wait is not None:
        return LoginAttemptBlocked(retry_after_seconds=wait)
    row = conn.execute(
        "insert into app.login_attempts (purpose, email_hash, ip_hash) values (%s, %s, %s)"
        " returning id",
        (body.purpose, email_hash, ip_hash),
    ).fetchone()
    assert row is not None
    _delete_old(conn)
    return LoginAttemptAllowed(attempt_id=row["id"])


def _seconds_until_allowed(
    conn: Conn, purpose: Purpose, email_hash: bytes, ip_hash: bytes
) -> int | None:
    rows = conn.execute(
        "select email_hash = %(email)s as same_email,"
        " extract(epoch from created_at + make_interval(secs => %(window)s) - now())::float8"
        " as remaining from app.login_attempts"
        " where purpose = %(purpose)s and ip_hash = %(ip)s"
        " and created_at > now() - make_interval(secs => %(window)s)"
        " order by created_at desc",
        {"email": email_hash, "ip": ip_hash, "purpose": purpose, "window": WINDOW_SECONDS},
    ).fetchall()
    by_ip = [row["remaining"] for row in rows]
    by_email = [row["remaining"] for row in rows if row["same_email"]]
    # 최근 것부터 한도 번째 기록이 창을 벗어나야 다시 할 수 있다
    waits = [
        remaining[limit - 1]
        for remaining, limit in ((by_ip, IP_LIMIT), (by_email, EMAIL_IP_LIMIT))
        if len(remaining) >= limit
    ]
    return max(1, math.ceil(max(waits))) if waits else None


def _delete_old(conn: Conn) -> None:
    # 정리는 한 번에 하나만. 잠금을 못 얻으면 기다리지 않고 다음 시도에 맡긴다(교착 방지)
    conn.execute(
        "delete from app.login_attempts where id in ("
        " select id from app.login_attempts"
        " where created_at < now() - make_interval(hours => %s)"
        " order by created_at limit %s)"
        " and (select pg_try_advisory_xact_lock(hashtextextended(%s, 0)))",
        (KEEP_HOURS, CLEANUP_BATCH, _CLEANUP_LOCK),
    )


def release(conn: Conn, attempt_id: uuid.UUID) -> None:
    conn.execute("delete from app.login_attempts where id = %s", (attempt_id,))
