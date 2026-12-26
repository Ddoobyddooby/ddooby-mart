"""Supabase Auth access token(JWT) 검증 (T05, PLAN 3.3절, docs/api/contract.md 5절).

- 서명 키는 Supabase의 JWKS(`{SUPABASE_URL}/auth/v1/.well-known/jwks.json`)에서 받아 캐시한다.
- 비대칭 알고리즘(`ALLOWED_ALGORITHMS`)만 받는다. `none`·HS256 등 대칭 알고리즘은 헤더만 보고
  거부한다. 공개 키를 HMAC 비밀로 쓰는 알고리즘 혼동도 여기서 막힌다. 헤더의 `alg`가 키의 `alg`와
  다르면 거부한다.
- 필수 claim: `exp`·`iat`·`sub`(UUID)·`iss`·`aud`. `nbf`가 있으면 검사한다. 시계 오차는
  `LEEWAY_SECONDS`만 허용한다.
- 실패 이유는 응답에 쓰지 않는다. 로그에는 분류(`reason`)만 남기고 토큰·claim 값은 남기지 않는다.

JWKS 캐시:
- `JWKS_TTL_SECONDS` 동안 다시 받지 않는다. 만료 후 갱신이 실패하면 이미 받은 키를 계속 쓰되
  (Auth 일시 장애로 관리자 전체가 막히지 않게), 마지막 성공 뒤 `JWKS_MAX_STALE_SECONDS`가 지나면 503
  (리뷰 S3-3: 폐기된 키를 JWKS에 닿지 못하는 동안 무기한 받지 않게). 처음 받기부터 실패해도 503.
- 모르는 `kid`는 키 회전일 수 있으므로 즉시 다시 받는다. 단 `JWKS_MIN_REFETCH_SECONDS`에 한 번만
  (임의 `kid`를 보내 JWKS 조회를 반복시키는 요청을 막는다). 다시 받아도 없으면 401.
  알려진 동작: 임의 `kid` 요청이 방금 재조회를 써 버리면, 실제 키 회전 직후의 새 `kid` 토큰이 최대
  `JWKS_MIN_REFETCH_SECONDS`(30초) 동안 401이 될 수 있다(재로그인·재시도로 회복).
"""

import json
import logging
import re
import threading
import time
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, cast

import jwt
from jwt import PyJWK

logger = logging.getLogger(__name__)

ALLOWED_ALGORITHMS = frozenset({"ES256", "RS256"})
REQUIRED_CLAIMS = ["exp", "iat", "sub", "iss", "aud"]
LEEWAY_SECONDS = 30
JWKS_TTL_SECONDS = 600.0
JWKS_MIN_REFETCH_SECONDS = 30.0
# 갱신 실패 시 오래된 키를 쓰는 상한.
# access token 수명(config.jsonc auth.jwt_expiry = 900초, T05-F)과 같게 둔다.
# 그보다 오래 쓰면 얻는 것(장애 중 이미 발급된 토큰 통과)은 거의 없고 폐기 키 수용 위험만 늘어난다.
JWKS_MAX_STALE_SECONDS = 900.0
JWKS_FETCH_TIMEOUT_SECONDS = 3.0
JWKS_MAX_BYTES = 64 * 1024
MAX_TOKEN_LENGTH = 8 * 1024

_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class InvalidTokenError(Exception):
    """토큰이 없거나 검증에 실패했다 → 401. `reason`은 로그용 분류이며 응답에 쓰지 않는다."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AuthUnavailableError(Exception):
    """서명 키를 받을 수 없거나 인증 설정이 없다 → 503(토큰 잘못이 아니므로 401로 바꾸지 않는다)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    mfa: bool  # 2단계 인증까지 마친 세션(`aal` claim이 문자열 aal2, T05-F)


Fetcher = Callable[[str], bytes]
Clock = Callable[[], float]


def fetch_jwks(url: str) -> bytes:
    if not url.startswith(("http://", "https://")):
        raise AuthUnavailableError("jwks_url_scheme")
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=JWKS_FETCH_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise AuthUnavailableError("jwks_status")
        body: bytes = response.read(JWKS_MAX_BYTES + 1)
    if len(body) > JWKS_MAX_BYTES:
        raise AuthUnavailableError("jwks_too_large")
    return body


