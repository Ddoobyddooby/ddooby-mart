"""수집 이미지 업로드 API를 실제 DB·실제 로컬 Storage로 확인 (T11, docs/api/contract.md 5.5절).

필요 변수: TEST_DATABASE_URL(+ 이 디렉터리 공통), TEST_SUPABASE_URL, TEST_SUPABASE_SECRET_KEY.
없으면 건너뛴다(CI api-db 잡은 CI_FORBID_SKIPS=1이라 건너뛰면 실패).

- 관리자 인증은 의존성 재정의로 통과시킨다(관리자 경로 401은 tests/test_admin_me.py가 전수 확인)
- 브라우저 대신 테스트가 서명 URL에 직접 PUT한다
- 테스트마다 고유 지역·마트를 만들고, 끝에 그 마트의 수집 행과 Storage 객체를 모두 지운다
- 이미지 바이트는 테스트마다 다르게 만든다(sha256 중복 판정은 전역이다)
"""

import hashlib
import io
import logging
import os
import secrets
import uuid
from collections.abc import Callable, Generator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, LiteralString, cast
from urllib.parse import urlsplit

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from app.core.config import Settings
from app.main import create_app
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser
from app.modules.collection import images, repository, service
from app.modules.collection.storage import (
    BUCKET,
    ObjectStream,
    Storage,
    StorageUnavailable,
    SupabaseStorage,
    TooLarge,
    get_storage,
)
from tests.db.conftest import ApiLogin, Connect

SUPABASE_URL = os.environ.get("TEST_SUPABASE_URL")
SECRET_KEY = os.environ.get("TEST_SUPABASE_SECRET_KEY")

pytestmark = pytest.mark.skipif(
    not (SUPABASE_URL and SECRET_KEY),
    reason="TEST_SUPABASE_URL·TEST_SUPABASE_SECRET_KEY 없음: 수집·Storage 확인 건너뜀",
)

C = "/api/v1/admin/collections"
HEIC = Path(__file__).resolve().parents[1] / "fixtures" / "sample.heic"
MAX = images.MAX_BYTES


# ───────────────────────────── 이미지 만들기 ─────────────────────────────


def encode(image: Image.Image, fmt: str, **options: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, fmt, **options)
    return out.getvalue()


def picture(width: int = 120, height: int = 80) -> Image.Image:
    """테스트마다 다른 픽셀(전역 중복 판정과 겹치지 않게)."""
    seed = secrets.token_bytes(3)
    image = Image.new("RGB", (width, height), (seed[0], seed[1], seed[2]))
    image.putpixel((0, 0), (255 - seed[0], 7, 9))
    return image


def jpeg(**options: Any) -> bytes:
    return encode(picture(), "JPEG", **options)


def png() -> bytes:
    return encode(picture(), "PNG")


def webp() -> bytes:
    return encode(picture(), "WEBP")


def with_gps_and_rotation() -> bytes:
    """세로로 돌려 찍은 사진(orientation 6) + GPS 위치."""
    exif = Image.Exif()
    exif[0x0112] = 6
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (37.0, 38.0, 12.0)
    gps[3], gps[4] = "E", (127.0, 9.0, 30.0)
    return encode(picture(120, 80), "JPEG", exif=exif.tobytes())


def padded_jpeg(size: int) -> bytes:
    """EOI 뒤를 채워 정확히 size 바이트(디코더는 뒷부분을 보지 않는다)."""
    data = jpeg()
    return data + bytes(size - len(data))


# ───────────────────────────── Storage 도우미 ─────────────────────────────


def real_storage() -> SupabaseStorage:
    assert SUPABASE_URL and SECRET_KEY
    return SupabaseStorage(SUPABASE_URL, SECRET_KEY)


def list_objects(prefix: str) -> list[str]:
    """prefix 아래 객체 이름 전부(폴더는 다시 내려간다)."""
    assert SUPABASE_URL and SECRET_KEY
    found: list[str] = []
    with httpx2.Client(timeout=10, headers={"apikey": SECRET_KEY}) as client:
        pending = [prefix.rstrip("/")]
        while pending:
            folder = pending.pop()
            r = client.post(
                f"{SUPABASE_URL}/storage/v1/object/list/{BUCKET}",
                json={"prefix": folder, "limit": 1000},
            )
            assert r.status_code == 200, r.status_code
            for entry in cast(list[dict[str, Any]], r.json()):
                name = f"{folder}/{entry['name']}"
                (found if entry.get("id") else pending).append(name)
    return sorted(found)


def collection_objects(collection_id: str) -> list[str]:
    return (
        list_objects(f"originals/{collection_id}")
        + list_objects(f"display/{collection_id}")
        + list_objects(f"redacted/{collection_id}")
    )


def assert_test_storage(url: str) -> None:
    """테스트가 보내는 Storage 요청은 TEST_SUPABASE_URL 인스턴스(같은 포트의 loopback)로만."""
    assert SUPABASE_URL
    target, test = urlsplit(url), urlsplit(SUPABASE_URL)
    assert target.port == test.port, "테스트 Storage 밖으로 요청하지 않는다"
    assert target.hostname in {test.hostname, "127.0.0.1", "localhost"}


def put(upload_url: str, data: bytes, content_type: str = "image/jpeg") -> httpx2.Response:
    assert_test_storage(upload_url)
    with httpx2.Client(timeout=30) as client:
        return client.put(upload_url, content=data, headers={"content-type": content_type})


# ───────────────────────────── 고장 주입 ─────────────────────────────


@dataclass
class Faulty:
    """실제 Storage를 감싸 동작별로 실패·끼어들기를 넣는다."""

    inner: Storage
    fail: set[str] = field(default_factory=set[str])
    before_upload: Callable[[], None] | None = None

    def _check(self, action: str) -> None:
        if action in self.fail:
            raise StorageUnavailable

    def sign_upload(self, path: str) -> str:
        self._check("sign")
        return self.inner.sign_upload(path)

    def download(self, path: str, max_bytes: int) -> bytes | None:
        self._check("download")
        return self.inner.download(path, max_bytes)

    def upload(self, path: str, data: bytes, content_type: str, upsert: bool = True) -> None:
        self._check("upload")
        if self.before_upload:
            self.before_upload()
        self.inner.upload(path, data, content_type, upsert)

    def delete(self, paths: Sequence[str]) -> None:
        self._check("delete")
        self.inner.delete(paths)

    def list_paths(self, prefix: str) -> list[str]:
        self._check("list")
        return self.inner.list_paths(prefix)

    def open(self, path: str) -> ObjectStream | None:
        self._check("open")
        return self.inner.open(path)


# ───────────────────────────── 픽스처 ─────────────────────────────


@pytest.fixture(scope="module")
def collector(migration_connect: Connect) -> Iterator[uuid.UUID]:
    """수집 작성자 관리자(auth.users + admin_users). Auth 사용자 id를 준다."""
    user_id = uuid.uuid4()
    with migration_connect() as conn:
        conn.execute(
            "insert into auth.users (id, aud, role, email) values (%s, 'authenticated',"
            " 'authenticated', %s)",
            (user_id, f"t11-{user_id.hex[:12]}@example.invalid"),
        )
        conn.execute(
            "insert into app.admin_users (user_id, display_name) values (%s, '수집 담당')",
            (user_id,),
        )
    try:
        yield user_id
    finally:
        with migration_connect() as conn:
            conn.execute("delete from app.admin_users where user_id = %s", (user_id,))
            conn.execute("delete from auth.users where id = %s", (user_id,))


class IsolatedSettings(Settings):
    """넘긴 값만 쓰는 설정. `apps/api/.env`·환경 변수를 읽지 않는다.

    `Settings.model_validate`는 넘기지 않은 필드를 `.env`에서 채운다. 로컬 `.env`의
    `SUPABASE_URL`·`SUPABASE_SECRET_KEY`·`SUPABASE_STORAGE_PUBLIC_URL`이 "Storage 설정 없음"·
    서명 URL 주소를 바꾸지 않게 한다(CI에는 .env가 없어 드러나지 않았다).
    """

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


def settings_for(api_login: ApiLogin, supabase_url: str | None = SUPABASE_URL) -> Settings:
    return IsolatedSettings.model_validate(
        {
            "database_url": SecretStr(api_login.url),
            "supabase_url": supabase_url,
            "supabase_secret_key": SecretStr(SECRET_KEY) if SECRET_KEY else None,
            "cors_allowed_origins": "",
        }
    )


