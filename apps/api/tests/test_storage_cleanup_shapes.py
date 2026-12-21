"""저장소 정리(T14b)의 Storage 응답 해석. 실제 Storage 없이 MockTransport로 비정상 모양을 준다.

리뷰(T14b 듀얼) S2-1 나이 불명, S2-2 비정상 삭제 응답, S3-1 불완전한 목록. 정상 모양은 로컬
storage-api v1.106.5에서 확인한 것(마지막 페이지는 `nextCursor` 키 없음, 빈 결과
`{"hasNext":false,"folders":[],"objects":[]}`, 삭제 응답은 지운 객체 배열·전부 없으면 `[]`)이고,
실제 로컬 Storage 왕복은 `tests/db/test_storage_cleanup_api.py`가 본다.
"""

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest

from app.modules.collection import cleanup
from app.modules.collection.storage import (
    BUCKET,
    StorageUnavailable,
    StoredObject,
    SupabaseStorage,
    _changed_at,  # pyright: ignore[reportPrivateUsage]
)

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
PATH = "originals/00000000-0000-4000-8000-000000000001/00000000-0000-4000-8000-000000000002/x"


def storage_with(handler: Callable[[httpx2.Request], httpx2.Response]) -> SupabaseStorage:
    storage = SupabaseStorage("http://storage.invalid", "secret")
    storage._client = lambda: httpx2.Client(  # pyright: ignore[reportPrivateUsage]
        transport=httpx2.MockTransport(handler)
    )
    return storage


def iso(when: datetime) -> str:
    return when.isoformat()


def deletable(entry: dict[str, object]) -> bool:
    snap = cleanup._Snapshot({}, {})  # pyright: ignore[reportPrivateUsage]
    obj = StoredObject(PATH, _changed_at(entry))
    return cleanup._deletable(obj, snap, NOW)  # pyright: ignore[reportPrivateUsage]


# ───────────────────────── S2-1 나이 ─────────────────────────

OLD = iso(NOW - timedelta(hours=48))


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ({"created_at": OLD}, True),  # updated_at 없음 → 만든 시각
        ({"created_at": OLD, "updated_at": None}, True),  # null도 같다
        ({"created_at": OLD, "updated_at": OLD}, True),
        ({"created_at": OLD, "updated_at": "bad"}, False),  # 해석 실패 → 보류
        ({"created_at": OLD, "updated_at": "2026-12-21T11:00:00"}, False),  # 시간대 없음
        ({"created_at": OLD, "updated_at": 123}, False),  # 문자열 아님
        ({"created_at": OLD, "updated_at": iso(NOW)}, False),  # 최근 수정
        ({"created_at": OLD, "updated_at": iso(NOW - timedelta(hours=24))}, False),  # 정각
        ({"created_at": OLD, "updated_at": iso(NOW - timedelta(hours=24, microseconds=1))}, True),
        ({"updated_at": OLD}, False),  # 만든 시각 없음
        ({"created_at": "bad", "updated_at": OLD}, False),
        ({"created_at": "2026-12-19T12:00:00", "updated_at": OLD}, False),
    ],
)
def test_unknown_or_recent_change_is_kept(entry: dict[str, object], expected: bool) -> None:
    assert deletable(entry) is expected


def test_cancelled_collection_ignores_age() -> None:
    """취소된 수집은 나이와 무관 — 나이를 몰라도 지운다(규칙 유지)."""
    cid = uuid.UUID(PATH.split("/")[1])
    snap = cleanup._Snapshot(  # pyright: ignore[reportPrivateUsage]
        {cid: {"status": "CANCELLED"}}, {}
    )
    obj = StoredObject(PATH, _changed_at({"created_at": OLD, "updated_at": "bad"}))
    assert obj.changed_at is None
    assert cleanup._deletable(obj, snap, NOW)  # pyright: ignore[reportPrivateUsage]


# ───────────────────────── S2-2 삭제 응답 ─────────────────────────


def deleted(name: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "bucket_id": BUCKET, "id": "x", **extra}


