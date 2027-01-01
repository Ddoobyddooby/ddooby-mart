"""OpenAPI 스냅숏 내보내기(T10, app.cli.export_openapi)."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.cli.export_openapi import build_spec, main, render, snapshot_settings
from app.core.config import Settings

API_ROOT = Path(__file__).parents[1]
COMMITTED = API_ROOT.parents[1] / "packages" / "api-client" / "openapi.json"

# 설정 검증을 실패시키는 값(Decimal이 아님)과 스냅숏에 새면 안 되는 값.
BROKEN_ENV = {
    "AI_MONTHLY_BUDGET_USD": "invalid-decimal",
    "DATABASE_URL": "postgresql://u:leak-password@leak.host:5432/db",
    "CORS_ALLOWED_ORIGINS": "http://leak.test",
    "SUPABASE_URL": "http://leak.host",
    "OPENAI_API_KEY": "sk-leak",
}
BROKEN_DOTENV = "".join(f"{k}={v}\n" for k, v in BROKEN_ENV.items()).encode()
# UTF-8로 읽을 수 없는 .env(0xff). 설정 소스는 만들기만 해도 이 파일을 연다(T10 재리뷰 1 S2-1).
NON_UTF8_DOTENV = b"AI_MONTHLY_BUDGET_USD=\xff\xfe\n"


def _export_in_new_process(cwd: Path, extra_env: dict[str, str]) -> tuple[int, str, bytes]:
    # 새 프로세스라 import 시점 부수 효과(app.main의 전역 앱 생성 등)까지 확인된다.
    # `pnpm api:openapi`처럼 파일로 쓰고 바이트를 비교한다(stdout 텍스트 변환의 영향 없음).
    out = cwd / "out" / "openapi.json"
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(API_ROOT), **extra_env}
    if "SYSTEMROOT" in os.environ:  # Windows는 이 값이 없으면 소켓(asyncio)을 초기화하지 못한다
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    result = subprocess.run(
        [sys.executable, "-m", "app.cli.export_openapi", "--output", str(out)],
        cwd=cwd,
        env=env,
        capture_output=True,
        timeout=60,
        check=False,
    )
    data = out.read_bytes() if out.exists() else b""
    return result.returncode, result.stderr.decode(errors="replace"), data


@pytest.mark.parametrize(
    ("case", "extra_env", "dotenv"),
    [
        ("clean", {}, None),
        ("broken_env", BROKEN_ENV, None),
        ("broken_dotenv", {}, BROKEN_DOTENV),
        ("non_utf8_dotenv", BROKEN_ENV, NON_UTF8_DOTENV),
    ],
)
def test_export_ignores_machine_settings(
    tmp_path: Path, case: str, extra_env: dict[str, str], dotenv: bytes | None
) -> None:
    if dotenv is not None:
        (tmp_path / ".env").write_bytes(dotenv)

    code, stderr, data = _export_in_new_process(tmp_path, extra_env)

    assert code == 0, (case, stderr)
    assert data == COMMITTED.read_bytes(), case
    assert b"leak" not in data
    assert b"\r" not in data


def test_broken_settings_really_break_runtime_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 위 테스트의 잘못된 값이 실제로 런타임 설정(Settings)을 실패시키는지 — 검증이 헛돌지 않게.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AI_MONTHLY_BUDGET_USD", BROKEN_ENV["AI_MONTHLY_BUDGET_USD"])

    with pytest.raises(ValueError, match="ai_monthly_budget_usd"):
        Settings()


def test_non_utf8_dotenv_really_breaks_runtime_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_bytes(NON_UTF8_DOTENV)

    with pytest.raises(UnicodeDecodeError):
        Settings()


def test_snapshot_settings_are_code_defaults_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("SUPABASE_JWT_AUDIENCE=from-dotenv\n", encoding="utf-8")
    monkeypatch.setenv("SUPABASE_URL", "http://leak.host")
    monkeypatch.setenv("AI_MONTHLY_BUDGET_USD", "10")

    settings = snapshot_settings()

    defaults = {name: field.default for name, field in Settings.model_fields.items()}
    assert settings.model_dump() == defaults


def test_render_is_sorted_two_space_json_with_one_trailing_newline() -> None:
    text = render({"b": {"y": 1, "x": "가"}, "a": []})

    assert text == '{\n  "a": [],\n  "b": {\n    "x": "가",\n    "y": 1\n  }\n}\n'


def test_main_writes_file(tmp_path: Path) -> None:
    out = tmp_path / "nested" / "openapi.json"

    assert main(["--output", str(out)]) == 0
    spec = json.loads(out.read_text(encoding="utf-8"))
    assert spec["info"]["title"] == "ddooby-mart API"
    assert "/health/live" in spec["paths"]
    assert "servers" not in spec


def test_committed_snapshot_matches_app() -> None:
    # 같은 검사를 루트 `pnpm contract:check`(CI contract 잡)가 생성 타입까지 포함해 한다.
    # 여기서는 API만 바꾸고 스냅숏을 잊은 경우를 api 테스트 안에서 바로 알린다.
    assert COMMITTED.read_text(encoding="utf-8") == render(build_spec()), (
        "packages/api-client/openapi.json이 API와 다르다: 루트에서 `pnpm api:generate`"
    )


def test_stdout_is_utf8_lf_bytes_even_if_text_stream_translates_newlines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Windows 표준 출력처럼 LF를 CRLF로 바꾸고 UTF-8이 아닌 텍스트 스트림을 흉내 낸다(S2-R1).
    raw = io.BytesIO()
    fake_stdout = io.TextIOWrapper(raw, encoding="cp949", newline="\r\n")
    monkeypatch.setattr(sys, "stdout", fake_stdout)

    assert main(["--output", "-"]) == 0
    fake_stdout.flush()

    assert raw.getvalue() == COMMITTED.read_bytes()


def test_file_output_is_utf8_lf_bytes(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"

    assert main(["--output", str(out)]) == 0

    assert out.read_bytes() == COMMITTED.read_bytes()
