"""환경변수 설정. 이름은 루트 `.env.example`의 api 절을 따른다.

로컬 값은 `apps/api/.env`에만 둔다(셸 export 금지, docs/DEVELOPMENT.md 5절).
비밀 값은 `SecretStr`로 받아 repr·로그에 노출되지 않게 한다.
"""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # `.env.example`처럼 `KEY=` 로 비워 둔 값은 설정하지 않은 것으로 본다.
        env_ignore_empty=True,
    )

    # DB — T03에서는 /health/ready의 읽기 전용 연결 확인에만 쓴다.
    database_url: SecretStr | None = None

    # 관리자 생성 스크립트(app.cli.create_admin) 전용 소유자 연결. API 요청 처리에는 쓰지 않는다.
    # 운영 API 서버 환경에는 넣지 않는다(docs/DEVELOPMENT.md 3절).
    admin_setup_database_url: SecretStr | None = None

    # 관리자 인증(T05): JWKS 위치·iss·aud 검증.
    # 비밀 키는 관리자 생성 스크립트와 수집 이미지 Storage 호출(T11)만 쓴다. 웹에 넘기지 않는다.
    supabase_url: str | None = None
    supabase_secret_key: SecretStr | None = None
    # 브라우저가 서명 업로드 URL로 PUT할 Supabase 주소(T11). 웹의 NEXT_PUBLIC_SUPABASE_URL과 같은
    # origin이어야 한다(웹이 다른 origin의 URL을 거부한다). 없으면 supabase_url을 쓴다.
    # API 자신의 Storage 호출은 항상 supabase_url로 한다(배포에서 내부 주소를 쓸 수 있게).
    supabase_storage_public_url: str | None = None
    supabase_jwt_issuer: str | None = None
    supabase_jwt_audience: str | None = None

    # 웹 서버만 부르는 내부 경로의 공유 키(T05-F, 32자 이상). 이메일·IP HMAC 키로도 쓴다.
    # 없거나 짧으면 내부 경로가 503이고 웹은 로그인을 진행하지 않는다.
    # 공개 계산 경로의 빈도 제한도 이 키가 맞을 때만 웹이 보낸 접속 IP를 믿는다(contract 5.23)
    internal_api_key: SecretStr | None = None

    # 가격 체크와 장바구니의 동시 계산 수(contract 5.23). 서버 프로세스마다 따로 센다.
    # 한 위치의 몫을 전체보다 작게 두어야 한 위치가 몰려도 다른 위치의 자리가 남는다
    compute_concurrency: int = Field(default=2, ge=1)
    compute_concurrency_per_location: int = Field(default=1, ge=1)
    # 자리를 기다리는 시간. 계산 시간을 더해도 웹 화면의 제한 8초 안이어야 한다
    compute_wait_seconds: float = Field(default=3, gt=0, allow_inf_nan=False)

    # /docs와 /openapi.json을 연다(R01-A). 기본은 꺼짐(404). 로컬에서만 켠다
    api_docs_enabled: bool = False

    # AI 추출(T13). 기본 disabled(추출 요청은 503 AI_UNAVAILABLE). 테스트·로컬은 mock을 명시한다.
    # 실제 OpenAI 호출은 "openai"일 때만. 키는 서버 인증 헤더에만 쓴다.
    # 대체 모델은 구조 오류일 때만 1회(contract 5.7)
    ai_provider: Literal["disabled", "mock", "openai"] = "disabled"
    openai_api_key: SecretStr | None = None
    ai_extraction_model: str | None = None
    ai_fallback_model: str | None = None
    # KST 달력 월 비용 한도(USD, T14a). openai 경로는 유효한 양수가 있어야 켜진다(없으면 503)
    ai_monthly_budget_usd: Decimal | None = None
    # 참고 시세 수집(T18). 기본 disabled(수집 요청은 상태를 바꾸기 전에 503 REFERENCE_UNAVAILABLE).
    # mock은 로컬·테스트에서 명시(실자료와 origin으로 격리). live는 실제 공공 API 호출 — 키 필요
    reference_provider: Literal["disabled", "mock", "live"] = "disabled"
    # 공공 API 키(서버 전용, 요청 URL 쿼리로만 나가며 로그·응답·기록에 남기지 않는다)
    kca_api_key: SecretStr | None = None
    kamis_api_key: SecretStr | None = None
    kamis_api_id: SecretStr | None = None

    # 쉼표로 구분한 origin 목록 (예: "http://127.0.0.1:3000,http://localhost:3000")
    cors_allowed_origins: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
