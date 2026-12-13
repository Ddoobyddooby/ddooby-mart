"""OpenAPI 스냅숏을 파일로 쓴다(T10). 루트에서 `pnpm api:openapi`.

    uv run python -m app.cli.export_openapi --output ../../packages/api-client/openapi.json

- 환경변수·`.env`를 읽지 않는다: 설정 소스를 코드 인자(init)만 남긴 `SnapshotSettings`를 쓰고,
  import 시 앱을 만드는 `app.main` 대신 부수 효과 없는 `app.factory`만 가져온다(T10 리뷰 S2-1).
  스냅숏에 비밀값·호스트 주소가 들어갈 수 없고, 머신 설정이 잘못돼 있어도 같은 결과가 나온다
- 키 정렬·2칸 들여쓰기·끝 줄바꿈 1개. 한글은 이스케이프하지 않는다
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from app.core.config import Settings
from app.factory import create_app


class SnapshotSettings(Settings):
    """환경변수·`.env`·secrets 파일을 읽지 않는 설정. 모든 필드가 코드 기본값이다."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def build_spec() -> dict[str, Any]:
    return create_app(SnapshotSettings()).openapi()


def render(spec: dict[str, Any]) -> str:
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenAPI 스냅숏 내보내기")
    parser.add_argument("--output", required=True, help="쓸 파일 경로(`-`면 표준 출력)")
    args = parser.parse_args(argv)
    text = render(build_spec())
    if args.output == "-":
        sys.stdout.write(text)
        return 0
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"OpenAPI 스냅숏: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
