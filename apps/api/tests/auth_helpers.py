"""JWT 테스트 도구. 키는 테스트마다 로컬에서 만든다(실제 Supabase 키를 쓰지 않는다)."""

import base64
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, cast

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

ISSUER = "http://127.0.0.1:54321/auth/v1"
AUDIENCE = "authenticated"
JWKS_URL = "http://127.0.0.1:54321/auth/v1/.well-known/jwks.json"


@dataclass
class SigningKey:
    kid: str
    alg: str
    private: Any
    public_jwk: dict[str, object]

    def public_pem(self) -> bytes:
        return cast(
            bytes,
            self.private.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            ),
        )


def ec_key(kid: str | None = None) -> SigningKey:
    private = ec.generate_private_key(ec.SECP256R1())
    jwk = cast(dict[str, object], ECAlgorithm.to_jwk(private.public_key(), as_dict=True))
    kid = kid or str(uuid.uuid4())
    jwk.update({"kid": kid, "alg": "ES256", "use": "sig"})
    return SigningKey(kid, "ES256", private, jwk)


def rsa_key(kid: str | None = None) -> SigningKey:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = cast(dict[str, object], RSAAlgorithm.to_jwk(private.public_key(), as_dict=True))
    kid = kid or str(uuid.uuid4())
    jwk.update({"kid": kid, "alg": "RS256", "use": "sig"})
    return SigningKey(kid, "RS256", private, jwk)


def jwks_body(*keys: SigningKey, extra: list[dict[str, object]] | None = None) -> bytes:
    return json.dumps({"keys": [k.public_jwk for k in keys] + (extra or [])}).encode()


def claims(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    values: dict[str, object] = {
        "sub": str(uuid.uuid4()),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + 600,
        "role": "authenticated",
        "aal": "aal2",
    }
    values.update(overrides)
    return {k: v for k, v in values.items() if v is not None}


def sign(key: SigningKey, payload: dict[str, object] | None = None, **header: object) -> str:
    headers: dict[str, Any] = {"kid": key.kid}
    headers.update(header)
    headers = {k: v for k, v in headers.items() if v is not None}
    alg = str(headers.pop("alg", key.alg))
    return jwt.encode(payload or claims(), key.private, algorithm=alg, headers=headers)


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unsigned_token(kid: str, payload: dict[str, object] | None = None) -> str:
    header = b64(json.dumps({"alg": "none", "typ": "JWT", "kid": kid}).encode())
    body = b64(json.dumps(payload or claims()).encode())
    return f"{header}.{body}.{b64(b'x')}"


def totp_code(secret: str, at: float | None = None) -> str:
    """RFC 6238 TOTP(SHA-1, 30초, 6자리). 인증 앱 대신 테스트가 숫자를 만든다(T05-F)."""
    import hashlib
    import hmac

    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    step = int(time.time() if at is None else at) // 30
    digest = hmac.new(key, step.to_bytes(8), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = int.from_bytes(digest[offset : offset + 4]) & 0x7FFF_FFFF
    return f"{number % 1_000_000:06d}"


def hs256_token(secret: bytes, kid: str, payload: dict[str, object] | None = None) -> str:
    """HMAC 서명 토큰. 공개 키 PEM을 비밀로 쓰는 알고리즘 혼동 공격 재현용."""
    header = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": kid}).encode())
    body = b64(json.dumps(payload or claims()).encode())
    import hashlib
    import hmac

    sig = hmac.new(secret, f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{b64(sig)}"


@dataclass
class FakeJWKS:
    """호출 횟수를 세는 JWKS 응답기. `body`가 None이면 실패한다."""

    body: bytes | None
    calls: list[str] = field(default_factory=list[str])

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        if self.body is None:
            raise OSError("jwks down")
        return self.body


@dataclass
class FakeClock:
    now: float = 1000.0

    def __call__(self) -> float:
        return self.now
