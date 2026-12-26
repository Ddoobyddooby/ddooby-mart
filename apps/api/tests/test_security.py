"""JWT 검증·JWKS 캐시 단위 테스트 (T05). 키는 로컬 생성, 네트워크 없음."""

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

import jwt.api_jwt
import pytest

from app.core.security import (
    JWKS_MAX_STALE_SECONDS,
    JWKS_MIN_REFETCH_SECONDS,
    JWKS_TTL_SECONDS,
    LEEWAY_SECONDS,
    AuthUnavailableError,
    InvalidTokenError,
    JWKSCache,
    bearer_token,
    parse_jwks,
    verify_access_token,
)
from tests.auth_helpers import (
    AUDIENCE,
    ISSUER,
    JWKS_URL,
    FakeClock,
    FakeJWKS,
    SigningKey,
    claims,
    ec_key,
    hs256_token,
    jwks_body,
    rsa_key,
    sign,
    unsigned_token,
)


def verify(token: str, cache: JWKSCache) -> uuid.UUID:
    return verify_access_token(token, cache, issuer=ISSUER, audience=AUDIENCE).user_id


def cache_for(*keys: SigningKey) -> JWKSCache:
    return JWKSCache(JWKS_URL, fetcher=FakeJWKS(jwks_body(*keys)), clock=FakeClock())


def rejected(token: str, cache: JWKSCache) -> str:
    with pytest.raises(InvalidTokenError) as info:
        verify(token, cache)
    return info.value.reason


# ── 정상 ──


@pytest.mark.parametrize("make_key", [ec_key, rsa_key])
def test_valid_token_returns_subject(make_key: Callable[[], SigningKey]) -> None:
    key = make_key()
    user = uuid.uuid4()
    assert verify(sign(key, claims(sub=str(user))), cache_for(key)) == user


def test_nbf_in_past_is_accepted() -> None:
    key = ec_key()
    assert verify(sign(key, claims(nbf=int(time.time()) - 5)), cache_for(key))


def test_clock_skew_within_leeway_is_accepted() -> None:
    key = ec_key()
    expired_just_now = claims(exp=int(time.time()) - (LEEWAY_SECONDS - 10))
    assert verify(sign(key, expired_just_now), cache_for(key))


# ── 서명·알고리즘 ──


def test_alg_none_rejected() -> None:
    key = ec_key()
    assert rejected(unsigned_token(key.kid), cache_for(key)) == "algorithm"


def test_hs256_with_public_key_as_secret_rejected() -> None:
    # 알고리즘 혼동: 공개 키(PEM)를 HMAC 비밀로 서명한 토큰
    key = rsa_key()
    token = hs256_token(key.public_pem(), key.kid)
    assert rejected(token, cache_for(key)) == "algorithm"


def test_header_alg_must_match_key_alg() -> None:
    ec, rs = ec_key(), rsa_key()
    # RSA 키로 서명하고 헤더 kid는 EC 키를 가리킨다
    token = sign(rs, claims(), kid=ec.kid)
    assert rejected(token, cache_for(ec, rs)) == "algorithm"


def test_signature_by_other_key_with_same_kid_rejected() -> None:
    real = ec_key()
    attacker = ec_key(kid=real.kid)
    assert rejected(sign(attacker), cache_for(real)) == "InvalidSignatureError"


def test_tampered_payload_rejected() -> None:
    key = ec_key()
    head, _, sig = sign(key).split(".")
    other = sign(key, claims(sub=str(uuid.uuid4()))).split(".")[1]
    assert rejected(f"{head}.{other}.{sig}", cache_for(key)) == "InvalidSignatureError"


def test_missing_kid_rejected() -> None:
    key = ec_key()
    token = sign(key, claims(), kid=None)
    assert rejected(token, cache_for(key)) == "missing_kid"


def test_garbage_rejected() -> None:
    assert rejected("a.b.c", cache_for(ec_key())) == "malformed"


# ── claim ──


@dataclass(frozen=True)
class FromNow:
    """테스트 실행 시점 기준 상대 시각(초).

    parametrize 인자는 수집 시점에 계산되므로 절대 시각을 넣지 않는다.

    스위트가 길어지면 수집과 실행 사이가 벌어져 절대 시각 nbf가 이미 지나 버린다(T07 수정 4차).
    """

    seconds: int


