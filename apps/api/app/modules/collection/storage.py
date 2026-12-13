"""Supabase Storage 클라이언트 (T11, docs/api/contract.md 5.5.4절).

- 서버 전용 `SUPABASE_SECRET_KEY`를 `apikey` 헤더로 보낸다(웹에 넘기지 않는다)
- 버킷 `collection-images`(migration이 만든 비공개 버킷)만 다룬다
- 실패·시간 초과는 `StorageUnavailable` → 503 `STORAGE_UNAVAILABLE`
- 로그에는 동작 이름·HTTP status·예외 종류만 남긴다.
  경로(수집·이미지 id 포함)·서명 토큰·키는 남기지 않는다
- Storage는 "객체 없음"을 HTTP 400 + 본문 `statusCode: "404"`로 답한다(storage-api v1.106.5 확인)
"""

import json
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Annotated, NoReturn, Protocol, cast

import httpx2
from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.errors import DEFAULT_MESSAGES, AppError

logger = logging.getLogger(__name__)

BUCKET = "collection-images"
# 연결 3초, 읽기·쓰기는 15MiB 객체를 주고받는 시간 20초, 풀 대기 3초
TIMEOUT = httpx2.Timeout(connect=3.0, read=20.0, write=20.0, pool=3.0)
CHUNK = 64 * 1024


class StorageUnavailable(Exception):
    """Storage 호출 실패·시간 초과·예상하지 못한 응답."""


class TooLarge(Exception):
    """내려받는 객체가 상한을 넘었다(그 자리에서 끊음)."""


def storage_unavailable() -> AppError:
    return AppError(503, "STORAGE_UNAVAILABLE", DEFAULT_MESSAGES[503])


@dataclass
class ObjectStream:
    """열린 다운로드 응답. `chunks()`를 다 읽거나 `close()`를 부른다."""

    response: httpx2.Response
    client: httpx2.Client

    def chunks(self) -> Iterator[bytes]:
        try:
            yield from self.response.iter_bytes(CHUNK)
        finally:
            self.close()

    def close(self) -> None:
        self.response.close()
        self.client.close()


class Storage(Protocol):
    def sign_upload(self, path: str) -> str: ...
    def download(self, path: str, max_bytes: int) -> bytes | None: ...
    def upload(self, path: str, data: bytes, content_type: str) -> None: ...
    def delete(self, paths: Sequence[str]) -> None: ...
    def open(self, path: str) -> ObjectStream | None: ...


def _not_found(response: httpx2.Response) -> bool:
    if response.status_code == 404:
        return True
    if response.status_code != 400:
        return False
    try:
        body: object = json.loads(response.read())
    except ValueError:
        return False
    return isinstance(body, dict) and cast(dict[str, object], body).get("statusCode") == "404"


class SupabaseStorage:
    def __init__(self, base_url: str, secret_key: str, public_url: str | None = None) -> None:
        self._base = f"{base_url.rstrip('/')}/storage/v1"
        # 서명 URL은 브라우저가 쓰므로 웹이 아는 주소로 만든다(config.supabase_storage_public_url)
        self._public_base = f"{(public_url or base_url).rstrip('/')}/storage/v1"
        self._headers = {"apikey": secret_key}

    def _client(self) -> httpx2.Client:
        return httpx2.Client(timeout=TIMEOUT, headers=self._headers, follow_redirects=False)

    @staticmethod
    def _fail(action: str, exc: Exception | None = None, status: int | None = None) -> NoReturn:
        logger.warning(
            "storage_failed action=%s status=%s error_type=%s",
            action,
            status,
            type(exc).__name__ if exc else None,
        )
        raise StorageUnavailable

    def sign_upload(self, path: str) -> str:
        """upsert 없는 서명 업로드 URL(절대 주소). 수명은 Storage 설정(2시간)."""
        try:
            with self._client() as client:
                r = client.post(f"{self._base}/object/upload/sign/{BUCKET}/{path}")
        except httpx2.HTTPError as exc:
            self._fail("sign", exc)
            raise
        if r.status_code != 200:
            self._fail("sign", status=r.status_code)
        url = r.json().get("url")
        if not isinstance(url, str) or not url.startswith("/object/upload/sign/"):
            self._fail("sign", status=r.status_code)
        assert isinstance(url, str)
        return f"{self._public_base}{url}"

    def download(self, path: str, max_bytes: int) -> bytes | None:
        """객체 바이트. 없으면 None, `max_bytes`를 넘으면 그 자리에서 끊고 TooLarge."""
        try:
            with (
                self._client() as client,
                client.stream("GET", f"{self._base}/object/{BUCKET}/{path}") as r,
            ):
                if _not_found(r):
                    return None
                if r.status_code != 200:
                    self._fail("download", status=r.status_code)
                data = bytearray()
                for chunk in r.iter_bytes(CHUNK):
                    data += chunk
                    if len(data) > max_bytes:
                        raise TooLarge
                return bytes(data)
        except httpx2.HTTPError as exc:
            self._fail("download", exc)
            raise

    def upload(self, path: str, data: bytes, content_type: str) -> None:
        """서버가 만든 파생본 저장. 같은 경로면 덮어쓴다(재시도 때 쌓이지 않게)."""
        try:
            with self._client() as client:
                r = client.post(
                    f"{self._base}/object/{BUCKET}/{path}",
                    content=data,
                    headers={"content-type": content_type, "x-upsert": "true"},
                )
        except httpx2.HTTPError as exc:
            self._fail("upload", exc)
            raise
        if r.status_code != 200:
            self._fail("upload", status=r.status_code)

    def delete(self, paths: Sequence[str]) -> None:
        if not paths:
            return
        try:
            with self._client() as client:
                r = client.request(
                    "DELETE", f"{self._base}/object/{BUCKET}", json={"prefixes": list(paths)}
                )
        except httpx2.HTTPError as exc:
            self._fail("delete", exc)
            raise
        if r.status_code != 200:
            self._fail("delete", status=r.status_code)

    def open(self, path: str) -> ObjectStream | None:
        client = self._client()
        try:
            request = client.build_request("GET", f"{self._base}/object/{BUCKET}/{path}")
            r = client.send(request, stream=True)
        except httpx2.HTTPError as exc:
            client.close()
            self._fail("open", exc)
            raise
        stream = ObjectStream(r, client)
        if _not_found(r):
            stream.close()
            return None
        if r.status_code != 200:
            stream.close()
            self._fail("open", status=r.status_code)
        return stream


def get_storage(settings: Annotated[Settings, Depends(get_settings)]) -> Storage:
    if settings.supabase_url is None or settings.supabase_secret_key is None:
        logger.warning("storage_not_configured")
        raise storage_unavailable()
    return SupabaseStorage(
        settings.supabase_url,
        settings.supabase_secret_key.get_secret_value(),
        settings.supabase_storage_public_url,
    )


StorageDep = Annotated[Storage, Depends(get_storage)]
