"""OpenAPI 스냅숏을 파일로 쓴다(T10). 루트에서 `pnpm api:openapi`.

    uv run python -m app.cli.export_openapi --output ../../packages/api-client/openapi.json

- 환경변수·`.env`를 읽지 않는다: 기본값만으로 만든 설정을 넘긴다. 스냅숏에 비밀값·호스트 주소가
  들어갈 수 없고, 어느 PC·CI에서 실행해도 같은 결과가 나온다
- 키 정렬·2칸 들여쓰기·끝 줄바꿈 1개. 한글은 이스케이프하지 않는다
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.main import create_app


def build_spec() -> dict[str, Any]:
    # model_validate는 환경변수·.env 소스를 거치지 않는다(tests/conftest.make_settings와 같은 방식).
    settings = Settings.model_validate({"database_url": None, "cors_allowed_origins": ""})
    return create_app(settings).openapi()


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
