"""Storage 스트림 소유권 (T11 리뷰 S2-2): 정상·중간 끊김·오류 본문 읽기 실패에서 응답과 클라이언트를
닫고, 오류는 StorageUnavailable(503)이 된다. 실제 Storage 없이 MockTransport로 계측한다."""

import asyncio
from collections.abc import Iterator

import httpx2
import pytest
from starlette.requests import ClientDisconnect
from starlette.types import Message

from app.modules.collection.router import ObjectResponse
from app.modules.collection.storage import ObjectStream, StorageUnavailable, SupabaseStorage


class Body(httpx2.SyncByteStream):
    """닫혔는지 기록하는 응답 본문. `fail_after`개 조각 뒤 읽기 오류."""

    def __init__(self, chunks: list[bytes], fail_after: int | None = None) -> None:
        self.chunks = chunks
        self.fail_after = fail_after
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        for i, chunk in enumerate(self.chunks):
            if self.fail_after is not None and i >= self.fail_after:
                raise httpx2.ReadError("connection lost")
            yield chunk
        if self.fail_after is not None and self.fail_after >= len(self.chunks):
            raise httpx2.ReadError("connection lost")

    def close(self) -> None:
        self.closed = True


class Probe:
    def __init__(self, status: int, body: Body) -> None:
        self.body = body
        self.clients: list[httpx2.Client] = []
        self.status = status

    def storage(self) -> SupabaseStorage:
        storage = SupabaseStorage("http://storage.invalid", "secret")

        def client() -> httpx2.Client:
            made = httpx2.Client(
                transport=httpx2.MockTransport(
                    lambda request: httpx2.Response(self.status, stream=self.body)
                )
            )
            self.clients.append(made)
            return made

        storage._client = client  # type: ignore[method-assign]  # pyright: ignore[reportAttributeAccessIssue]
        return storage

    @property
    def all_closed(self) -> bool:
        return self.body.closed and all(c.is_closed for c in self.clients)


def test_error_body_read_failure_is_503_and_closed() -> None:
    probe = Probe(400, Body([b'{"statusCode":'], fail_after=1))
    with pytest.raises(StorageUnavailable):
        probe.storage().open("display/x.jpg")
    assert probe.all_closed


def test_missing_object_is_none_and_closed() -> None:
    probe = Probe(400, Body([b'{"statusCode":"404","error":"not_found"}']))
    assert probe.storage().open("display/x.jpg") is None
    assert probe.all_closed


def test_server_error_is_503_and_closed() -> None:
    probe = Probe(500, Body([b"oops"]))
    with pytest.raises(StorageUnavailable):
        probe.storage().open("display/x.jpg")
    assert probe.all_closed


def test_sign_error_body_read_failure_is_503() -> None:
    probe = Probe(400, Body([b"{"], fail_after=1))
    with pytest.raises(StorageUnavailable):
        probe.storage().sign_upload("originals/a/b/c")
    assert all(c.is_closed for c in probe.clients)


def _serve(stream: ObjectStream, send_fails_at: int | None = None) -> list[bytes]:
    sent: list[bytes] = []
    messages = 0

    async def receive() -> Message:
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        nonlocal messages
        messages += 1
        if send_fails_at is not None and messages >= send_fails_at:
            raise OSError("client went away")
        if message["type"] == "http.response.body":
            sent.append(message.get("body", b""))

    response = ObjectResponse(stream, "image/jpeg", {})
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "method": "GET"}
    asyncio.run(response(scope, receive, send))
    return sent


def _opened(body: Body) -> tuple[Probe, ObjectStream]:
    probe = Probe(200, body)
    stream = probe.storage().open("display/x.jpg")
    assert stream is not None
    return probe, stream


def test_stream_closed_after_full_response() -> None:
    probe, stream = _opened(Body([b"a" * 10, b"b" * 10]))
    assert b"".join(_serve(stream)) == b"a" * 10 + b"b" * 10
    assert probe.all_closed


@pytest.mark.parametrize("fails_at", [1, 2, 3])
def test_stream_closed_when_client_disconnects(fails_at: int) -> None:
    probe, stream = _opened(Body([b"a" * 10, b"b" * 10, b"c" * 10]))
    with pytest.raises(ClientDisconnect):  # ASGI 2.4: 전송 오류 → ClientDisconnect, background 없음
        _serve(stream, send_fails_at=fails_at)
    assert probe.all_closed


def test_stream_closed_when_storage_breaks_mid_body() -> None:
    probe, stream = _opened(Body([b"a" * 10, b"b" * 10], fail_after=1))
    with pytest.raises(httpx2.ReadError):
        _serve(stream)
    assert probe.all_closed


def test_close_is_idempotent() -> None:
    probe, stream = _opened(Body([b"a"]))
    stream.close()
    stream.close()
    assert probe.all_closed
