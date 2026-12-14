"""수집 이미지 버킷은 비공개다 (T11, docs/db/schema.md 5.1절 "Storage").

- 버킷 설정(비공개·15MiB·MIME 5개)과 storage 스키마 정책(anon·authenticated 허용 없음)을
  카탈로그로 본다
- 실제 Storage REST로 세 상태(키 없음·publishable key·로그인 사용자 토큰)의
  목록·다운로드·업로드·서명 발급·삭제가 모두 막히고, 서버 비밀 키로는 되는지 확인한다

필요 변수: TEST_DATABASE_URL, TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY,
TEST_SUPABASE_SECRET_KEY.
"""

import os
import secrets
from collections.abc import Iterator
from typing import Any, cast

import httpx2
import pytest

from app.modules.collection.storage import BUCKET, SupabaseStorage
from tests.db.conftest import Connect
from tests.db.helpers import Conn
from tests.db.test_admin_auth import Users, login, new_email, new_password

SUPABASE_URL = os.environ.get("TEST_SUPABASE_URL")
PUBLISHABLE_KEY = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY")
SECRET_KEY = os.environ.get("TEST_SUPABASE_SECRET_KEY")

pytestmark = pytest.mark.skipif(
    not (SUPABASE_URL and PUBLISHABLE_KEY and SECRET_KEY),
    reason="TEST_SUPABASE_URL·_PUBLISHABLE_KEY·_SECRET_KEY 없음: Storage 권한 확인 건너뜀",
)


def test_bucket_is_private_with_limits(mdb: Conn) -> None:
    row = mdb.execute(
        "select public, file_size_limit, allowed_mime_types from storage.buckets where id = %s",
        (BUCKET,),
    ).fetchone()
    assert row is not None
    assert row[0] is False
    assert row[1] == 15_728_640
    mimes = cast(list[str], row[2])
    assert sorted(mimes) == sorted(
        ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"]
    )


def test_no_storage_policy_lets_public_roles_in(mdb: Conn) -> None:
    """storage.objects·buckets에 anon·authenticated·PUBLIC 허용 정책이 없다(RLS가 모두 막는다)."""
    rows = mdb.execute(
        "select tablename, policyname, roles::text[] from pg_policies"
        " where schemaname = 'storage' and tablename in ('objects', 'buckets')"
    ).fetchall()
    open_policies = [
        r for r in rows if set(cast(list[str], r[2])) & {"anon", "authenticated", "public"}
    ]
    assert open_policies == []
    rls = mdb.execute(
        "select relname, relrowsecurity from pg_class"
        " where oid in ('storage.objects'::regclass, 'storage.buckets'::regclass)"
    ).fetchall()
    assert all(r[1] for r in rls), rls


@pytest.fixture
def stored_object() -> Iterator[str]:
    assert SUPABASE_URL and SECRET_KEY
    storage = SupabaseStorage(SUPABASE_URL, SECRET_KEY)
    path = f"probe/t11-privacy-{secrets.token_hex(6)}/x.jpg"
    storage.upload(path, b"\xff\xd8\xff private", "image/jpeg")
    try:
        yield path
    finally:
        storage.delete([path, f"{path}-new"])


@pytest.fixture
def user_token(migration_connect: Connect) -> Iterator[str]:
    """관리자가 아닌 로그인 사용자의 access token."""
    users = Users(migration_connect)
    email, password = new_email(), new_password()
    users.plain_user(email, password)
    try:
        yield login(email, password)
    finally:
        users.cleanup()


def _headers(state: str, token: str) -> dict[str, str]:
    assert PUBLISHABLE_KEY
    if state == "no_key":
        return {}
    if state == "publishable":
        return {"apikey": PUBLISHABLE_KEY}
    return {"apikey": PUBLISHABLE_KEY, "Authorization": f"Bearer {token}"}


def _denied(r: httpx2.Response) -> bool:
    return r.status_code in (400, 401, 403, 404)


@pytest.mark.parametrize("state", ["no_key", "publishable", "signed_in_user"])
def test_public_callers_cannot_touch_bucket(
    state: str, stored_object: str, user_token: str
) -> None:
    assert SUPABASE_URL
    base = f"{SUPABASE_URL}/storage/v1"
    headers = _headers(state, user_token)
    folder = stored_object.rsplit("/", 1)[0]
    with httpx2.Client(timeout=10, headers=headers) as client:
        listed = client.post(f"{base}/object/list/{BUCKET}", json={"prefix": folder})
        # 목록은 거부되거나 RLS 때문에 빈 목록이다(객체 이름이 보이지 않는다)
        assert _denied(listed) or listed.json() == [], listed.text
        assert _denied(client.get(f"{base}/object/{BUCKET}/{stored_object}"))
        assert _denied(client.get(f"{base}/object/authenticated/{BUCKET}/{stored_object}"))
        assert _denied(client.get(f"{base}/object/public/{BUCKET}/{stored_object}"))
        assert _denied(
            client.post(
                f"{base}/object/{BUCKET}/{stored_object}-new",
                content=b"\xff\xd8\xff",
                headers={"content-type": "image/jpeg"},
            )
        )
        assert _denied(client.post(f"{base}/object/upload/sign/{BUCKET}/{stored_object}-new"))
        assert _denied(
            client.post(f"{base}/object/sign/{BUCKET}/{stored_object}", json={"expiresIn": 60})
        )
        client.request("DELETE", f"{base}/object/{BUCKET}", json={"prefixes": [stored_object]})
    # 무엇을 보냈든 객체는 그대로이고 새 객체는 생기지 않았다
    assert SECRET_KEY
    storage = SupabaseStorage(SUPABASE_URL, SECRET_KEY)
    assert storage.download(stored_object, 100) == b"\xff\xd8\xff private"
    assert storage.download(f"{stored_object}-new", 100) is None


def test_secret_key_can_use_bucket(stored_object: str) -> None:
    assert SUPABASE_URL and SECRET_KEY
    storage = SupabaseStorage(SUPABASE_URL, SECRET_KEY)
    assert storage.download(stored_object, 100) == b"\xff\xd8\xff private"
    url = storage.sign_upload(f"{stored_object}-new")
    assert "?token=" in url
    with httpx2.Client(timeout=10) as client:
        put: Any = client.put(url, content=b"\xff\xd8\xff", headers={"content-type": "image/jpeg"})
    assert put.status_code == 200
    assert storage.download(f"{stored_object}-new", 100) == b"\xff\xd8\xff"