@dataclass
class Env:
    client: TestClient
    store_id: str
    region_id: str
    migration_connect: Connect
    api_login: ApiLogin
    user_id: uuid.UUID
    collections: list[str] = field(default_factory=list[str])

    # ── 요청 ──

    def create(
        self, count: int = 1, kind: str = "RECEIPT", key: str | None = None, **body: object
    ) -> httpx2.Response:
        payload: dict[str, object] = {
            "collection_type": kind,
            "store_id": self.store_id,
            "image_count": count,
            "idempotency_key": key or f"t11:{secrets.token_hex(8)}",
        }
        payload.update(body)
        r = self.client.post(C, json=payload)
        if r.status_code in (200, 201):
            self.collections.append(r.json()["collection"]["id"])
        return r

    def created(self, count: int = 1, kind: str = "RECEIPT") -> dict[str, Any]:
        r = self.create(count, kind)
        assert r.status_code == 201, r.text
        return cast(dict[str, Any], r.json())

    def attempt(self, iid: str) -> str:
        """슬롯의 현재 시도(upload_id). 없는 슬롯이면 임의 값."""
        with self.migration_connect() as conn:
            row = conn.execute(
                "select upload_id from app.collection_images where id = %s", (iid,)
            ).fetchone()
        return str(row[0]) if row else str(uuid.uuid4())

    def verify(self, cid: str, iid: str, attempt: str | None = None) -> httpx2.Response:
        """`attempt`를 주지 않으면 지금 슬롯의 현재 시도를 검증한다."""
        body = {"attempt_id": attempt or self.attempt(iid)}
        return self.client.post(f"{C}/{cid}/images/{iid}/verify", json=body)

    def replace(self, cid: str, iid: str, attempt: str | None = None) -> httpx2.Response:
        body = {"replace": True, "attempt_id": attempt or self.attempt(iid)}
        return self.client.post(f"{C}/{cid}/images/{iid}/upload-url", json=body)

    def upload(self, upload: dict[str, Any], data: bytes, content_type: str = "image/jpeg") -> None:
        r = put(upload["upload_url"], data, content_type)
        assert r.status_code == 200, r.status_code

    def uploaded(self, data: bytes, content_type: str = "image/jpeg") -> tuple[str, str]:
        """이미지 1장 수집을 만들고 올려 검증까지. (수집 id, 이미지 id)."""
        body = self.created()
        cid, slot = body["collection"]["id"], body["uploads"][0]
        self.upload(slot, data, content_type)
        r = self.verify(cid, slot["image_id"])
        assert r.status_code == 200, r.text
        return cid, slot["image_id"]

    def image_row(self, iid: str) -> dict[str, Any]:
        with self.migration_connect() as conn:
            row = conn.execute(
                f"select {repository.IMAGE_COLUMNS} from app.collection_images where id = %s",
                (iid,),
            ).fetchone()
        assert row is not None
        names = [c.strip() for c in repository.IMAGE_COLUMNS.split(",")]
        return dict(zip(names, row, strict=True))

    @contextmanager
    def storage_override(self, storage: Storage) -> Generator[None]:
        app = cast(Any, self.client.app)
        app.dependency_overrides[get_storage] = lambda: storage
        try:
            yield
        finally:
            del app.dependency_overrides[get_storage]


def client_for(settings: Settings, user_id: uuid.UUID) -> TestClient:
    app = create_app(settings)
    app.dependency_overrides[require_admin] = lambda: AdminUser(user_id, "수집 담당")
    return TestClient(app)


def delete_published(conn: psycopg.Connection[tuple[object, ...]], stores: list[str]) -> None:
    """공개(T17)가 만든 것: 가격 → 행사 → 출처 → 마트별 상품, 공개 요청."""
    while conn.execute(  # 정정 체인은 RESTRICT라 끝부터
        "delete from app.price_records p where p.store_id = any(%s::uuid[]) and not exists"
        " (select 1 from app.price_records c where c.supersedes_id = p.id)",
        (stores,),
    ).rowcount:
        pass
    for statement in (
        "delete from app.promotions where store_id = any(%s::uuid[])",
        "delete from app.price_sources where store_id = any(%s::uuid[])",
        "delete from app.store_products where store_id = any(%s::uuid[])",
        "delete from app.collection_publications where collection_id in"
        " (select id from app.collections where store_id = any(%s::uuid[]))",
    ):
        conn.execute(statement, (stores,))


def _cleanup(conn: psycopg.Connection[tuple[object, ...]], store_id: str, region_id: str) -> None:
    ids = [
        str(r[0])
        for r in conn.execute(
            "select id from app.collections where store_id = %s", (store_id,)
        ).fetchall()
    ]
    paths: list[str] = []
    for cid in ids:
        paths += collection_objects(cid)
    real_storage().delete(paths)
    delete_published(conn, [store_id])
    # T13 추출 후보·T14a 사용 기록·시도(FK restrict)부터 지운다. 수집 → 시도 FK는 지연 검사라
    # 같은 트랜잭션에서 수집까지 지우면 된다
    conn.execute("delete from app.review_logs where collection_id = any(%s::uuid[])", (ids,))
    conn.execute("delete from app.collection_items where collection_id = any(%s::uuid[])", (ids,))
    # 지우는 사용 기록이 월 원장에 더한 금액(열린 예약·정산액)을 되돌린다. 그러지 않으면 테스트가
    # 이번 달 원장에 기록 없는 금액을 남겨 "원장 = 모델별 합계"(5.15)가 공유 DB에서 깨진다
    conn.execute(
        "update app.ai_budget_months m set reserved_micro = m.reserved_micro - d.reserved,"
        " used_micro = m.used_micro - d.used from (select u.budget_month,"
        " coalesce(sum(u.reserved_micro) filter (where u.status in ('RESERVED', 'APPROVED')), 0)"
        " as reserved,"
        " coalesce(sum(u.cost_micro) filter (where u.status = 'SETTLED'), 0) as used"
        " from app.ai_usage_logs u join app.extraction_attempts a on a.id = u.attempt_id"
        " where a.collection_id = any(%s::uuid[]) group by u.budget_month) d"
        " where m.month = d.budget_month",
        (ids,),
    )
    conn.execute(
        "delete from app.ai_usage_logs where attempt_id in (select id from app.extraction_attempts"
        " where collection_id = any(%s::uuid[]))",
        (ids,),
    )
    conn.execute(
        "delete from app.extraction_attempts where collection_id = any(%s::uuid[])", (ids,)
    )
    conn.execute("delete from app.collection_images where collection_id = any(%s::uuid[])", (ids,))
    conn.execute("delete from app.collections where id = any(%s::uuid[])", (ids,))
    conn.execute("delete from app.stores where id = %s", (store_id,))
    conn.execute("delete from app.regions where id = %s", (region_id,))


@pytest.fixture
def env(api_login: ApiLogin, migration_connect: Connect, collector: uuid.UUID) -> Iterator[Env]:
    tag = secrets.token_hex(4)
    with migration_connect() as conn:
        region = conn.execute(
            "insert into app.regions (code, name) values (%s, %s) returning id",
            (f"t11-{tag}", f"수집지역{tag}"),
        ).fetchone()
        assert region
        store = conn.execute(
            "insert into app.stores (region_id, name) values (%s, %s) returning id",
            (region[0], f"수집마트{tag}"),
        ).fetchone()
        assert store
    region_id, store_id = str(region[0]), str(store[0])
    try:
        with client_for(settings_for(api_login), collector) as client:
            yield Env(client, store_id, region_id, migration_connect, api_login, collector)
    finally:
        with migration_connect() as conn:
            _cleanup(conn, store_id, region_id)


def err(r: httpx2.Response) -> tuple[int, str, str | None]:
    body = r.json()["error"]
    details = body["details"]
    return r.status_code, body["code"], details[0]["type"] if details else None


# ═════════════════════════════ 생성 ═════════════════════════════


def test_create_returns_slots_and_signed_urls(env: Env) -> None:
    body = env.created(3, "FLYER")
    col = body["collection"]
    assert col["status"] == "UPLOADING" and col["collection_type"] == "FLYER"
    assert col["image_count"] == 3 and col["verified_count"] == 0
    assert col["created_by_name"] == "수집 담당" and col["store_id"] == env.store_id
    assert col["review_completed_at"] is None and col["originals_delete_after"] is None
    assert [i["position"] for i in col["images"]] == [1, 2, 3]
    assert all(i["status"] == "PENDING" and i["sha256"] is None for i in col["images"])
    assert [u["position"] for u in body["uploads"]] == [1, 2, 3]
    for upload, image in zip(body["uploads"], col["images"], strict=True):
        assert upload["image_id"] == image["id"]
        row = env.image_row(image["id"])
        assert upload["upload_url"].startswith(f"{SUPABASE_URL}/storage/v1/object/upload/sign/")
        assert f"/{BUCKET}/{row['original_path']}?token=" in upload["upload_url"]
        assert row["original_path"] == f"originals/{col['id']}/{image['id']}/{row['upload_id']}"


