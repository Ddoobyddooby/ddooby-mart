"""Supabase Storage 클라이언트 (T11, docs/api/contract.md 5.5.4절).

- 서버 전용 `SUPABASE_SECRET_KEY`를 `apikey` 헤더로 보낸다(웹에 넘기지 않는다)
- 버킷 `collection-images`(migration이 만든 비공개 버킷)만 다룬다
- 실패·시간 초과는 `StorageUnavailable` → 503 `STORAGE_UNAVAILABLE`
- 로그에는 동작 이름·HTTP status·예외 종류만 남긴다.
  경로(수집·이미지 id 포함)·서명 토큰·키는 남기지 않는다
- Storage는 실패를 HTTP 400 + 본문 `statusCode`(문자열)로 답한다: 객체 없음 "404", 이미 있음 "409"
  (storage-api v1.106.5 확인)
- 응답(헤더·오류 본문·스트림)과 클라이언트는 한 소유 범위에서 닫는다. 오류 본문을 읽다 끊겨도
  닫고 `StorageUnavailable`이 된다(T11 리뷰 S2-2)
"""

import json
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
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
LIST_PAGE = 1000
DELETE_BATCH = 100  # 일괄 삭제 한 요청의 경로 수(Storage 상한 1000보다 작게)


class StorageUnavailable(Exception):
    """Storage 호출 실패·시간 초과·예상하지 못한 응답."""


class TooLarge(Exception):
    """내려받는 객체가 상한을 넘었다(그 자리에서 끊음)."""


class AlreadyUploaded(Exception):
    """서명하려는 경로에 객체가 이미 있다(upsert 없는 서명은 Storage가 거절한다)."""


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
        """여러 번 불러도 된다(정상 끝·중간 끊김·응답 뒤 정리가 모두 부른다)."""
        try:
            self.response.close()
        finally:
            self.client.close()


class Storage(Protocol):
    def sign_upload(self, path: str) -> str: ...
    def download(self, path: str, max_bytes: int) -> bytes | None: ...
    def upload(self, path: str, data: bytes, content_type: str, upsert: bool = True) -> None: ...
    def delete(self, paths: Sequence[str]) -> None: ...
    def list_paths(self, prefix: str) -> list[str]: ...
    def open(self, path: str) -> ObjectStream | None: ...


@dataclass(frozen=True)
class StoredObject:
    """목록의 객체 하나. `changed_at` = 만든·바꾼 시각 중 늦은 것(없으면 None — 나이를 모름)."""

    path: str
    changed_at: datetime | None


class CleanupStorage(Protocol):
    """저장소 정리(T14b)가 쓰는 동작. 목록은 객체만(폴더 없이) 이름순, 삭제는 실제로 지운 경로."""

    def list_objects(self, prefix: str) -> Iterator[list[StoredObject]]: ...
    def remove(self, paths: Sequence[str]) -> list[str]: ...


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _changed_at(entry: dict[str, object]) -> datetime | None:
    """만든·바꾼 시각 중 늦은 것. 나이를 확정할 수 없으면 None(보류 — 지우지 않는다).

    - `created_at`이 없거나 해석할 수 없으면(시간대 없음 포함) None
    - `updated_at`이 없거나 null이면 `created_at`만 쓴다(한 번도 바뀌지 않은 객체)
    - `updated_at`이 **주어졌는데** 해석할 수 없으면 None — 최근에 바뀌었을 수 있다(리뷰 S2-1)
    """
    created = _timestamp(entry.get("created_at"))
    if created is None:
        return None
    raw_updated = entry.get("updated_at")
    if raw_updated is None:
        return created
    updated = _timestamp(raw_updated)
    if updated is None:
        return None
    return max(created, updated)


def _removed_names(body: list[object], batch: Sequence[str]) -> list[str]:
    """일괄 삭제 응답 = 지운 객체 목록. 정상 응답에서는 이미 없던 경로가 빠질 뿐이다(빈 배열도
    정상). 항목 하나라도 요청하지 않은 이름·중복·오류 항목·다른 버킷이면 응답 전체를 믿지 않는다
    (`ValueError` → 그 배치 실패: 기록·집계하지 않고 다음 실행이 다시 지운다. 리뷰 S2-2)."""
    wanted = set(batch)
    seen: set[str] = set()
    for entry in body:
        if not isinstance(entry, dict):
            raise ValueError("delete entry")
        item = cast(dict[str, object], entry)
        name = item.get("name")
        if (
            not isinstance(name, str)
            or name not in wanted
            or name in seen
            or "error" in item
            or "statusCode" in item
            or item.get("bucket_id", BUCKET) != BUCKET
        ):
            raise ValueError("delete entry")
        seen.add(name)
    return [name for name in batch if name in seen]