def resolve(overrides: dict[str, object]) -> dict[str, object]:
    now = int(time.time())
    return {k: now + v.seconds if isinstance(v, FromNow) else v for k, v in overrides.items()}


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"exp": FromNow(-LEEWAY_SECONDS - 60)}, "ExpiredSignatureError"),
        ({"nbf": FromNow(LEEWAY_SECONDS + 60)}, "ImmatureSignatureError"),
        ({"iss": "https://evil.example/auth/v1"}, "InvalidIssuerError"),
        ({"aud": "anon"}, "InvalidAudienceError"),
        ({"exp": None}, "MissingRequiredClaimError"),
        ({"iat": None}, "MissingRequiredClaimError"),
        ({"sub": None}, "MissingRequiredClaimError"),
        ({"iss": None}, "MissingRequiredClaimError"),
        ({"aud": None}, "MissingRequiredClaimError"),
        ({"sub": "not-a-uuid"}, "subject"),
    ],
)
def test_bad_claims_rejected(overrides: dict[str, object], reason: str) -> None:
    key = ec_key()
    assert rejected(sign(key, claims(**resolve(overrides))), cache_for(key)) == reason


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"exp": FromNow(-LEEWAY_SECONDS - 60)}, "ExpiredSignatureError"),
        ({"nbf": FromNow(LEEWAY_SECONDS + 60)}, "ImmatureSignatureError"),
    ],
)
def test_time_claims_hold_when_run_long_after_collection(
    monkeypatch: pytest.MonkeyPatch, overrides: dict[str, object], reason: str
) -> None:
    # 수집 시점에 만든 절대 시각(예전 방식)과, 120초 뒤 실행을 흉내 낸 시계
    stale = {
        k: int(time.time()) + v.seconds for k, v in overrides.items() if isinstance(v, FromNow)
    }
    real_time = time.time
    later = 120

    class LaterDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> "LaterDatetime":
            moved = datetime.now(tz) + timedelta(seconds=later)
            return cls.fromtimestamp(moved.timestamp(), tz)

    monkeypatch.setattr(time, "time", lambda: real_time() + later)  # 테스트 쪽 시계
    monkeypatch.setattr(jwt.api_jwt, "datetime", LaterDatetime)  # 검증 쪽(PyJWT) 시계
    key = ec_key()
    # 예전 방식은 120초 뒤에 nbf가 지나 통과해 버린다(재현). 실행 시점 계산은 항상 거부
    if reason == "ImmatureSignatureError":
        assert verify(sign(key, claims(**stale)), cache_for(key))
    assert rejected(sign(key, claims(**resolve(overrides))), cache_for(key)) == reason


# ── JWKS 캐시 ──


def test_jwks_fetched_once_within_ttl() -> None:
    key = ec_key()
    fetcher, clock = FakeJWKS(jwks_body(key)), FakeClock()
    cache = JWKSCache(JWKS_URL, fetcher=fetcher, clock=clock)
    for _ in range(3):
        verify(sign(key), cache)
    clock.now += JWKS_TTL_SECONDS - 1
    verify(sign(key), cache)
    assert fetcher.calls == [JWKS_URL]
    clock.now += 2
    verify(sign(key), cache)
    assert len(fetcher.calls) == 2


def test_key_rotation_refetches_unknown_kid() -> None:
    old, new = ec_key(), ec_key()
    fetcher, clock = FakeJWKS(jwks_body(old)), FakeClock()
    cache = JWKSCache(JWKS_URL, fetcher=fetcher, clock=clock)
    verify(sign(old), cache)
    clock.now += JWKS_MIN_REFETCH_SECONDS
    fetcher.body = jwks_body(new)
    assert verify(sign(new), cache)
    assert len(fetcher.calls) == 2


def test_unknown_kid_refetch_is_rate_limited() -> None:
    key = ec_key()
    fetcher, clock = FakeJWKS(jwks_body(key)), FakeClock()
    cache = JWKSCache(JWKS_URL, fetcher=fetcher, clock=clock)
    verify(sign(key), cache)
    for _ in range(5):
        assert rejected(sign(ec_key()), cache) == "unknown_kid"
    assert len(fetcher.calls) == 1  # 처음 조회 직후라 다시 받지 않는다
    clock.now += JWKS_MIN_REFETCH_SECONDS
    assert rejected(sign(ec_key()), cache) == "unknown_kid"
    assert len(fetcher.calls) == 2


