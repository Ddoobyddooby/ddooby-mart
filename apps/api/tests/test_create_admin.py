"""관리자 생성 스크립트 실패 경로 (T05 리뷰 S3-4). Auth 호출은 가짜, DB는 닿지 않는 주소."""

import uuid
from typing import Any

import pytest
from pydantic import SecretStr

from app.cli import create_admin as cli
from app.cli.create_admin import AdminSetupConfig, AdminSetupError, create_admin

UNREACHABLE_DB = "postgresql://postgres:x@127.0.0.1:9/postgres"
SECRET = "sb_secret_test_value_not_real"
PASSWORD = "correct-horse-battery"
CONFIG = AdminSetupConfig("http://127.0.0.1:54321", SecretStr(SECRET), SecretStr(UNREACHABLE_DB))


class FakeAuth:
    def __init__(self, delete: int | Exception) -> None:
        self.user_id = uuid.uuid4()
        self.delete = delete
        self.calls: list[tuple[str, str]] = []

    def __call__(
        self, method: str, url: str, key: SecretStr, body: dict[str, Any] | None
    ) -> tuple[int, Any]:
        self.calls.append((method, url))
        if method == "POST":
            return 200, {"id": str(self.user_id)}
        if isinstance(self.delete, Exception):
            raise self.delete
        return self.delete, None


def test_db_failure_with_successful_delete_reports_cleanup() -> None:
    auth = FakeAuth(delete=200)
    with pytest.raises(AdminSetupError, match="지웠습니다") as info:
        create_admin(CONFIG, "a@example.com", PASSWORD, "관리자", call=auth)
    assert [m for m, _ in auth.calls] == ["POST", "DELETE"]
    assert str(auth.user_id) not in str(info.value)


@pytest.mark.parametrize(
    "delete", [500, 404, AdminSetupError("Supabase Auth에 연결할 수 없습니다")]
)
def test_failed_delete_reports_leftover_user(delete: int | Exception) -> None:
    auth = FakeAuth(delete=delete)
    with pytest.raises(AdminSetupError) as info:
        create_admin(CONFIG, "a@example.com", PASSWORD, "관리자", call=auth)
    message = str(info.value)
    assert f"user_id={auth.user_id}" in message
    assert "지웠습니다" not in message
    assert SECRET not in message and PASSWORD not in message and "x@127" not in message


def fixed_password(from_stdin: bool) -> str:
    return PASSWORD


def test_main_exits_nonzero_and_prints_leftover(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    auth = FakeAuth(delete=500)
    monkeypatch.setattr(cli, "load_config", lambda: CONFIG)
    monkeypatch.setattr(cli, "read_password", fixed_password)
    monkeypatch.setattr(cli, "http_call", auth)
    code = cli.main(["--email", "a@example.com", "--display-name", "관리자", "--password-stdin"])
    out = capsys.readouterr()
    assert code == 1
    assert f"user_id={auth.user_id}" in out.err
    assert SECRET not in out.err + out.out and PASSWORD not in out.err + out.out