def parse_jwks(body: bytes) -> dict[str, PyJWK]:
    """서명용 비대칭 키만 `kid`별로 고른다. 쓸 수 없는 키는 건너뛴다."""
    data: object = json.loads(body)
    raw_keys = cast(dict[str, object], data).get("keys") if isinstance(data, dict) else None
    if not isinstance(raw_keys, list):
        raise ValueError("jwks has no keys")
    keys: dict[str, PyJWK] = {}
    for raw in cast(list[object], raw_keys):
        if not isinstance(raw, dict):
            continue
        jwk = cast(dict[str, object], raw)
        kid = jwk.get("kid")
        alg = jwk.get("alg")
        if not isinstance(kid, str) or alg not in ALLOWED_ALGORITHMS:
            continue
        if jwk.get("use", "sig") != "sig":
            continue
        try:
            keys[kid] = PyJWK(dict(jwk))
        except jwt.PyJWTError:
            continue
    return keys


class JWKSCache:
    def __init__(
        self,
        url: str,
        fetcher: Fetcher = fetch_jwks,
        clock: Clock = time.monotonic,
        ttl: float = JWKS_TTL_SECONDS,
        min_refetch: float = JWKS_MIN_REFETCH_SECONDS,
        max_stale: float = JWKS_MAX_STALE_SECONDS,
    ) -> None:
        self._max_stale = max_stale
        self._url = url
        self._fetcher = fetcher
        self._clock = clock
        self._ttl = ttl
        self._min_refetch = min_refetch
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._lock = threading.Lock()

    def _refresh(self, now: float) -> bool:
        self._attempted_at = now
        try:
            keys = parse_jwks(self._fetcher(self._url))
        except Exception as exc:
            logger.warning("jwks_fetch_failed error_type=%s", type(exc).__name__)
            return False
        self._keys = keys
        self._fetched_at = now
        return True

    def _may_refetch(self, now: float) -> bool:
        return self._attempted_at is None or now - self._attempted_at >= self._min_refetch

    def get(self, kid: str) -> PyJWK:
        with self._lock:
            now = self._clock()
            expired = self._fetched_at is None or now - self._fetched_at >= self._ttl
            if kid in self._keys and not expired:
                return self._keys[kid]
            if kid in self._keys:
                # 만료된 캐시: 다시 받아 보되, 실패하면 상한 안에서만 갖고 있던 키를 쓴다.
                if self._may_refetch(now):
                    self._refresh(now)
                assert self._fetched_at is not None
                if now - self._fetched_at >= self._max_stale:
                    raise AuthUnavailableError("jwks_stale")
                if kid in self._keys:
                    return self._keys[kid]
                raise InvalidTokenError("unknown_kid")
            # 모르는 kid: 키 회전일 수 있다.
            if self._may_refetch(now):
                if not self._refresh(now) and self._fetched_at is None:
                    raise AuthUnavailableError("jwks_unavailable")
            elif self._fetched_at is None:
                raise AuthUnavailableError("jwks_unavailable")
            if kid in self._keys:
                return self._keys[kid]
            raise InvalidTokenError("unknown_kid")


def jwks_url(supabase_url: str) -> str:
    return f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"


@lru_cache(maxsize=4)
def get_jwks_cache(url: str) -> JWKSCache:
    return JWKSCache(url)


def bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise InvalidTokenError("missing")
    scheme, _, token = authorization.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise InvalidTokenError("not_bearer")
    if len(token) > MAX_TOKEN_LENGTH or not _TOKEN_RE.fullmatch(token):
        raise InvalidTokenError("malformed")
    return token


def verify_access_token(token: str, cache: JWKSCache, issuer: str, audience: str) -> Principal:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("malformed") from exc
    alg = header.get("alg")
    kid = header.get("kid")
    if alg not in ALLOWED_ALGORITHMS:
        raise InvalidTokenError("algorithm")
    if not isinstance(kid, str) or not kid:
        raise InvalidTokenError("missing_kid")
    key = cache.get(kid)
    if key.algorithm_name != alg:
        raise InvalidTokenError("algorithm")
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key.key,
            algorithms=[alg],
            audience=audience,
            issuer=issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(type(exc).__name__) from exc
    sub = claims.get("sub")
    try:
        user_id = uuid.UUID(sub) if isinstance(sub, str) else None
    except ValueError:
        user_id = None
    if user_id is None:
        raise InvalidTokenError("subject")
    return Principal(user_id=user_id, mfa=claims.get("aal") == "aal2")
