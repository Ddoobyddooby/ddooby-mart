"""웹 서버와 나눈 비밀 키, 접속 위치 정규화(contract 5.21·5.23). 두 제한이 같은 규칙을 쓴다."""

import hmac
from ipaddress import IPv4Address, IPv6Address

from app.core.config import Settings

INTERNAL_KEY_HEADER = "X-Internal-Key"
MIN_KEY_LENGTH = 32


def internal_key(settings: Settings) -> str | None:
    """설정한 키. 32자보다 짧으면 설정이 없는 것과 같다."""
    key = settings.internal_api_key.get_secret_value() if settings.internal_api_key else ""
    return key if len(key) >= MIN_KEY_LENGTH else None


def key_matches(sent: str | None, key: str) -> bool:
    """일정 시간 비교."""
    return hmac.compare_digest((sent or "").encode(), key.encode())


def normalize_ip(ip: IPv4Address | IPv6Address | None) -> str:
    """IPv6은 /64로 센다: 한 가입자가 /64 안의 주소를 마음대로 바꿀 수 있다."""
    if ip is None:
        return "unknown"
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped is None:
            return f"{IPv6Address(int(ip) >> 64 << 64)}/64"
        ip = ip.ipv4_mapped
    return str(ip)
