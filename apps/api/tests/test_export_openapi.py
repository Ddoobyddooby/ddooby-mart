"""OpenAPI 스냅숏 내보내기(T10, app.cli.export_openapi)."""

import json
from pathlib import Path

import pytest

from app.cli.export_openapi import build_spec, main, render


def test_snapshot_ignores_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = render(build_spec())
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:leak-password@leak.host:5432/db")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://leak.test")
    monkeypatch.setenv("SUPABASE_URL", "http://leak.host")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak")

    text = render(build_spec())

    assert text == baseline
    assert "leak" not in text
    assert "servers" not in json.loads(text)


def test_render_is_sorted_two_space_json_with_one_trailing_newline() -> None:
    text = render({"b": {"y": 1, "x": "가"}, "a": []})

    assert text == '{\n  "a": [],\n  "b": {\n    "x": "가",\n    "y": 1\n  }\n}\n'


def test_main_writes_file(tmp_path: Path) -> None:
    out = tmp_path / "nested" / "openapi.json"

    assert main(["--output", str(out)]) == 0
    spec = json.loads(out.read_text(encoding="utf-8"))
    assert spec["info"]["title"] == "ddooby-mart API"
    assert "/health/live" in spec["paths"]


def test_committed_snapshot_matches_app() -> None:
    # 같은 검사를 루트 `pnpm contract:check`(CI contract 잡)가 생성 타입까지 포함해 한다.
    # 여기서는 API만 바꾸고 스냅숏을 잊은 경우를 api 테스트 안에서 바로 알린다.
    committed = Path(__file__).parents[3] / "packages" / "api-client" / "openapi.json"
    assert committed.read_text(encoding="utf-8") == render(build_spec()), (
        "packages/api-client/openapi.json이 API와 다르다: 루트에서 `pnpm api:generate`"
    )