def _failure(response: httpx2.Response) -> str | None:
    """실패 원인(본문 `statusCode`, 없으면 HTTP status). 400이면 본문을 읽는다 — 읽기 오류는
    httpx2.HTTPError로 올라가므로 부르는 쪽의 try 안에서 부른다."""
    if response.status_code != 400:
        return str(response.status_code)
    try:
        body: object = json.loads(response.read())
    except ValueError:
        return "400"
    if isinstance(body, dict):
        code = cast(dict[str, object], body).get("statusCode")
        if isinstance(code, str):
            return code
    return "400"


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
                failure = None if r.status_code == 200 else _failure(r)
        except httpx2.HTTPError as exc:
            self._fail("sign", exc)
            raise
        if failure == "409":
            raise AlreadyUploaded
        if failure is not None:
            self._fail("sign", status=r.status_code)
        try:
            url = r.json().get("url")
        except ValueError:
            self._fail("sign", status=r.status_code)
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
                if r.status_code != 200:
                    if _failure(r) == "404":
                        return None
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

    def upload(self, path: str, data: bytes, content_type: str, upsert: bool = True) -> None:
        """서버가 만든 사본 저장. upsert면 같은 경로를 덮어쓴다(파생본 재시도 때 쌓이지 않게).
        upsert가 아니면(가린 본, T12) 이미 있을 때 `AlreadyUploaded`."""
        headers = {"content-type": content_type, "x-upsert": "true" if upsert else "false"}
        try:
            with self._client() as client:
                r = client.post(
                    f"{self._base}/object/{BUCKET}/{path}", content=data, headers=headers
                )
                failure = None if r.status_code == 200 else _failure(r)
        except httpx2.HTTPError as exc:
            self._fail("upload", exc)
            raise
        if failure == "409" and not upsert:
            raise AlreadyUploaded
        if failure is not None:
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

    def list_paths(self, prefix: str) -> list[str]:
        """prefix 아래 객체 경로 전부(폴더는 내려간다). 과거 시도·고아까지 찾는 데 쓴다."""
        found: list[str] = []
        pending = [prefix.rstrip("/")]
        try:
            with self._client() as client:
                while pending:
                    folder = pending.pop()
                    offset = 0
                    while True:
                        r = client.post(
                            f"{self._base}/object/list/{BUCKET}",
                            json={"prefix": folder, "limit": LIST_PAGE, "offset": offset},
                        )
                        if r.status_code != 200:
                            self._fail("list", status=r.status_code)
                        body: object = r.json()
                        if not isinstance(body, list):
                            self._fail("list", status=r.status_code)
                        entries = cast(list[dict[str, object]], body)
                        for entry in entries:
                            name = entry.get("name")
                            if not isinstance(name, str):
                                self._fail("list", status=r.status_code)
                            path = f"{folder}/{name}"
                            (found if entry.get("id") else pending).append(path)
                        if len(entries) < LIST_PAGE:
                            break
                        offset += LIST_PAGE
        except (httpx2.HTTPError, ValueError) as exc:
            self._fail("list", exc)
            raise
        return sorted(found)

    def list_objects(self, prefix: str) -> Iterator[list[StoredObject]]:
        """prefix(문자열 접두사 — 끝에 `/`를 붙여 부른다) 아래 객체를 페이지마다 돌려준다.

        list-v2(구분자 없음 = 하위 폴더까지)를 키 커서로 넘긴다. 커서가 마지막 이름 기준이라
        앞 페이지를 지워도 뒤 항목이 밀려 빠지지 않는다. 페이지 사이에 실패하면
        `StorageUnavailable`(받은 페이지는 이미 넘겼다 — 부르는 쪽이 '목록 불완전'으로 다룬다)."""
        cursor: str | None = None
        try:
            with self._client() as client:
                while True:
                    body: dict[str, object] = {"prefix": prefix, "limit": LIST_PAGE}
                    if cursor is not None:
                        body["cursor"] = cursor
                    r = client.post(f"{self._base}/object/list-v2/{BUCKET}", json=body)
                    if r.status_code != 200:
                        self._fail("list", status=r.status_code)
                    page: object = r.json()
                    if not isinstance(page, dict):
                        self._fail("list", status=r.status_code)
                    data = cast(dict[str, object], page)
                    entries = data.get("objects")
                    if not isinstance(entries, list):
                        self._fail("list", status=r.status_code)
                    found: list[StoredObject] = []
                    for entry in cast(list[object], entries):
                        if not isinstance(entry, dict):
                            self._fail("list", status=r.status_code)
                        item = cast(dict[str, object], entry)
                        name = item.get("name")
                        if not isinstance(name, str) or not name.startswith(prefix):
                            self._fail("list", status=r.status_code)
                        found.append(StoredObject(name, _changed_at(item)))
                    # 끝 판정은 모양이 확실할 때만(리뷰 S3-1): `hasNext`는 bool, 마지막 페이지는
                    # 커서 없음(로컬 storage-api는 키 자체가 없다), 다음이 있으면 새 커서와
                    # 비지 않은 객체(진행). 모순이면 목록 실패 → 부르는 쪽이 has_more로 알린다
                    has_next = data.get("hasNext")
                    next_cursor = data.get("nextCursor")
                    if not isinstance(has_next, bool):
                        self._fail("list", status=r.status_code)
                    if has_next and (
                        not isinstance(next_cursor, str)
                        or not next_cursor
                        or next_cursor == cursor
                        or not found
                    ):
                        self._fail("list", status=r.status_code)
                    if not has_next and next_cursor is not None:
                        self._fail("list", status=r.status_code)
                    yield found
                    if not has_next:
                        return
                    assert isinstance(next_cursor, str)
                    cursor = next_cursor
        except (httpx2.HTTPError, ValueError) as exc:
            self._fail("list", exc)
            raise

    def remove(self, paths: Sequence[str]) -> list[str]:
        """일괄 삭제. 돌려주는 값 = 이 요청이 **실제로 지운** 경로(이미 없던 경로는 빠진다 — 다시
        실행해도 두 번 세지 않는다). 요청이 성공하면 넘긴 경로는 모두 없는 상태다."""
        removed: list[str] = []
        try:
            with self._client() as client:
                for start in range(0, len(paths), DELETE_BATCH):
                    batch = list(paths[start : start + DELETE_BATCH])
                    r = client.request(
                        "DELETE", f"{self._base}/object/{BUCKET}", json={"prefixes": batch}
                    )
                    if r.status_code != 200:
                        self._fail("delete", status=r.status_code)
                    body: object = r.json()
                    if not isinstance(body, list):
                        self._fail("delete", status=r.status_code)
                    removed += _removed_names(cast(list[object], body), batch)
        except (httpx2.HTTPError, ValueError) as exc:
            self._fail("delete", exc)
            raise
        return removed

    def open(self, path: str) -> ObjectStream | None:
        """200이면 열린 스트림(넘겨받은 쪽이 닫는다). 그 밖에는 여기서 닫고 None 또는 실패."""
        client = self._client()
        response: httpx2.Response | None = None
        try:
            request = client.build_request("GET", f"{self._base}/object/{BUCKET}/{path}")
            response = client.send(request, stream=True)
            if response.status_code == 200:
                return ObjectStream(response, client)
            failure = _failure(response)  # 오류 본문 읽기도 이 범위에서 닫힌다
        except httpx2.HTTPError as exc:
            _close(response, client)
            self._fail("open", exc)
            raise
        except BaseException:
            _close(response, client)
            raise
        _close(response, client)
        if failure == "404":
            return None
        self._fail("open", status=response.status_code)


def _close(response: httpx2.Response | None, client: httpx2.Client) -> None:
    try:
        if response is not None:
            response.close()
    finally:
        client.close()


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


def get_cleanup_storage(
    settings: Annotated[Settings, Depends(get_settings)],
) -> CleanupStorage:
    storage = get_storage(settings)
    assert isinstance(storage, SupabaseStorage)
    return storage


CleanupStorageDep = Annotated[CleanupStorage, Depends(get_cleanup_storage)]