@pytest.mark.parametrize("count", [0, 11, "3", 2.0])
def test_image_count_bounds(env: Env, count: object) -> None:
    assert err(env.create(count=count))[:2] == (422, "VALIDATION_ERROR")  # pyright: ignore[reportArgumentType]


def test_ten_images_is_the_maximum(env: Env) -> None:
    body = env.created(10)
    assert len(body["uploads"]) == 10 and len(body["collection"]["images"]) == 10
    for slot in body["uploads"]:
        env.upload(slot, jpeg())
        assert env.verify(body["collection"]["id"], slot["image_id"]).status_code == 200
    r = env.client.post(f"{C}/{body['collection']['id']}/finalize")
    assert r.status_code == 200 and r.json()["verified_count"] == 10


def test_unknown_or_inactive_store(env: Env) -> None:
    assert err(env.create(store_id=str(uuid.uuid4()))) == (422, "VALIDATION_ERROR", "missing")
    with env.migration_connect() as conn:
        conn.execute("update app.regions set active = false where id = %s", (env.region_id,))
    assert err(env.create()) == (422, "VALIDATION_ERROR", "inactive")


def test_unknown_fields_and_types_rejected(env: Env) -> None:
    assert env.create(kind="MANUAL").status_code == 422
    assert (
        env.create(filename="영수증_홍길동.jpg").status_code == 422
    )  # 원래 파일 이름을 받지 않는다
    assert env.create(key="short").status_code == 422


def test_idempotent_retry_reissues_urls(env: Env) -> None:
    key = f"t11:{secrets.token_hex(8)}"
    first = env.create(2, key=key)
    assert first.status_code == 201
    again = env.create(2, key=key)
    assert again.status_code == 200
    assert again.json()["collection"]["id"] == first.json()["collection"]["id"]
    assert len(again.json()["uploads"]) == 2
    assert err(env.create(3, key=key)) == (409, "CONFLICT", "idempotency_mismatch")
    assert err(env.create(2, kind="FLYER", key=key)) == (409, "CONFLICT", "idempotency_mismatch")


# ═════════════════════════════ 검증 ═════════════════════════════


@pytest.mark.parametrize(
    ("make", "content_type", "fmt"),
    [
        (jpeg, "image/jpeg", "JPEG"),
        (png, "image/png", "PNG"),
        (webp, "image/webp", "WEBP"),
        (HEIC.read_bytes, "image/heic", "HEIC"),
    ],
)
def test_each_allowed_format_verifies(
    env: Env, make: Callable[[], bytes], content_type: str, fmt: str
) -> None:
    data = make()
    cid, iid = env.uploaded(data, content_type)
    image = env.client.get(f"{C}/{cid}").json()["images"][0]
    assert image["status"] == "VERIFIED" and image["format"] == fmt
    assert image["byte_size"] == len(data) and image["last_rejection"] is None
    import hashlib

    assert image["sha256"] == hashlib.sha256(data).hexdigest()
    row = env.image_row(iid)
    assert row["display_path"] == f"display/{cid}/{iid}/{row['upload_id']}.jpg"
    assert sorted(collection_objects(cid)) == sorted([row["original_path"], row["display_path"]])


def test_rotation_applied_and_gps_only_in_original(env: Env) -> None:
    data = with_gps_and_rotation()
    cid, iid = env.uploaded(data)
    image = env.client.get(f"{C}/{cid}").json()["images"][0]
    assert (image["width"], image["height"]) == (80, 120)  # 회전 적용 뒤 크기

    display = env.client.get(f"{C}/{cid}/images/{iid}/content")
    assert display.status_code == 200
    shown = Image.open(io.BytesIO(display.content))
    assert shown.format == "JPEG" and shown.size == (80, 120)
    assert dict(shown.getexif()) == {}
    assert b"Exif" not in display.content and b"GPS" not in display.content
    assert "xmp" not in shown.info and "exif" not in shown.info

    original = env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": "original"})
    assert original.status_code == 200
    assert original.content == data  # 받은 그대로(2026-12-14 사용자 결정)
    assert Image.open(io.BytesIO(original.content)).getexif().get_ifd(0x8825)[1] == "N"


def test_display_is_capped_at_4096(env: Env) -> None:
    big = encode(picture(5000, 1000), "PNG")
    cid, iid = env.uploaded(big, "image/png")
    shown = Image.open(io.BytesIO(env.client.get(f"{C}/{cid}/images/{iid}/content").content))
    assert shown.size == (4096, 819)
    image = env.client.get(f"{C}/{cid}").json()["images"][0]
    assert (image["width"], image["height"]) == (5000, 1000)


def _rejects(env: Env, data: bytes, expected: tuple[int, str, str], content_type: str) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    before = env.image_row(slot["image_id"])
    env.upload(slot, data, content_type)
    assert err(env.verify(cid, slot["image_id"])) == expected
    after = env.image_row(slot["image_id"])
    # 거부된 객체는 지우고 새 업로드 시도로 바꾼다(contract 5.5.2절)
    assert after["status"] == "PENDING" and after["upload_id"] != before["upload_id"]
    assert after["last_rejection"] == expected[2]
    assert collection_objects(cid) == []
    # 새 URL로 정상 이미지를 올리면 통과한다
    again = env.client.post(f"{C}/{cid}/images/{slot['image_id']}/upload-url")
    assert again.status_code == 200
    assert f"/{after['original_path']}?token=" in again.json()["upload_url"]
    env.upload(again.json(), jpeg())
    assert env.verify(cid, slot["image_id"]).status_code == 200


def test_disguised_gif_rejected(env: Env) -> None:
    gif = encode(picture(), "GIF")
    _rejects(env, gif, (415, "UNSUPPORTED_MEDIA_TYPE", "unsupported_format"), "image/jpeg")


def test_pdf_named_as_image_rejected(env: Env) -> None:
    pdf = b"%PDF-1.7\n" + secrets.token_bytes(64)
    _rejects(env, pdf, (415, "UNSUPPORTED_MEDIA_TYPE", "unsupported_format"), "image/png")


def test_png_body_behind_jpeg_magic_rejected(env: Env) -> None:
    fake = b"\xff\xd8\xff" + png()
    _rejects(env, fake, (422, "VALIDATION_ERROR", "undecodable"), "image/jpeg")


@pytest.mark.parametrize("make", [jpeg, png, webp])
def test_truncated_files_rejected(env: Env, make: Callable[[], bytes]) -> None:
    data = make()
    _rejects(env, data[: len(data) // 2], (422, "VALIDATION_ERROR", "undecodable"), "image/jpeg")


def test_truncated_heic_rejected(env: Env) -> None:
    data = HEIC.read_bytes()
    _rejects(env, data[:300], (422, "VALIDATION_ERROR", "undecodable"), "image/heic")


def test_decompression_bomb_rejected_before_decode(env: Env) -> None:
    bomb = encode(Image.new("1", (10000, 5001)), "PNG")  # 50,010,000 픽셀, 수 KB
    assert len(bomb) < 20_000
    _rejects(env, bomb, (413, "PAYLOAD_TOO_LARGE", "too_many_pixels"), "image/png")


def test_pixel_limit_boundary_accepted(env: Env) -> None:
    exact = encode(Image.new("1", (10000, 5000)), "PNG")  # 정확히 50,000,000 픽셀
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, exact, "image/png")
    r = env.verify(cid, slot["image_id"])
    assert r.status_code == 200, r.text
    assert (r.json()["width"], r.json()["height"]) == (10000, 5000)


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_animated_images_rejected(env: Env, fmt: str) -> None:
    out = io.BytesIO()
    picture().save(out, fmt, save_all=True, append_images=[picture()])
    content_type = "image/png" if fmt == "PNG" else "image/webp"
    _rejects(env, out.getvalue(), (415, "UNSUPPORTED_MEDIA_TYPE", "animated"), content_type)


def test_size_boundary(env: Env) -> None:
    body = env.created(2)
    cid, exact, over = body["collection"]["id"], body["uploads"][0], body["uploads"][1]
    env.upload(exact, padded_jpeg(MAX))
    r = env.verify(cid, exact["image_id"])
    assert r.status_code == 200 and r.json()["byte_size"] == MAX == 15_728_640
    # 1바이트 넘으면 버킷(file_size_limit)이 업로드부터 막는다
    rejected = put(over["upload_url"], padded_jpeg(MAX + 1))
    assert _storage_failure(rejected) == (400, "413", "Payload too large")
    assert err(env.verify(cid, over["image_id"])) == (409, "CONFLICT", "not_uploaded")


def _storage_failure(r: httpx2.Response) -> tuple[int, str | None, str | None]:
    body = cast(dict[str, Any], r.json())
    return r.status_code, body.get("statusCode"), body.get("error")


def test_storage_upload_failures_report_status_in_body(env: Env) -> None:
    """로컬 Storage(storage-api v1.106.5)는 업로드 실패를 모두 HTTP 400으로 답하고 원인은 본문
    statusCode에 있다(contract 5.5.2절 "웹 업로드 규칙"). 웹은 본문 값으로 분기한다."""
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    url = slot["upload_url"]
    tampered = url[:-3] + ("aaa" if not url.endswith("aaa") else "bbb")
    assert _storage_failure(put(tampered, jpeg())) == (400, "400", "InvalidJWT")
    assert _storage_failure(put(url, jpeg(), "text/plain")) == (400, "415", "invalid_mime_type")
    assert _storage_failure(put(url, padded_jpeg(MAX + 1))) == (400, "413", "Payload too large")
    env.upload(slot, jpeg())
    assert _storage_failure(put(url, jpeg())) == (400, "409", "Duplicate")
    assert len(collection_objects(cid)) == 1


@pytest.mark.parametrize("origin", ["http://127.0.0.1:3000", "http://localhost:3000"])
def test_browser_preflight_for_signed_put_is_allowed(env: Env, origin: str) -> None:
    url = env.created()["uploads"][0]["upload_url"]
    assert_test_storage(url)
    r = httpx2.options(
        url,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type",
        },
        timeout=10,
    )
    assert r.status_code in (200, 204)
    assert r.headers["access-control-allow-origin"] in ("*", origin)
    assert "PUT" in r.headers["access-control-allow-methods"]
    assert "content-type" in r.headers["access-control-allow-headers"].lower()
    # 실패 응답에도 CORS 헤더가 있어 브라우저가 본문(statusCode)을 읽을 수 있다
    failed = httpx2.put(url[:-3] + "zzz", content=b"x", headers={"Origin": origin}, timeout=10)
    assert failed.headers["access-control-allow-origin"] in ("*", origin)


