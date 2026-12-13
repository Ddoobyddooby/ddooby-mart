"""OpenAPI 스냅숏을 파일로 쓴다(T10). 루트에서 `pnpm api:openapi`.

    uv run python -m app.cli.export_openapi --output ../../packages/api-client/openapi.json

- 환경변수·`.env`를 읽지 않는다: `Settings.model_construct()`로 검증·설정 소스 없이 필드 기본값만
  쓴다(설정 소스는 만들기만 해도 `.env`를 열기 때문, T10 재리뷰 1 S2-1). import 시 앱을 만드는
  `app.main` 대신 부수 효과 없는 `app.factory`만 가져온다. 스냅숏에 비밀값·호스트 주소가 들어갈 수
  없고, 머신 설정이 잘못돼 있어도(읽을 수 없는 `.env` 포함) 같은 결과가 나온다
- 키 정렬·2칸 들여쓰기·끝 줄바꿈 1개. 한글은 이스케이프하지 않는다
- 바이트로 쓴다(UTF-8·LF 고정). 텍스트 모드는 Windows에서 LF를 CRLF로 바꾼다(T10 재리뷰 1 S2-R1)
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.factory import create_app


def snapshot_settings() -> Settings:
    """환경변수·`.env`·secrets 파일을 전혀 건드리지 않는 설정. 모든 필드가 코드 기본값이다."""
    return Settings.model_construct()


def build_spec() -> dict[str, Any]:
    return create_app(snapshot_settings()).openapi()


def render(spec: dict[str, Any]) -> str:
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenAPI 스냅숏 내보내기")
    parser.add_argument("--output", required=True, help="쓸 파일 경로(`-`면 표준 출력)")
    args = parser.parse_args(argv)
    data = render(build_spec()).encode("utf-8")
    if args.output == "-":
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return 0
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    print(f"OpenAPI 스냅숏: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