def test_first_fetch_failure_is_unavailable_not_401() -> None:
    cache = JWKSCache(JWKS_URL, fetcher=FakeJWKS(None), clock=FakeClock())
    with pytest.raises(AuthUnavailableError):
        verify(sign(ec_key()), cache)


def test_unavailable_while_rate_limited_before_any_success() -> None:
    clock = FakeClock()
    cache = JWKSCache(JWKS_URL, fetcher=FakeJWKS(None), clock=clock)
    for _ in range(2):
        with pytest.raises(AuthUnavailableError):
            verify(sign(ec_key()), cache)


def test_stale_keys_used_when_refresh_fails() -> None:
    key = ec_key()
    fetcher, clock = FakeJWKS(jwks_body(key)), FakeClock()
    cache = JWKSCache(JWKS_URL, fetcher=fetcher, clock=clock)
    verify(sign(key), cache)
    fetcher.body = None
    clock.now += JWKS_TTL_SECONDS + 1
    assert verify(sign(key), cache)
    assert len(fetcher.calls) == 2


def test_stale_keys_have_an_upper_bound() -> None:
    # 리뷰 S3-3: 마지막 성공 뒤 JWKS_MAX_STALE_SECONDS가 지나면 오래된 키를 쓰지 않고 503
    key = ec_key()
    fetcher, clock = FakeJWKS(jwks_body(key)), FakeClock()
    cache = JWKSCache(JWKS_URL, fetcher=fetcher, clock=clock)
    verify(sign(key), cache)
    fetcher.body = None
    clock.now += JWKS_MAX_STALE_SECONDS - 1
    assert verify(sign(key), cache)
    clock.now += 1
    with pytest.raises(AuthUnavailableError) as info:
        verify(sign(key), cache)
    assert info.value.reason == "jwks_stale"
    # Auth가 돌아오면 바로 회복한다
    fetcher.body = jwks_body(key)
    clock.now += JWKS_MIN_REFETCH_SECONDS
    assert verify(sign(key), cache)


def test_stale_limit_equals_access_token_lifetime() -> None:
    # 계약 5.21절: 둘 다 900초. 한쪽만 바꾸면 실패한다
    config = Path(__file__).parents[3] / "supabase" / "config.jsonc"
    found = re.findall(r'^\s*"jwt_expiry":\s*(\d+)', config.read_text("utf-8"), re.MULTILINE)
    assert found == ["900"]
    assert JWKS_MAX_STALE_SECONDS == 900


def test_parse_jwks_keeps_only_asymmetric_signing_keys() -> None:
    ec, rs = ec_key(), rsa_key()
    extra: list[dict[str, object]] = [
        {"kty": "oct", "kid": "hmac", "alg": "HS256", "k": "c2VjcmV0"},
        {**ec_key().public_jwk, "kid": "enc", "use": "enc"},
        {**ec_key().public_jwk, "kid": "noalg", "alg": None},
        {"kid": "broken", "alg": "ES256", "kty": "EC"},
        {**ec_key().public_jwk, "kid": None},
    ]
    keys = parse_jwks(jwks_body(ec, rs, extra=extra))
    assert sorted(keys) == sorted([ec.kid, rs.kid])


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"keys": {}}', b"{}"])
def test_bad_jwks_body_is_unavailable(body: bytes) -> None:
    cache = JWKSCache(JWKS_URL, fetcher=FakeJWKS(body), clock=FakeClock())
    with pytest.raises(AuthUnavailableError):
        verify(sign(ec_key()), cache)


# ── Authorization 헤더 ──


def test_bearer_token_accepts_case_insensitive_scheme() -> None:
    token = sign(ec_key())
    assert bearer_token(f"Bearer {token}") == token
    assert bearer_token(f"bearer {token}") == token


@pytest.mark.parametrize(
    ("header", "reason"),
    [
        (None, "missing"),
        ("", "missing"),
        ("Bearer", "not_bearer"),
        ("Bearer ", "not_bearer"),
        ("Basic dXNlcjpwYXNz", "not_bearer"),
        ("Token a.b.c", "not_bearer"),
        ("Bearer a.b", "malformed"),
        ("Bearer a.b.c d", "malformed"),
        ("Bearer " + "a" * 9000 + ".b.c", "malformed"),
    ],
)
def test_bearer_token_rejects(header: str | None, reason: str) -> None:
    with pytest.raises(InvalidTokenError) as info:
        bearer_token(header)
    assert info.value.reason == reason