def test_oversized_object_rejected_by_api_too(env: Env) -> None:
    """버킷 한도가 바뀌어도 API가 15MiB 초과를 막는다(내려받다가 끊음)."""

    class Oversized(Faulty):
        def download(self, path: str, max_bytes: int) -> bytes | None:
            assert max_bytes == MAX
            raise TooLarge

    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    with env.storage_override(Oversized(real_storage())):
        assert err(env.verify(cid, slot["image_id"])) == (
            413,
            "PAYLOAD_TOO_LARGE",
            "file_too_large",
        )
    assert env.image_row(slot["image_id"])["last_rejection"] == "file_too_large"
    assert collection_objects(cid) == []


def test_download_stops_at_limit() -> None:
    storage = real_storage()
    path = f"probe/t11-{secrets.token_hex(6)}"
    storage.upload(path, b"x" * 5000, "image/jpeg")
    try:
        with pytest.raises(TooLarge):
            storage.download(path, 4999)
        assert storage.download(path, 5000) == b"x" * 5000
        assert storage.download(f"{path}-missing", 10) is None
    finally:
        storage.delete([path])
    assert list_objects(path) == []


def test_verify_before_upload_and_reupload_blocked(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    assert err(env.verify(cid, slot["image_id"])) == (409, "CONFLICT", "not_uploaded")
    env.upload(slot, jpeg())
    # upsert 없는 토큰이라 같은 URL로 덮어쓸 수 없다(검증 끝난 원본 보호)
    assert _storage_failure(put(slot["upload_url"], jpeg()))[1] == "409"
    first = env.verify(cid, slot["image_id"])
    second = env.verify(cid, slot["image_id"])
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert err(env.client.post(f"{C}/{cid}/images/{slot['image_id']}/upload-url")) == (
        409,
        "CONFLICT",
        "already_verified",
    )


# ═════════════════════════════ 중복 ═════════════════════════════


def test_duplicate_across_collections(env: Env) -> None:
    data = jpeg()
    first_cid, first_iid = env.uploaded(data)
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, data)
    r = env.verify(cid, slot["image_id"])
    assert err(r) == (409, "CONFLICT", "duplicate_image")
    detail = r.json()["error"]["details"][0]
    assert detail["existing_collection_id"] == first_cid
    assert detail["existing_image_id"] == first_iid
    assert collection_objects(cid) == []  # 거부된 객체는 지운다

    # 첫 수집을 취소하면 같은 이미지를 다시 받는다
    assert env.client.post(f"{C}/{first_cid}/cancel").status_code == 200
    again = env.client.post(f"{C}/{cid}/images/{slot['image_id']}/upload-url").json()
    env.upload(again, data)
    assert env.verify(cid, slot["image_id"]).status_code == 200


def test_duplicate_within_one_collection(env: Env) -> None:
    data = png()
    body = env.created(2)
    cid, a, b = body["collection"]["id"], body["uploads"][0], body["uploads"][1]
    env.upload(a, data, "image/png")
    env.upload(b, data, "image/png")
    assert env.verify(cid, a["image_id"]).status_code == 200
    r = env.verify(cid, b["image_id"])
    assert err(r) == (409, "CONFLICT", "duplicate_image")
    assert r.json()["error"]["details"][0]["existing_collection_id"] == cid


def test_duplicate_race_is_blocked_by_unique_index(env: Env) -> None:
    """앞선 중복 조회를 통과한 뒤 다른 검증이 먼저 커밋하면 DB 고유 인덱스가 막는다."""
    data = jpeg()
    first, second = env.created(), env.created()
    env.upload(first["uploads"][0], data)
    env.upload(second["uploads"][0], data)

    def other_verifies_first() -> None:
        faulty.before_upload = None
        r = env.verify(first["collection"]["id"], first["uploads"][0]["image_id"])
        assert r.status_code == 200, r.text

    faulty = Faulty(real_storage(), before_upload=other_verifies_first)
    cid, iid = second["collection"]["id"], second["uploads"][0]["image_id"]
    with env.storage_override(faulty):
        r = env.verify(cid, iid)
    assert err(r) == (409, "CONFLICT", "duplicate_image")
    assert collection_objects(cid) == []  # 원본과 방금 만든 파생본 모두 지웠다


# ═════════════════════════════ 확정·취소 ═════════════════════════════


def test_finalize_requires_every_image(env: Env) -> None:
    body = env.created(2)
    cid, a, b = body["collection"]["id"], body["uploads"][0], body["uploads"][1]
    env.upload(a, jpeg())
    assert env.verify(cid, a["image_id"]).status_code == 200
    r = env.client.post(f"{C}/{cid}/finalize")
    assert err(r) == (409, "CONFLICT", "images_not_verified")
    assert r.json()["error"]["details"][0]["image_ids"] == [b["image_id"]]
    env.upload(b, jpeg())
    assert env.verify(cid, b["image_id"]).status_code == 200
    done = env.client.post(f"{C}/{cid}/finalize")
    assert done.status_code == 200 and done.json()["status"] == "UPLOADED"
    assert done.json()["uploaded_at"] is not None
    assert env.client.post(f"{C}/{cid}/finalize").json() == done.json()  # 멱등
    # 확정 뒤: 이미 검증된 이미지 재검증은 같은 결과, 취소·URL 재발급은 불가
    assert env.verify(cid, a["image_id"]).status_code == 200
    assert err(env.client.post(f"{C}/{cid}/cancel")) == (409, "CONFLICT", "not_uploading")


def test_db_refuses_uploaded_without_all_verified(env: Env) -> None:
    cid = env.created(2)["collection"]["id"]
    with env.migration_connect() as conn, pytest.raises(psycopg.errors.IntegrityError) as exc:
        conn.execute(
            "update app.collections set status = 'UPLOADED', uploaded_at = now() where id = %s",
            (cid,),
        )
    assert exc.value.diag.constraint_name == "collections_status_transition"


