"""관리자 2단계 인증 초기화 명령의 실패 경로 (T05-F). 실제 Auth 경로는 tests/db/test_admin_auth."""

import pytest
from pydantic import SecretStr

from app.cli import reset_admin_mfa as cli
from app.core.config import Settings
from tests.conftest import make_settings


@pytest.mark.parametrize(
    ("url", "message"),
    [
        (None, "ADMIN_SETUP_DATABASE_URL"),
        (SecretStr("postgresql://postgres:hidden-pw@127.0.0.1:9/postgres"), "완료로 보지 말고"),
    ],
)
def test_failure_exits_nonzero_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    url: SecretStr | None,
    message: str,
) -> None:
    def settings() -> Settings:
        return make_settings(admin_setup_database_url=url)

    monkeypatch.setattr(cli, "get_settings", settings)
    assert cli.main(["--email", "a@example.com"]) == 1
    out = capsys.readouterr()
    assert message in out.err and "초기화 완료" not in out.out
    assert "hidden-pw" not in out.err and "a@example.com" not in out.err