def remove_with(body: object, paths: list[str]) -> list[str]:
    return storage_with(lambda _: httpx2.Response(200, json=body)).remove(paths)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ([], []),  # 전부 이미 없었다
        ([deleted("a")], ["a"]),  # b는 이미 없었다
        ([deleted("b"), deleted("a")], ["a", "b"]),  # 순서 무관, 요청 순서로 돌려준다
    ],
)
def test_normal_delete_responses(body: object, expected: list[str]) -> None:
    assert remove_with(body, ["a", "b"]) == expected


@pytest.mark.parametrize(
    "body",
    [
        [deleted("a"), {"error": "failure"}],  # 리뷰 재현: 오류 항목 섞임
        [deleted("a"), deleted("a"), deleted("a")],  # 중복 → 과대 집계
        [deleted("a"), deleted("zzz")],  # 요청하지 않은 이름
        [deleted("a", error="failure")],
        [deleted("a", statusCode="500")],
        [deleted("a", bucket_id="other")],
        [{"bucket_id": BUCKET}],  # 이름 없음
        ["a"],  # 객체가 아님
        {"name": "a"},  # 배열이 아님
    ],
)
def test_abnormal_delete_response_is_failure(body: object) -> None:
    with pytest.raises(StorageUnavailable):
        remove_with(body, ["a", "b"])


# ───────────────────────── S3-1 목록 ─────────────────────────


def obj(name: str) -> dict[str, Any]:
    return {"name": name, "id": "x", "created_at": OLD, "updated_at": OLD}


def list_pages(pages: list[dict[str, Any]]) -> list[list[str]]:
    queue = list(pages)
    seen: list[list[str]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == f"/storage/v1/object/list-v2/{BUCKET}"
        json.loads(request.content)
        return httpx2.Response(200, json=queue.pop(0))

    for page in storage_with(handler).list_objects("p/"):
        seen.append([o.path for o in page])
    return seen


def test_local_shapes_end_normally() -> None:
    assert list_pages([{"hasNext": False, "folders": [], "objects": []}]) == [[]]
    assert list_pages(
        [
            {"hasNext": True, "nextCursor": "c1", "folders": [], "objects": [obj("p/1")]},
            {"hasNext": False, "folders": [], "objects": [obj("p/2")]},
        ]
    ) == [["p/1"], ["p/2"]]
    # null 커서도 끝으로 본다
    assert list_pages([{"hasNext": False, "nextCursor": None, "objects": []}]) == [[]]


@pytest.mark.parametrize(
    "page",
    [
        {"hasNext": "true", "nextCursor": "abc", "objects": []},  # 리뷰 재현
        {"hasNext": "false", "objects": []},  # bool 아님
        {"objects": []},  # hasNext 없음
        {"hasNext": True, "nextCursor": "abc", "objects": []},  # 진행 없음
        {"hasNext": True, "objects": [obj("p/1")]},  # 다음 커서 없음
        {"hasNext": True, "nextCursor": "", "objects": [obj("p/1")]},
        {"hasNext": False, "nextCursor": "abc", "objects": [obj("p/1")]},  # 모순
    ],
)
def test_contradictory_page_is_list_failure(page: dict[str, Any]) -> None:
    with pytest.raises(StorageUnavailable):
        list_pages([page])


def test_repeated_cursor_is_failure() -> None:
    page = {"hasNext": True, "nextCursor": "c1", "objects": [obj("p/1")]}
    with pytest.raises(StorageUnavailable):
        list_pages([page, page])


def test_incomplete_listing_sets_has_more() -> None:
    """목록 실패는 정리 실행에서 has_more(남은 것이 있을 수 있음)로 이어진다."""
    storage = storage_with(
        lambda _: httpx2.Response(200, json={"hasNext": "true", "nextCursor": "abc", "objects": []})
    )
    result = cleanup.Result()

    class NoDb:
        def execute(self, *_: object, **__: object) -> Any:
            raise AssertionError("목록이 비었으면 DB를 읽지 않는다")

    cleanup._sweep(NoDb(), storage, NOW, 10, result, ["p/"])  # pyright: ignore
    assert result.has_more is True and result.deleted_objects == 0