def test_cancel_deletes_objects_and_is_idempotent(env: Env) -> None:
    body = env.created(2)
    cid, a = body["collection"]["id"], body["uploads"][0]
    env.upload(a, jpeg())
    assert env.verify(cid, a["image_id"]).status_code == 200
    env.upload(body["uploads"][1], jpeg())  # 검증 전 객체도 지운다
    assert len(collection_objects(cid)) == 3
    r = env.client.post(f"{C}/{cid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert r.json()["cancelled_at"] is not None
    assert collection_objects(cid) == []
    assert env.client.post(f"{C}/{cid}/cancel").status_code == 200
    for path in (
        "finalize",
        f"images/{a['image_id']}/verify",
        f"images/{a['image_id']}/upload-url",
    ):
        body = {"attempt_id": env.attempt(a["image_id"])}
        r = env.client.post(f"{C}/{cid}/{path}", json=body)
        assert err(r) == (409, "CONFLICT", "not_uploading")
    assert env.client.get(f"{C}/{cid}/images/{a['image_id']}/content").status_code == 404
    assert env.image_row(a["image_id"])["released_at"] is not None


# ═════════════════════════════ 실패 순서별 잔여물 (contract 5.5.5절) ═════════════════════════════


def test_sign_failure_leaves_rows_and_retry_recovers(env: Env) -> None:
    key = f"t11:{secrets.token_hex(8)}"
    with env.storage_override(Faulty(real_storage(), fail={"sign"})):
        assert err(env.create(key=key)) == (503, "STORAGE_UNAVAILABLE", None)
    with env.migration_connect() as conn:
        row = conn.execute(
            "select id, status from app.collections where idempotency_key = %s", (key,)
        ).fetchone()
    assert row is not None and row[1] == "UPLOADING"  # 행은 남는다
    again = env.create(key=key)
    assert again.status_code == 200 and again.json()["collection"]["id"] == str(row[0])
    assert len(again.json()["uploads"]) == 1


def _public_alias(url: str) -> str:
    """테스트 Storage와 같은 포트의 다른 loopback 이름(격리 인스턴스 밖으로 나가지 않는다)."""
    parts = urlsplit(url)
    alias = {"127.0.0.1": "localhost", "localhost": "127.0.0.1"}.get(parts.hostname or "")
    host = alias or parts.hostname or ""
    return f"{parts.scheme}://{host}:{parts.port}/"


def test_upload_url_uses_public_base(env: Env) -> None:
    """서명 URL은 브라우저용 주소로 만들고, API 자신의 Storage 호출은 SUPABASE_URL로 한다."""
    assert SUPABASE_URL
    public = _public_alias(SUPABASE_URL)
    settings = settings_for(env.api_login).model_copy(
        update={"supabase_storage_public_url": public}
    )
    with client_for(settings, env.user_id) as client:
        r = client.post(
            C,
            json={
                "collection_type": "FLYER",
                "store_id": env.store_id,
                "image_count": 1,
                "idempotency_key": f"t11:{secrets.token_hex(8)}",
            },
        )
        assert r.status_code == 201, r.text
        env.collections.append(r.json()["collection"]["id"])
        url = r.json()["uploads"][0]["upload_url"]
        assert url.startswith(f"{public}storage/v1/object/upload/sign/")
        # 같은 Storage라 브라우저 주소로도 올라가고, API는 SUPABASE_URL로 내려받아 검증한다
        assert put(url, jpeg()).status_code == 200
        cid = r.json()["collection"]["id"]
        iid = r.json()["uploads"][0]["image_id"]
        attempt = r.json()["uploads"][0]["attempt_id"]
        verified = client.post(f"{C}/{cid}/images/{iid}/verify", json={"attempt_id": attempt})
        assert verified.status_code == 200


def test_unreachable_storage_is_503(env: Env) -> None:
    settings = settings_for(env.api_login, "http://127.0.0.1:9")
    with client_for(settings, env.user_id) as client:
        r = client.post(
            C,
            json={
                "collection_type": "PRICE_TAG",
                "store_id": env.store_id,
                "image_count": 1,
                "idempotency_key": f"t11:{secrets.token_hex(8)}",
            },
        )
        assert err(r) == (503, "STORAGE_UNAVAILABLE", None)
        assert "127.0.0.1:9" not in r.text


def test_missing_storage_config_is_503(env: Env) -> None:
    settings = IsolatedSettings.model_validate(
        {"database_url": SecretStr(env.api_login.url), "cors_allowed_origins": ""}
    )
    with client_for(settings, env.user_id) as client:
        r = client.post(
            C,
            json={
                "collection_type": "FLYER",
                "store_id": env.store_id,
                "image_count": 1,
                "idempotency_key": f"t11:{secrets.token_hex(8)}",
            },
        )
    assert err(r) == (503, "STORAGE_UNAVAILABLE", None)


@pytest.mark.parametrize("action", ["download", "upload"])
def test_verify_storage_failure_is_503_and_retry_works(env: Env, action: str) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    with env.storage_override(Faulty(real_storage(), fail={action})):
        assert err(env.verify(cid, slot["image_id"])) == (503, "STORAGE_UNAVAILABLE", None)
    assert env.image_row(slot["image_id"])["status"] == "PENDING"
    assert env.verify(cid, slot["image_id"]).status_code == 200


def test_db_failure_after_display_upload_retries_in_place(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())

    def broken(*_: object, **__: object) -> bool:
        raise psycopg.OperationalError("simulated")

    monkeypatch.setattr(repository, "mark_verified", broken)
    assert err(env.verify(cid, slot["image_id"])) == (503, "DATABASE_UNAVAILABLE", None)
    row = env.image_row(slot["image_id"])
    assert row["status"] == "PENDING"
    display = f"display/{cid}/{slot['image_id']}/{row['upload_id']}.jpg"
    assert display in collection_objects(cid)  # 파생본은 남았다
    monkeypatch.undo()
    assert env.verify(cid, slot["image_id"]).status_code == 200
    assert collection_objects(cid).count(display) == 1  # 같은 경로에 덮어써 쌓이지 않는다


def test_reject_with_delete_failure_still_rejects(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, b"not an image at all")
    old = env.image_row(slot["image_id"])["original_path"]
    with env.storage_override(Faulty(real_storage(), fail={"delete"})):
        assert err(env.verify(cid, slot["image_id"]))[2] == "unsupported_format"
    assert collection_objects(cid) == [old]  # 고아 객체(T14 청소 대상)
    assert env.image_row(slot["image_id"])["original_path"] != old


def test_cancel_with_delete_failure_then_retry(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    with env.storage_override(Faulty(real_storage(), fail={"delete"})):
        r = env.client.post(f"{C}/{cid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert len(collection_objects(cid)) == 1
    assert env.client.post(f"{C}/{cid}/cancel").status_code == 200
    assert collection_objects(cid) == []


def test_cancel_during_verify(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())

    def cancel_now() -> None:
        with env.migration_connect() as conn:
            conn.execute(
                "update app.collections set status = 'CANCELLED', cancelled_at = now(),"
                " cancelled_by = created_by where id = %s",
                (cid,),
            )

    with env.storage_override(Faulty(real_storage(), before_upload=cancel_now)):
        assert err(env.verify(cid, slot["image_id"])) == (409, "CONFLICT", "not_uploading")
    assert env.image_row(slot["image_id"])["status"] == "PENDING"
    row = env.image_row(slot["image_id"])
    assert row["display_path"] is None
    assert not any(p.startswith("display/") for p in collection_objects(cid))


# ═════════════════════════════ 바이트 응답 ═════════════════════════════


def test_content_headers(env: Env) -> None:
    data = png()
    cid, iid = env.uploaded(data, "image/png")
    display = env.client.get(f"{C}/{cid}/images/{iid}/content")
    original = env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": "original"})
    for r in (display, original):
        assert r.status_code == 200
        assert r.headers["cache-control"] == "private, no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["content-security-policy"] == "default-src 'none'; sandbox"
        assert r.headers["cross-origin-resource-policy"] == "same-origin"
    assert display.headers["content-type"] == "image/jpeg"
    assert display.headers["content-disposition"] == "inline"
    assert original.headers["content-type"] == "image/png"
    assert original.headers["content-disposition"] == f'attachment; filename="{iid}.png"'
    assert original.content == data


def test_content_errors(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    url = f"{C}/{cid}/images/{slot['image_id']}/content"
    assert err(env.client.get(url)) == (409, "CONFLICT", "not_verified")
    assert env.client.get(url, params={"variant": "thumbnail"}).status_code == 422
    env.upload(slot, jpeg())
    assert env.verify(cid, slot["image_id"]).status_code == 200
    # DB에는 있는데 객체가 없으면(보관 기한 삭제 뒤 포함) 404
    real_storage().delete([env.image_row(slot["image_id"])["display_path"]])
    assert env.client.get(url).status_code == 404
    with env.storage_override(Faulty(real_storage(), fail={"open"})):
        assert err(env.client.get(url, params={"variant": "original"}))[:2] == (
            503,
            "STORAGE_UNAVAILABLE",
        )


# ═════════════════════════════ 조회·404 ═════════════════════════════


def test_list_filters_and_cursor(env: Env) -> None:
    made = [env.created(1, kind)["collection"]["id"] for kind in ("FLYER", "RECEIPT", "FLYER")]
    params: dict[str, Any] = {"store_id": env.store_id, "limit": 2}
    first = env.client.get(C, params=params).json()
    assert [i["id"] for i in first["items"]] == made[::-1][:2]
    second = env.client.get(C, params={**params, "cursor": first["next_cursor"]}).json()
    assert [i["id"] for i in second["items"]] == [made[0]] and second["next_cursor"] is None
    flyers = env.client.get(C, params={"store_id": env.store_id, "collection_type": "FLYER"})
    assert {i["id"] for i in flyers.json()["items"]} == {made[0], made[2]}
    assert "images" not in first["items"][0]
    env.client.post(f"{C}/{made[1]}/cancel")
    cancelled = env.client.get(C, params={"store_id": env.store_id, "status": "CANCELLED"})
    assert [i["id"] for i in cancelled.json()["items"]] == [made[1]]
    assert err(env.client.get(C, params={"cursor": "%%%"}))[:2] == (400, "BAD_REQUEST")


def test_unknown_ids_are_404(env: Env) -> None:
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    other = env.created()["collection"]["id"]
    unknown = str(uuid.uuid4())
    for method, url in [
        ("GET", f"{C}/{unknown}"),
        ("POST", f"{C}/{unknown}/finalize"),
        ("POST", f"{C}/{unknown}/cancel"),
        ("POST", f"{C}/{cid}/images/{unknown}/upload-url"),
        ("POST", f"{C}/{cid}/images/{unknown}/verify"),
        ("GET", f"{C}/{cid}/images/{unknown}/content"),
        # 다른 수집의 이미지 id
        ("POST", f"{C}/{other}/images/{iid}/upload-url"),
        ("POST", f"{C}/{other}/images/{iid}/verify"),
        ("GET", f"{C}/{other}/images/{iid}/content"),
    ]:
        body = {"attempt_id": str(uuid.uuid4())} if url.endswith("/verify") else None
        r = env.client.request(method, url, json=body)
        assert err(r)[:2] == (404, "NOT_FOUND"), (method, url)


# ═════════════════════════════ 로그 ═════════════════════════════


def test_logs_have_no_tokens_paths_or_keys(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, b"garbage")
    env.verify(cid, slot["image_id"])
    with env.storage_override(Faulty(real_storage(), fail={"delete"})):
        env.upload(env.client.post(f"{C}/{cid}/images/{slot['image_id']}/upload-url").json(), b"x")
        env.verify(cid, slot["image_id"])
    # 앱 로거만 본다(테스트 자신의 HTTP 클라이언트 로그에는 PUT URL이 찍힐 수 있다)
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))
    assert SECRET_KEY and SECRET_KEY not in text
    assert "token=" not in text
    assert cid not in text and slot["image_id"] not in text
    assert "collection_image_rejected type=unsupported_format" in text


# ═════════════════════════════ 리뷰 1차 회귀 (T11 리뷰 S1·S2·S3) ═════════════════════════════


def content_bytes(env: Env, cid: str, iid: str, variant: str = "display") -> httpx2.Response:
    return env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": variant})


def test_late_verify_after_finalize_keeps_display(env: Env) -> None:
    """codex S1-2: 같은 슬롯 verify 두 건 + finalize 경합 → 둘 다 200, 파생본이 남는다."""
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    iid = slot["image_id"]
    env.upload(slot, jpeg())
    faulty = Faulty(real_storage())
    early: list[httpx2.Response] = []

    def other_verify_and_finalize() -> None:
        faulty.before_upload = None  # 먼저 끝나는 검증은 끼어들기 없이
        early.append(env.verify(cid, iid))
        early.append(env.client.post(f"{C}/{cid}/finalize"))

    faulty.before_upload = other_verify_and_finalize
    with env.storage_override(faulty):
        late = env.verify(cid, iid)
    assert [r.status_code for r in early] == [200, 200]
    assert early[1].json()["status"] == "UPLOADED"
    assert late.status_code == 200, late.text
    assert late.json()["status"] == "VERIFIED"
    assert content_bytes(env, cid, iid).status_code == 200
    assert len(collection_objects(cid)) == 2


def test_stale_duplicate_rejection_keeps_verified_original(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude-review S3-1: 중복 거부 도중 막던 수집이 취소되고 같은 이미지가 다른 검증으로 통과하면
    늦은 거부는 그 결과(200)를 주고 원본을 지우지 않는다."""
    data = jpeg()
    holder_cid, _ = env.uploaded(data)
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    iid = slot["image_id"]
    env.upload(slot, data)
    real_holder_of = repository.holder_of
    fired: list[bool] = []

    def holder_then_race(conn: Any, sha256: str, except_image: uuid.UUID) -> Any:
        found = real_holder_of(conn, sha256, except_image)
        if found is not None and not fired:
            fired.append(True)
            assert env.client.post(f"{C}/{holder_cid}/cancel").status_code == 200
            assert env.verify(cid, iid).status_code == 200
        return found

    monkeypatch.setattr(repository, "holder_of", holder_then_race)
    late = env.verify(cid, iid)
    monkeypatch.undo()
    assert fired
    assert late.status_code == 200, late.text
    assert env.image_row(iid)["status"] == "VERIFIED"
    original = content_bytes(env, cid, iid, "original")
    assert original.status_code == 200 and original.content == data
    assert content_bytes(env, cid, iid).status_code == 200


def test_verify_replaced_mid_flight_cleans_its_display(env: Env) -> None:
    """검증 도중 슬롯이 replace되면 409 attempt_mismatch, 옛 시도의 파생본을 남기지 않는다."""
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    iid = slot["image_id"]
    env.upload(slot, jpeg())
    faulty = Faulty(real_storage())

    def replace_now() -> None:
        faulty.before_upload = None
        r = env.replace(cid, iid)
        assert r.status_code == 200 and r.json()["uploaded"] is False

    faulty.before_upload = replace_now
    with env.storage_override(faulty):
        assert err(env.verify(cid, iid)) == (409, "CONFLICT", "attempt_mismatch")
    assert collection_objects(cid) == []
    assert env.image_row(iid)["status"] == "PENDING"


# ── 이어 올리기 세 경계 (codex S1-3, claude-review 웹 S2-2) ──


def test_resume_after_put_before_verify(env: Env) -> None:
    key = f"t11:{secrets.token_hex(8)}"
    first = env.create(key=key)
    assert first.status_code == 201
    cid, slot = first.json()["collection"]["id"], first.json()["uploads"][0]
    iid = slot["image_id"]
    data = jpeg()
    env.upload(slot, data)
    # upload-url: 503이 아니라 "이미 올라감"
    r = env.client.post(f"{C}/{cid}/images/{iid}/upload-url")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "image_id": iid,
        "position": 1,
        "attempt_id": slot["attempt_id"],
        "uploaded": True,
        "upload_url": None,
        "expires_at": None,
    }
    # 같은 키 생성 재요청도 같은 안내
    again = env.create(key=key)
    assert again.status_code == 200
    assert [(u["image_id"], u["uploaded"], u["upload_url"]) for u in again.json()["uploads"]] == [
        (iid, True, None)
    ]
    verified = env.verify(cid, iid)
    assert verified.status_code == 200
    assert verified.json()["sha256"] == hashlib.sha256(data).hexdigest()


def test_resume_after_lost_verify_response(env: Env) -> None:
    key = f"t11:{secrets.token_hex(8)}"
    first = env.create(key=key)
    cid, slot = first.json()["collection"]["id"], first.json()["uploads"][0]
    iid = slot["image_id"]
    env.upload(slot, jpeg())
    assert env.verify(cid, iid).status_code == 200  # 응답을 못 받았다고 치고 다시 들어온다
    assert err(env.client.post(f"{C}/{cid}/images/{iid}/upload-url")) == (
        409,
        "CONFLICT",
        "already_verified",
    )
    again = env.create(key=key)
    assert again.status_code == 200 and again.json()["uploads"] == []
    assert env.verify(cid, iid).status_code == 200


def test_resume_without_object(env: Env) -> None:
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    r = env.client.post(f"{C}/{cid}/images/{iid}/upload-url")
    assert r.status_code == 200
    assert r.json()["uploaded"] is False and r.json()["upload_url"]
    assert err(env.verify(cid, iid)) == (409, "CONFLICT", "not_uploaded")


def test_replace_switches_to_newly_chosen_file(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    iid = slot["image_id"]
    env.upload(slot, jpeg())
    old_path = env.image_row(iid)["original_path"]
    r = env.replace(cid, iid)
    assert r.status_code == 200, r.text
    assert r.json()["uploaded"] is False
    row = env.image_row(iid)
    assert row["original_path"] != old_path and row["last_rejection"] is None
    assert collection_objects(cid) == []  # 옛 원본은 지웠다
    chosen = png()
    env.upload(r.json(), chosen, "image/png")
    verified = env.verify(cid, iid)
    assert verified.status_code == 200
    assert verified.json()["sha256"] == hashlib.sha256(chosen).hexdigest()
    assert content_bytes(env, cid, iid, "original").content == chosen
    # 검증된 슬롯은 바꿀 수 없다
    assert err(env.replace(cid, iid)) == (
        409,
        "CONFLICT",
        "already_verified",
    )


def test_upload_url_body_is_strict(env: Env) -> None:
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    r = env.client.post(f"{C}/{cid}/images/{iid}/upload-url", json={"replace": "yes"})
    assert r.status_code == 422
    r = env.client.post(f"{C}/{cid}/images/{iid}/upload-url", json={"filename": "a.jpg"})
    assert r.status_code == 422
    # replace에는 바꾸려는 시도가 필요하다
    r = env.client.post(f"{C}/{cid}/images/{iid}/upload-url", json={"replace": True})
    assert r.status_code == 422
    # verify에도 시도가 필요하다
    assert env.client.post(f"{C}/{cid}/images/{iid}/verify").status_code == 422
    r = env.client.post(f"{C}/{cid}/images/{iid}/verify", json={"attempt_id": "x"})
    assert r.status_code == 422


# ── MPO·ICC (claude-review S2-1·S3-3) ──


def mpo_jpeg() -> bytes:
    """MPF(APP2)에 보조 이미지가 든 일반 JPEG(카메라 미리보기와 같은 구조)."""
    main = picture(300, 200)
    out = io.BytesIO()
    main.save(out, "MPO", save_all=True, append_images=[picture(60, 40)])
    return out.getvalue()


def test_mpo_jpeg_is_accepted(env: Env) -> None:
    data = mpo_jpeg()
    assert data.startswith(b"\xff\xd8\xff")
    with Image.open(io.BytesIO(data)) as probe:
        assert getattr(probe, "n_frames", 1) == 2
    cid, iid = env.uploaded(data)
    row = env.image_row(iid)
    assert (row["format"], row["width"], row["height"]) == ("JPEG", 300, 200)
    assert len(collection_objects(cid)) == 2


def fake_icc(space: bytes) -> bytes:
    header = bytearray(128)
    header[0:4] = (128).to_bytes(4, "big")
    header[12:16] = b"mntr"
    header[16:20] = space
    header[36:40] = b"acsp"
    return bytes(header)


@pytest.mark.parametrize(
    ("mode", "space", "kept"),
    [("RGB", b"RGB ", True), ("CMYK", b"CMYK", False), ("L", b"GRAY", False)],
)
def test_display_keeps_only_rgb_icc(mode: str, space: bytes, kept: bool) -> None:
    image = Image.new(mode, (40, 30))
    data = encode(image, "JPEG", icc_profile=fake_icc(space))
    result = images.inspect(data)
    with Image.open(io.BytesIO(result.display_jpeg)) as display:
        assert display.mode == "RGB"
        icc = display.info.get("icc_profile")
    assert (icc == fake_icc(space)) if kept else (icc is None)


# ── 디코드 자원 (claude-review S3-2) ──


def test_verify_busy_when_slots_are_taken(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    monkeypatch.setattr(service, "VERIFY_WAIT_SECONDS", 0.05)
    held = [service._VERIFY_SLOTS.acquire(timeout=1) for _ in range(service.VERIFY_CONCURRENCY)]  # pyright: ignore[reportPrivateUsage]
    try:
        r = env.verify(cid, slot["image_id"])
    finally:
        for ok in held:
            if ok:
                service._VERIFY_SLOTS.release()  # pyright: ignore[reportPrivateUsage]
    assert all(held)
    assert r.status_code == 503 and r.json()["error"]["code"] == "VERIFY_BUSY"
    assert r.headers["retry-after"] == "5"
    assert env.image_row(slot["image_id"])["status"] == "PENDING"
    assert env.verify(cid, slot["image_id"]).status_code == 200  # 비면 다시 된다


def test_verify_busy_when_decoder_is_taken(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    monkeypatch.setattr(images, "DECODE_WAIT_SECONDS", 0.05)
    lock = images._DECODE_LOCK  # pyright: ignore[reportPrivateUsage]
    assert lock.acquire(timeout=1)
    try:
        r = env.verify(cid, slot["image_id"])
    finally:
        lock.release()
    assert r.status_code == 503 and r.json()["error"]["code"] == "VERIFY_BUSY"
    assert len(collection_objects(cid)) == 1  # 원본은 그대로(거부 아님)


def test_heic_decoder_has_fixed_libheif() -> None:
    """CVE-2026-84383(libheif 1.22.0~1.23.1)의 수정 버전 1.23.2 이상이 로드된다(CI x64 포함)."""
    import pillow_heif  # pyright: ignore[reportMissingTypeStubs]

    info = cast(dict[str, Any], pillow_heif.libheif_info())  # pyright: ignore[reportUnknownMemberType]
    version = tuple(int(x) for x in str(info["libheif"]).split(".")[:3])
    assert version >= (1, 23, 2), info["libheif"]


# ── 취소 응답·선언 (codex S3-1) ──


def test_cancel_reports_object_deletion(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    with env.storage_override(Faulty(real_storage(), fail={"delete"})):
        failed = env.client.post(f"{C}/{cid}/cancel")
    assert failed.status_code == 200 and failed.json()["status"] == "CANCELLED"
    assert failed.json()["objects_deleted"] is False
    assert len(collection_objects(cid)) == 1
    retried = env.client.post(f"{C}/{cid}/cancel")
    assert retried.status_code == 200 and retried.json()["objects_deleted"] is True
    assert collection_objects(cid) == []


def test_cancel_without_storage_config_is_503(env: Env) -> None:
    body = env.created()
    cid = body["collection"]["id"]
    settings = settings_for(env.api_login, None)
    with client_for(settings, env.user_id) as client:
        r = client.post(f"{C}/{cid}/cancel")
    assert r.status_code == 503 and r.json()["error"]["code"] == "STORAGE_UNAVAILABLE"
    assert env.client.get(f"{C}/{cid}").json()["status"] == "UPLOADING"


# ── DB 제약 (codex S2-3) ──


def _db_error(env: Env, sql: LiteralString, params: tuple[object, ...]) -> str | None:
    with env.migration_connect() as conn:
        try:
            with conn.transaction():
                conn.execute(sql, params)
        except psycopg.errors.IntegrityError as exc:
            return exc.diag.constraint_name
    return None


def test_db_requires_width_and_height_together(env: Env) -> None:
    body = env.created()
    iid = body["uploads"][0]["image_id"]
    assert (
        _db_error(env, "update app.collection_images set width = 10 where id = %s", (iid,))
        == "collection_images_pixels_range"
    )
    # PENDING → VERIFIED에서 height만 빠지면(가로만 있음) 막힌다
    body = env.created()
    cid, pending = body["collection"]["id"], body["uploads"][0]["image_id"]
    upload_id = env.image_row(pending)["upload_id"]
    assert _db_error(
        env,
        "update app.collection_images set status = 'VERIFIED', display_path = %s,"
        " format = 'JPEG', byte_size = 1, sha256 = %s, width = 10, height = null,"
        " verified_at = now() where id = %s",
        (f"display/{cid}/{pending}/{upload_id}.jpg", "0" * 64, pending),
    ) in ("collection_images_pixels_range", "collection_images_verified_consistent")


def test_db_release_follows_cancellation_only(env: Env) -> None:
    data = jpeg()
    cid, iid = env.uploaded(data)
    assert (
        _db_error(env, "update app.collection_images set released_at = now() where id = %s", (iid,))
        == "collection_images_status_rules"
    )
    # 취소 전이가 같은 트랜잭션에서 해제한다(API가 아니라 DB 규칙)
    with env.migration_connect() as conn:
        conn.execute(
            "update app.collections set status = 'CANCELLED', cancelled_at = now(),"
            " cancelled_by = created_by where id = %s",
            (cid,),
        )
    released = env.image_row(iid)["released_at"]
    assert released is not None
    assert (
        _db_error(env, "update app.collection_images set released_at = null where id = %s", (iid,))
        == "collection_images_status_rules"
    )
    # 해제됐으니 같은 바이트를 다른 수집에 올릴 수 있다
    env.uploaded(data)


def test_db_new_slot_must_be_pending_and_unreleased(env: Env) -> None:
    body = env.created(count=1)
    cid = body["collection"]["id"]
    image_id, upload_id = uuid.uuid4(), uuid.uuid4()
    path = f"originals/{cid}/{image_id}/{upload_id}"
    assert (
        _db_error(
            env,
            "insert into app.collection_images (id, collection_id, position, upload_id,"
            " original_path, released_at) values (%s, %s, 2, %s, %s, now())",
            (image_id, cid, upload_id, path),
        )
        == "collection_images_status_rules"
    )


# ═════════════════════════════ 재리뷰 1 회귀 (S1-3·S2-R1·S2-5) ═════════════════════════════


def _two_tabs(env: Env) -> tuple[str, str, dict[str, Any]]:
    """한 장 수집: 탭 1이 replace로 받은 시도(a1)·URL. (수집 id, 이미지 id, 탭 1 안내)."""
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    first = env.replace(cid, iid, body["uploads"][0]["attempt_id"])
    assert first.status_code == 200, first.text
    return cid, iid, cast(dict[str, Any], first.json())


def test_replace_before_verify_never_confirms_other_file(env: Env) -> None:
    """검증 전 교체: 탭 1이 A를 올린 뒤 탭 2가 B로 교체하면
    탭 1의 verify(a1)는 B를 확정하지 않는다."""
    cid, iid, tab1 = _two_tabs(env)
    a, b = jpeg(), png()
    env.upload(tab1, a)
    tab2 = env.replace(cid, iid, tab1["attempt_id"])
    assert tab2.status_code == 200 and tab2.json()["attempt_id"] != tab1["attempt_id"]
    env.upload(tab2.json(), b, "image/png")
    for _ in range(2):  # 재시도해도 같은 신호(자동 재검증 금지)
        assert err(env.verify(cid, iid, tab1["attempt_id"])) == (
            409,
            "CONFLICT",
            "attempt_mismatch",
        )
    assert env.image_row(iid)["status"] == "PENDING"
    assert err(env.client.post(f"{C}/{cid}/finalize"))[2] == "images_not_verified"
    # B는 B를 고른 탭(a2)만 확정한다
    verified = env.verify(cid, iid, tab2.json()["attempt_id"])
    assert verified.status_code == 200
    assert verified.json()["sha256"] == hashlib.sha256(b).hexdigest()


def test_replace_during_verify_never_confirms_other_file(env: Env) -> None:
    """검증 도중 교체(codex 재현 순서): A 검증의 파생본 저장 직전에 B 교체 PUT이 끝나면
    A 검증은 409, 다시 verify(a1)해도 409 — B가 a1 이름으로 확정되지 않는다."""
    cid, iid, tab1 = _two_tabs(env)
    a, b = jpeg(), png()
    env.upload(tab1, a)
    faulty = Faulty(real_storage())
    tab2: list[dict[str, Any]] = []

    def other_tab_replaces() -> None:
        faulty.before_upload = None
        r = env.replace(cid, iid, tab1["attempt_id"])
        assert r.status_code == 200
        tab2.append(r.json())
        env.upload(r.json(), b, "image/png")

    faulty.before_upload = other_tab_replaces
    with env.storage_override(faulty):
        assert err(env.verify(cid, iid, tab1["attempt_id"]))[2] == "attempt_mismatch"
    assert err(env.verify(cid, iid, tab1["attempt_id"]))[2] == "attempt_mismatch"
    # 이어 올리기 조회는 현재 시도(탭 2의 것)를 알려 줄 뿐, 탭 1의 시도가 아니다
    current = env.client.post(f"{C}/{cid}/images/{iid}/upload-url").json()
    assert current["uploaded"] is True and current["attempt_id"] == tab2[0]["attempt_id"]
    assert env.image_row(iid)["status"] == "PENDING"
    assert not any(p.startswith("display/") for p in collection_objects(cid))


def test_concurrent_replace_loser_gets_no_url(env: Env) -> None:
    """같은 시도를 두 탭이 동시에 replace하면 하나만 새 시도·URL을 받는다."""
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    known = body["uploads"][0]["attempt_id"]
    winner = env.replace(cid, iid, known)
    loser = env.replace(cid, iid, known)
    assert winner.status_code == 200 and winner.json()["upload_url"]
    assert err(loser) == (409, "CONFLICT", "attempt_mismatch")
    assert "upload_url" not in loser.text and winner.json()["attempt_id"] not in loser.text
    assert env.attempt(iid) == winner.json()["attempt_id"]


def test_concurrent_replace_race_inside_lock(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """두 replace가 모두 같은 시도를 읽은 상태에서 겹쳐도(잠금 직전 끼어들기) 진 쪽은 409."""
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    known = body["uploads"][0]["attempt_id"]
    real_lock = repository.lock_image
    other: list[httpx2.Response] = []
    fired: list[bool] = []

    def interleave(conn: Any, collection_id: uuid.UUID, image_id: uuid.UUID) -> Any:
        if not fired:
            fired.append(True)  # 끼어든 요청 자신은 다시 끼어들지 않는다
            other.append(env.replace(cid, iid, known))  # 다른 탭이 먼저 커밋
        return real_lock(conn, collection_id, image_id)

    monkeypatch.setattr(repository, "lock_image", interleave)
    mine = env.replace(cid, iid, known)
    monkeypatch.undo()
    assert other[0].status_code == 200
    assert err(mine) == (409, "CONFLICT", "attempt_mismatch")
    assert env.attempt(iid) == other[0].json()["attempt_id"]


def test_replace_after_cancel_issues_nothing(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """S2-R1: replace가 잠그기 직전에 취소가 끝나면 409 not_uploading, 경로 그대로, URL 없음."""
    body = env.created()
    cid, iid = body["collection"]["id"], body["uploads"][0]["image_id"]
    before = env.image_row(iid)
    real_lock = repository.lock_collection
    cancelled: list[httpx2.Response] = []
    fired: list[bool] = []

    def cancel_first(conn: Any, collection_id: uuid.UUID, mode: str) -> Any:
        if not fired:
            fired.append(True)
            cancelled.append(env.client.post(f"{C}/{cid}/cancel"))
        return real_lock(conn, collection_id, mode)

    monkeypatch.setattr(repository, "lock_collection", cancel_first)
    r = env.replace(cid, iid, str(before["upload_id"]))
    monkeypatch.undo()
    assert cancelled[0].status_code == 200
    assert err(r) == (409, "CONFLICT", "not_uploading")
    assert "upload_url" not in r.text
    after = env.image_row(iid)
    assert (after["upload_id"], after["original_path"]) == (
        before["upload_id"],
        before["original_path"],
    )


def test_cancel_deletes_past_attempts_too(env: Env) -> None:
    """S2-5: replace 때 옛 원본 삭제가 실패해도 cancel은 수집 prefix 전체를 지우고,
    다 지웠을 때만 objects_deleted=true."""
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    with env.storage_override(Faulty(real_storage(), fail={"delete"})):
        replaced = env.replace(cid, slot["image_id"], slot["attempt_id"])
    assert replaced.status_code == 200
    env.upload(replaced.json(), png(), "image/png")
    assert len(collection_objects(cid)) == 2  # 옛 시도 원본이 남았다
    r = env.client.post(f"{C}/{cid}/cancel")
    assert r.status_code == 200 and r.json()["objects_deleted"] is True
    assert collection_objects(cid) == []


def test_cancel_reports_false_when_listing_fails(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    with env.storage_override(Faulty(real_storage(), fail={"list"})):
        r = env.client.post(f"{C}/{cid}/cancel")
    # 현재 경로는 지웠어도 과거 시도를 확인하지 못했으면 '삭제 완료'라 하지 않는다
    assert r.status_code == 200 and r.json()["objects_deleted"] is False
    again = env.client.post(f"{C}/{cid}/cancel")
    assert again.json()["objects_deleted"] is True
    assert collection_objects(cid) == []


@dataclass
class LateArrival(Faulty):
    """삭제 직후 같은 수집에 객체가 새로 생긴다(목록 이후 옛 토큰으로 올린 PUT 등)."""

    late_path: str = ""

    def delete(self, paths: Sequence[str]) -> None:
        self.inner.delete(paths)
        self.inner.upload(self.late_path, jpeg(), "image/jpeg")


def test_cancel_reports_false_when_objects_remain(env: Env) -> None:
    body = env.created()
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    late = f"originals/{cid}/{slot['image_id']}/{uuid.uuid4()}"
    with env.storage_override(LateArrival(real_storage(), late_path=late)):
        r = env.client.post(f"{C}/{cid}/cancel")
    assert r.status_code == 200 and r.json()["objects_deleted"] is False
    assert collection_objects(cid) == [late]
    again = env.client.post(f"{C}/{cid}/cancel")
    assert again.json()["objects_deleted"] is True
    assert collection_objects(cid) == []
