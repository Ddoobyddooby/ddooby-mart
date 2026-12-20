# ruff: noqa: F811 — T11 픽스처(collector·env)를 가져와 같은 이름의 인자로 쓴다
"""영수증 가리기 API·외부 전송 전 차단을 실제 DB·로컬 Storage로 확인.

T12, docs/api/contract.md 5.6절.

T11 테스트(`test_collection_api.py`)의 환경(고유 마트, 끝에 수집 행·객체 전부 삭제)을 그대로 쓴다.
"""

import hashlib
import io
import uuid
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, cast

import psycopg
import pytest
from PIL import Image
from psycopg.rows import DictRow, dict_row

from app.db.connection import Conn
from app.modules.collection.ai_input import AiImage, AiInputBlocked, load_ai_inputs
from app.modules.collection.redaction import check_jpeg
from app.modules.collection.storage import ObjectStream, Storage
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    C,
    Env,
    Faulty,
    collector,  # pyright: ignore[reportUnusedImport]
    encode,
    env,  # pyright: ignore[reportUnusedImport]
    err,
    list_objects,
    real_storage,
    with_gps_and_rotation,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark

pytestmark = collection_pytestmark  # Storage 변수 없으면 건너뜀(CI api-db는 CI_FORBID_SKIPS)

BOX = {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.25}
EDGE_TOLERANCE = 48  # tests/test_collection_redaction.py와 같은 실측 기준


# ───────────────────────────── 도우미 ─────────────────────────────


def noisy(width: int = 240, height: int = 160) -> bytes:
    """밝은 잡음 이미지(테스트마다 다른 바이트)."""
    image = Image.effect_noise((width, height), 60).convert("RGB")
    image = Image.eval(image, lambda v: min(255, v + 120))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    return encode(image, "JPEG", quality=95)


def ready(env: Env, kind: str = "RECEIPT", count: int = 1, data: list[bytes] | None = None):
    """올리고 검증하고 확정한 수집. (수집 id, 이미지 id 목록)."""
    body = env.created(count, kind)
    cid = body["collection"]["id"]
    ids: list[str] = []
    for i, slot in enumerate(body["uploads"]):
        env.upload(slot, data[i] if data else noisy())
        r = env.verify(cid, slot["image_id"])
        assert r.status_code == 200, r.text
        ids.append(slot["image_id"])
    r = env.client.post(f"{C}/{cid}/finalize")
    assert r.status_code == 200, r.text
    return cid, ids


def put(env: Env, cid: str, iid: str, base: str | None = None, **body: Any):
    payload: dict[str, object] = {"boxes": [BOX], "base_redaction_id": base}
    payload.update(body)
    return env.client.put(f"{C}/{cid}/images/{iid}/redaction", json=payload)


def redacted(env: Env, cid: str, iid: str, **body: Any) -> dict[str, Any]:
    r = put(env, cid, iid, **body)
    assert r.status_code == 200, r.text
    return cast(dict[str, Any], r.json())


def content(env: Env, cid: str, iid: str, variant: str) -> bytes:
    r = env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": variant})
    assert r.status_code == 200, r.text
    return r.content


def picture_of(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def max_channel(image: Image.Image, rect: tuple[int, int, int, int]) -> int:
    return max(max(px) for px in image.crop(rect).get_flattened_data())  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType, reportArgumentType]


def redacted_objects(cid: str) -> list[str]:
    return list_objects(f"redacted/{cid}")


@dataclass
class Recording:
    """Storage 호출 경로를 기록한다(원본을 한 번도 읽지 않는지)."""

    inner: Storage
    reads: list[str] = field(default_factory=list[str])

    def sign_upload(self, path: str) -> str:
        return self.inner.sign_upload(path)

    def download(self, path: str, max_bytes: int) -> bytes | None:
        self.reads.append(path)
        return self.inner.download(path, max_bytes)

    def upload(self, path: str, data: bytes, content_type: str, upsert: bool = True) -> None:
        self.inner.upload(path, data, content_type, upsert)

    def delete(self, paths: Sequence[str]) -> None:
        self.inner.delete(paths)

    def list_paths(self, prefix: str) -> list[str]:
        return self.inner.list_paths(prefix)

    def open(self, path: str) -> ObjectStream | None:
        self.reads.append(path)
        return self.inner.open(path)


def api_conn(env: Env) -> Conn:
    return psycopg.Connection[DictRow].connect(
        env.api_login.url, autocommit=True, row_factory=dict_row
    )


# T12 시점의 테스트 호출 상태. 전송용(T13)은 처리 중 상태만 넘긴다(기본값 없음, 리뷰 S2-1)
UPLOADED = frozenset({"UPLOADED"})


def load(env: Env, cid: str, storage: Storage | None = None) -> list[AiImage]:
    with api_conn(env) as conn:
        return load_ai_inputs(conn, storage or real_storage(), uuid.UUID(cid), UPLOADED)


def blocked(
    env: Env, cid: str, storage: Storage | None = None, allowed: frozenset[str] = UPLOADED
) -> AiInputBlocked:
    with api_conn(env) as conn, pytest.raises(AiInputBlocked) as caught:
        load_ai_inputs(conn, storage or real_storage(), uuid.UUID(cid), allowed)
    return caught.value


# ═════════════════════════════ PUT ═════════════════════════════


def test_put_redacts_display_and_reports(env: Env) -> None:
    cid, [iid] = ready(env)
    before = env.client.get(f"{C}/{cid}").json()
    assert before["redaction_required"] is True and before["ai_ready"] is False
    assert before["images"][0]["redaction"] is None and before["images"][0]["ai_ready"] is False

    image = redacted(env, cid, iid)
    red = image["redaction"]
    assert red["boxes"] == [BOX] and red["no_pii_confirmed"] is False
    assert red["redacted_by_name"] == "수집 담당" and red["redacted_at"].endswith("Z")
    assert image["ai_ready"] is True
    after = env.client.get(f"{C}/{cid}").json()
    assert after["ai_ready"] is True and after["images"][0]["redaction"]["id"] == red["id"]
    listed = env.client.get(C, params={"store_id": env.store_id}).json()["items"]
    assert [c["ai_ready"] for c in listed if c["id"] == cid] == [True]

    row = env.image_row(iid)
    assert row["redaction_path"] == f"redacted/{cid}/{iid}/{red['id']}.jpg"
    assert redacted_objects(cid) == [row["redaction_path"]]

    jpeg = content(env, cid, iid, "redacted")
    assert hashlib.sha256(jpeg).hexdigest() == row["redaction_sha256"]
    assert check_jpeg(jpeg) is None
    out, display = picture_of(jpeg), picture_of(content(env, cid, iid, "display"))
    assert out.size == display.size == (240, 160)
    assert max_channel(out, (60, 40, 180, 80)) <= EDGE_TOLERANCE  # 상자(0.25~0.75, 0.25~0.5)
    assert min(min(px) for px in out.crop((0, 100, 240, 160)).get_flattened_data()) > 60  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType, reportArgumentType]


def test_redacted_content_headers(env: Env) -> None:
    cid, [iid] = ready(env)
    redacted(env, cid, iid)
    r = env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": "redacted"})
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["content-disposition"] == "inline"
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_redacted_content_without_redaction_is_409(env: Env) -> None:
    cid, [iid] = ready(env)
    r = env.client.get(f"{C}/{cid}/images/{iid}/content", params={"variant": "redacted"})
    assert err(r) == (409, "CONFLICT", "not_redacted")


def test_rotated_original_uses_display_coordinates_and_drops_gps(env: Env) -> None:
    """orientation 6 원본(120x80) → display 80x120. 상자는 display 기준 위쪽 절반."""
    cid, [iid] = ready(env, data=[with_gps_and_rotation()])
    redacted(env, cid, iid, boxes=[{"x": 0.0, "y": 0.0, "width": 1.0, "height": 0.5}])
    out = picture_of(content(env, cid, iid, "redacted"))
    assert out.size == (80, 120)
    assert max_channel(out, (0, 0, 80, 60)) <= EDGE_TOLERANCE
    assert max_channel(out, (0, 68, 80, 120)) > EDGE_TOLERANCE  # 아래쪽은 남는다
    assert not out.getexif() and not out.info.get("exif")


def test_no_pii_confirmed_makes_clean_copy(env: Env) -> None:
    cid, [iid] = ready(env)
    image = redacted(env, cid, iid, boxes=[], no_pii_confirmed=True)
    assert image["redaction"]["boxes"] == [] and image["redaction"]["no_pii_confirmed"] is True
    assert image["ai_ready"] is True
    assert check_jpeg(content(env, cid, iid, "redacted")) is None


def test_replace_requires_current_base_and_deletes_old(env: Env) -> None:
    cid, [iid] = ready(env)
    first = redacted(env, cid, iid)["redaction"]["id"]
    # 다른 화면(base null)이 덮어쓰지 못한다
    r = put(env, cid, iid, base=None)
    assert err(r) == (409, "CONFLICT", "redaction_mismatch")
    assert r.json()["error"]["details"][0]["loc"] == ["body", "base_redaction_id"]
    second = redacted(env, cid, iid, base=first, boxes=[BOX, BOX])["redaction"]["id"]
    assert second != first
    assert redacted_objects(cid) == [f"redacted/{cid}/{iid}/{second}.jpg"]


def test_put_requires_uploaded_collection(env: Env) -> None:
    body = env.created(1)
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, noisy())
    assert env.verify(cid, slot["image_id"]).status_code == 200
    assert err(put(env, cid, slot["image_id"])) == (409, "CONFLICT", "not_redactable")
    assert env.client.post(f"{C}/{cid}/cancel").status_code == 200
    assert err(put(env, cid, slot["image_id"])) == (409, "CONFLICT", "not_redactable")


def test_put_unknown_image_is_404(env: Env) -> None:
    cid, _ = ready(env)
    assert put(env, cid, str(uuid.uuid4())).status_code == 404


@pytest.mark.parametrize(
    ("body", "kind", "loc"),
    [
        ({"boxes": []}, "no_pii_not_confirmed", ["body", "no_pii_confirmed"]),
        ({"no_pii_confirmed": True}, "no_pii_with_boxes", ["body", "no_pii_confirmed"]),
        (
            {"boxes": [{"x": 0.5, "y": 0, "width": 0.6, "height": 1}]},
            "box_out_of_bounds",
            ["body", "boxes", 0],
        ),
        (
            {"boxes": [BOX, {"x": 0, "y": 0, "width": 0, "height": 1}]},
            "box_out_of_bounds",
            ["body", "boxes", 1],
        ),
        (
            {"boxes": [{"x": -0.1, "y": 0, "width": 0.5, "height": 1}]},
            "box_out_of_bounds",
            ["body", "boxes", 0],
        ),
        (
            {"boxes": [{"x": 1, "y": 0, "width": 1e-12, "height": 1}]},
            "box_out_of_bounds",
            ["body", "boxes", 0],
        ),
        (
            {"boxes": [{"x": 0.5, "y": 0, "width": 0.5000000010000001, "height": 1}]},
            "box_out_of_bounds",
            ["body", "boxes", 0],
        ),
        (
            {"boxes": [{"x": 1e-30, "y": 0, "width": 1.000000001, "height": 1}]},
            "box_out_of_bounds",
            ["body", "boxes", 0],
        ),
        (
            {"boxes": [{"x": 0, "y": 1e-300, "width": 1, "height": 1.000000001}]},
            "box_out_of_bounds",
            ["body", "boxes", 0],
        ),
        ({"boxes": [BOX] * 51}, "too_long", ["body", "boxes"]),
        ({"boxes": None}, "list_type", ["body", "boxes"]),
        ({"no_pii_confirmed": None}, "bool_type", ["body", "no_pii_confirmed"]),
        ({"boxes": [{**BOX, "x": "0.1"}]}, "float_type", ["body", "boxes", 0, "x"]),
        ({"boxes": [{**BOX, "x": True}]}, "float_type", ["body", "boxes", 0, "x"]),
        ({"boxes": [{**BOX, "z": 1}]}, "extra_forbidden", ["body", "boxes", 0, "z"]),
        ({"no_pii_confirmed": "true", "boxes": []}, "bool_type", ["body", "no_pii_confirmed"]),
        ({"filename": "a.jpg"}, "extra_forbidden", ["body", "filename"]),
    ],
)
def test_put_validation(env: Env, body: dict[str, Any], kind: str, loc: list[object]) -> None:
    cid, iid = str(uuid.uuid4()), str(uuid.uuid4())  # 검증은 DB 전에 끝난다
    r = put(env, cid, iid, **body)
    assert r.status_code == 422, r.text
    details = r.json()["error"]["details"]
    assert [(d["type"], d["loc"]) for d in details] == [(kind, loc)]


def test_put_requires_base_field(env: Env) -> None:
    r = env.client.put(f"{C}/{uuid.uuid4()}/images/{uuid.uuid4()}/redaction", json={"boxes": [BOX]})
    assert err(r)[0] == 422 and r.json()["error"]["details"][0]["loc"] == [
        "body",
        "base_redaction_id",
    ]


def test_float_sum_slightly_over_one_is_accepted(env: Env) -> None:
    """경계 안쪽: 십진 합이 정확히 1.000000001까지는 API·DB 모두 받는다(리뷰 S2-3)."""
    cid, [iid] = ready(env)
    redacted(env, cid, iid, boxes=[{"x": 0.7, "y": 0, "width": 0.3000000001, "height": 1}])
    rid = env.image_row(iid)["redaction_id"]
    edge = [{"x": 0.5, "y": 0, "width": 0.500000001, "height": 1}]
    assert redacted(env, cid, iid, base=str(rid), boxes=edge)["redaction"]["boxes"] == edge
    # 극단 지수: 정확한 합이 경계 안쪽이면 API·DB 모두 받는다(재리뷰 1 S2-3)
    rid = env.image_row(iid)["redaction_id"]
    tiny = [
        {"x": 1e-30, "y": 0, "width": 1, "height": 1},
        {"x": 0, "y": 1e-300, "width": 1, "height": 0.999999999},
    ]
    assert redacted(env, cid, iid, base=str(rid), boxes=tiny)["redaction"]["boxes"] == tiny


def test_concurrent_put_one_wins_and_loser_leaves_no_object(env: Env) -> None:
    cid, [iid] = ready(env)
    fired: list[bool] = []
    inner: dict[str, Any] = {}

    def interleave() -> None:
        if not fired:
            fired.append(True)  # 끼어든 요청 자신은 다시 끼어들지 않는다
            inner["response"] = put(env, cid, iid, boxes=[BOX, BOX])

    with env.storage_override(Faulty(real_storage(), before_upload=interleave)):
        loser = put(env, cid, iid)
    winner = inner["response"]
    assert winner.status_code == 200, winner.text
    assert err(loser) == (409, "CONFLICT", "redaction_mismatch")
    won = winner.json()["redaction"]["id"]
    assert env.image_row(iid)["redaction_id"] == uuid.UUID(won)
    assert redacted_objects(cid) == [f"redacted/{cid}/{iid}/{won}.jpg"]


def test_put_vs_delete_does_not_overwrite(env: Env) -> None:
    cid, [iid] = ready(env)
    first = redacted(env, cid, iid)["redaction"]["id"]
    fired: list[bool] = []

    def interleave() -> None:
        if not fired:
            fired.append(True)
            r = env.client.delete(
                f"{C}/{cid}/images/{iid}/redaction", params={"base_redaction_id": first}
            )
            assert r.status_code == 200, r.text

    with env.storage_override(Faulty(real_storage(), before_upload=interleave)):
        r = put(env, cid, iid, base=first)
    assert err(r) == (409, "CONFLICT", "redaction_mismatch")
    assert env.image_row(iid)["redaction_id"] is None
    assert redacted_objects(cid) == []


@pytest.mark.parametrize("action", ["download", "upload"])
def test_storage_failure_is_503_and_db_unchanged(env: Env, action: str) -> None:
    cid, [iid] = ready(env)
    with env.storage_override(Faulty(real_storage(), fail={action})):
        r = put(env, cid, iid)
    assert err(r)[:2] == (503, "STORAGE_UNAVAILABLE")
    assert env.image_row(iid)["redaction_id"] is None
    assert redacted_objects(cid) == []


def test_missing_display_is_503(env: Env) -> None:
    cid, [iid] = ready(env)
    real_storage().delete([env.image_row(iid)["display_path"]])
    assert err(put(env, cid, iid))[:2] == (503, "STORAGE_UNAVAILABLE")


def test_busy_decoder_is_503_with_retry_after(env: Env) -> None:
    from app.modules.collection import images, service

    cid, [iid] = ready(env)
    original = images.DECODE_WAIT_SECONDS
    images.DECODE_WAIT_SECONDS = 0.01
    try:
        with images.decode_turn():
            r = put(env, cid, iid)
    finally:
        images.DECODE_WAIT_SECONDS = original
    assert err(r)[:2] == (503, "VERIFY_BUSY")
    assert r.headers["retry-after"] == "5"
    assert service.VERIFY_CONCURRENCY >= 1 and env.image_row(iid)["redaction_id"] is None


def test_db_failure_after_upload_removes_object(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.collection import repository

    cid, [iid] = ready(env)

    def broken(*_: object, **__: object) -> None:
        raise psycopg.errors.SerializationFailure("forced")

    monkeypatch.setattr(repository, "set_redaction", broken)
    assert err(put(env, cid, iid)) == (409, "CONFLICT", "retry")
    assert redacted_objects(cid) == []


# ═════════════════════════════ DELETE ═════════════════════════════


def test_delete_clears_and_blocks_again(env: Env) -> None:
    cid, [iid] = ready(env)
    rid = redacted(env, cid, iid)["redaction"]["id"]
    r = env.client.delete(f"{C}/{cid}/images/{iid}/redaction", params={"base_redaction_id": rid})
    assert r.status_code == 200, r.text
    assert r.json()["redaction"] is None and r.json()["ai_ready"] is False
    assert redacted_objects(cid) == []
    assert env.client.get(f"{C}/{cid}").json()["ai_ready"] is False
    again = env.client.delete(
        f"{C}/{cid}/images/{iid}/redaction", params={"base_redaction_id": rid}
    )
    assert err(again) == (409, "CONFLICT", "redaction_mismatch")
    assert again.json()["error"]["details"][0]["loc"] == ["query", "base_redaction_id"]


def test_delete_unknown_image_is_404(env: Env) -> None:
    cid, _ = ready(env)
    r = env.client.delete(
        f"{C}/{cid}/images/{uuid.uuid4()}/redaction",
        params={"base_redaction_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404


def test_delete_requires_base_and_current(env: Env) -> None:
    cid, [iid] = ready(env)
    redacted(env, cid, iid)
    assert env.client.delete(f"{C}/{cid}/images/{iid}/redaction").status_code == 422
    r = env.client.delete(
        f"{C}/{cid}/images/{iid}/redaction", params={"base_redaction_id": str(uuid.uuid4())}
    )
    assert err(r) == (409, "CONFLICT", "redaction_mismatch")
    assert env.image_row(iid)["redaction_id"] is not None


# ═════════════════════════════ DB 규칙 ═════════════════════════════


def test_db_rejects_redaction_outside_uploaded(env: Env) -> None:
    body = env.created(1)
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, noisy())
    assert env.verify(cid, slot["image_id"]).status_code == 200
    rid = uuid.uuid4()
    with (
        env.migration_connect() as conn,
        pytest.raises(psycopg.errors.IntegrityConstraintViolation),
    ):
        conn.execute(
            "update app.collection_images set redaction_id = %s,"
            " redaction_path = 'redacted/' || collection_id || '/' || id || '/' || %s || '.jpg',"
            " redaction_boxes = '[]', redaction_no_pii = true, redaction_sha256 = repeat('a', 64),"
            " redacted_at = now(),"
            " redacted_by = (select created_by from app.collections where id = collection_id)"
            " where id = %s",
            (rid, str(rid), slot["image_id"]),
        )


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        ("redacted_by = null", "collection_images_redaction_all_or_none"),
        (
            'redaction_boxes = \'[{"x":0,"y":0,"width":1}]\', redaction_no_pii = false',
            "collection_images_redaction_boxes_shape",
        ),
        (
            "redaction_no_pii = false, redaction_boxes = '[]'",
            "collection_images_redaction_no_pii_consistent",
        ),
        (
            "redaction_boxes = '[[]]', redaction_no_pii = false",
            "collection_images_redaction_boxes_shape",
        ),
        (
            'redaction_boxes = \'[[{"x":0,"y":0,"width":1,"height":1}]]\','
            " redaction_no_pii = false",
            "collection_images_redaction_boxes_shape",
        ),
        (
            'redaction_boxes = \'[{"x":0.5,"y":0,"width":0.5000000010000001,"height":1}]\','
            " redaction_no_pii = false",
            "collection_images_redaction_boxes_shape",
        ),
        ("redaction_path = 'display/x.jpg'", "collection_images_redaction_path_format"),
        ("redaction_sha256 = 'XYZ'", "collection_images_redaction_sha256_format"),
    ],
)
def test_db_redaction_constraints(env: Env, assignment: str, constraint: str) -> None:
    cid, [iid] = ready(env)
    redacted(env, cid, iid)
    with env.migration_connect() as conn, pytest.raises(psycopg.errors.CheckViolation) as caught:
        conn.execute(
            f"update app.collection_images set {assignment} where id = %s",  # pyright: ignore[reportArgumentType]
            (iid,),
        )
    assert caught.value.diag.constraint_name == constraint


# ═════════════════════════════ 외부 전송 전 차단 ═════════════════════════════


def test_unredacted_receipt_is_blocked(env: Env) -> None:
    cid, [iid] = ready(env)
    caught = blocked(env, cid)
    assert caught.reason == "redaction_required" and str(caught.image_id) == iid


def test_redacted_receipt_returns_redacted_bytes_only(env: Env) -> None:
    cid, [first, second] = ready(env, count=2)
    redacted(env, cid, first)
    redacted(env, cid, second, boxes=[], no_pii_confirmed=True)
    recording = Recording(real_storage())
    result = load(env, cid, recording)
    assert [(str(a.image_id), a.position) for a in result] == [(first, 1), (second, 2)]
    for item in result:
        row = env.image_row(str(item.image_id))
        assert hashlib.sha256(item.jpeg_bytes).hexdigest() == row["redaction_sha256"]
    assert recording.reads and all(p.startswith(f"redacted/{cid}/") for p in recording.reads)


def test_one_unredacted_image_blocks_whole_collection(env: Env) -> None:
    cid, [first, second] = ready(env, count=2)
    redacted(env, cid, first)
    recording = Recording(real_storage())
    caught = blocked(env, cid, recording)
    assert caught.reason == "redaction_required" and str(caught.image_id) == second
    assert recording.reads == []  # 계획 단계에서 막혀 한 장도 내려받지 않는다


@pytest.mark.parametrize("kind", ["FLYER", "PRICE_TAG"])
def test_flyer_uses_display_or_redacted_never_original(env: Env, kind: str) -> None:
    cid, [plain, masked] = ready(env, kind=kind, count=2)
    redacted(env, cid, masked)
    summary = env.client.get(f"{C}/{cid}").json()
    assert summary["redaction_required"] is False and summary["ai_ready"] is True
    recording = Recording(real_storage())
    result = load(env, cid, recording)
    assert recording.reads == [
        env.image_row(plain)["display_path"],
        env.image_row(masked)["redaction_path"],
    ]
    assert not any(p.startswith("originals/") for p in recording.reads)
    assert result[0].jpeg_bytes == content(env, cid, plain, "display")


def test_hash_mismatch_is_blocked(env: Env) -> None:
    cid, [iid] = ready(env)
    redacted(env, cid, iid)
    path = env.image_row(iid)["redaction_path"]
    real_storage().upload(path, encode(Image.new("RGB", (10, 10)), "JPEG"), "image/jpeg")
    assert blocked(env, cid).reason == "hash_mismatch"


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (lambda: _exif_jpeg(), "metadata_present"),
        (lambda: encode(Image.new("RGB", (10, 10)), "JPEG") + b"tail", "not_jpeg"),
        (lambda: encode(Image.new("RGB", (10, 10)), "PNG"), "not_jpeg"),
    ],
)
def test_display_metadata_or_structure_is_blocked(env: Env, make: Any, reason: str) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    real_storage().upload(env.image_row(iid)["display_path"], make(), "image/jpeg")
    assert blocked(env, cid).reason == reason


def _exif_jpeg() -> bytes:
    exif = Image.Exif()
    exif.get_ifd(0x8825)[1] = "N"
    return encode(Image.new("RGB", (10, 10)), "JPEG", exif=exif.tobytes())


def test_storage_failure_and_missing_object_are_blocked(env: Env) -> None:
    cid, [iid] = ready(env)
    redacted(env, cid, iid)
    failing = Faulty(real_storage(), fail={"download"})
    assert blocked(env, cid, failing).reason == "storage_unavailable"
    real_storage().delete([env.image_row(iid)["redaction_path"]])
    assert blocked(env, cid).reason == "object_missing"


def test_collection_status_gate(env: Env) -> None:
    body = env.created(1, "FLYER")
    cid = body["collection"]["id"]
    assert blocked(env, cid).reason == "collection_not_ready"  # UPLOADING
    assert blocked(env, str(uuid.uuid4())).reason == "collection_not_found"
    cid2, _ = ready(env, kind="FLYER")
    assert blocked(env, cid2, allowed=frozenset({"PROCESSING"})).reason == "collection_not_ready"


def test_blocked_reason_is_logged_without_bytes(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    cid, [iid] = ready(env)
    with caplog.at_level("WARNING", logger="app.modules.collection.ai_input"):
        blocked(env, cid)
    messages = [r.getMessage() for r in caplog.records]
    assert messages == [
        f"ai_input_blocked collection_id={cid} image_id={iid} reason=redaction_required"
    ]


# ═════════════════════════════ 리뷰 1차 회귀 ═════════════════════════════


MARKER = b"GPS_TEST_ONLY_7f3a"


def fake_rgb_icc() -> bytes:
    body = bytearray(132)
    body[16:20] = b"RGB "
    body[36:40] = b"acsp"
    body += MARKER
    body[0:4] = len(body).to_bytes(4, "big")
    return bytes(body)


def with_icc(icc: bytes) -> bytes:
    image = Image.effect_noise((120, 80), 60).convert("RGB")
    return encode(image, "JPEG", icc_profile=icc)


@pytest.mark.parametrize("kind", ["RECEIPT", "FLYER"])
def test_source_icc_never_reaches_ai_input(env: Env, kind: str) -> None:
    """원본 유래 ICC(시험 문자열 포함)는 display에는 남지만(T11, 관리자 보기용) 관문을 통과한
    바이트(가린 본·display 모두)에는 없다(S1-1)."""
    cid, [iid] = ready(env, kind=kind, data=[with_icc(fake_rgb_icc())])
    assert MARKER in content(env, cid, iid, "display")
    if kind == "RECEIPT":
        redacted(env, cid, iid, boxes=[{"x": 0, "y": 0, "width": 1, "height": 1}])
        assert MARKER not in content(env, cid, iid, "redacted")
    [item] = load(env, cid)
    assert MARKER not in item.jpeg_bytes and b"ICC_PROFILE" not in item.jpeg_bytes
    assert check_jpeg(item.jpeg_bytes) is None
    assert picture_of(item.jpeg_bytes).size == (120, 80)


def test_existing_display_with_bytes_after_icc_is_blocked(env: Env) -> None:
    """정상 프로필 뒤에 바이트가 붙은 기존 display 객체는 막는다(S1-1)."""
    from PIL import ImageCms

    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    cid, [iid] = ready(env, kind="FLYER")
    real_storage().upload(env.image_row(iid)["display_path"], with_icc(srgb + MARKER), "image/jpeg")
    assert blocked(env, cid).reason == "metadata_present"
    real_storage().upload(env.image_row(iid)["display_path"], with_icc(srgb), "image/jpeg")
    [item] = load(env, cid)
    assert b"ICC_PROFILE" not in item.jpeg_bytes


def test_display_without_image_data_is_blocked(env: Env) -> None:
    cid, [iid] = ready(env, kind="FLYER")
    real_storage().upload(
        env.image_row(iid)["display_path"], b"\xff\xd8\xff\xda\x00\x02\xff\xd9", "image/jpeg"
    )
    assert blocked(env, cid).reason == "not_jpeg"


@dataclass
class AfterDownload(Recording):
    hook: Any = None

    def download(self, path: str, max_bytes: int) -> bytes | None:
        data = super().download(path, max_bytes)
        if self.hook:
            hook, self.hook = self.hook, None
            hook()
        return data


def test_replace_during_load_is_blocked(env: Env) -> None:
    """내려받은 뒤 가린 본이 바뀌면 옛 바이트를 돌려주지 않는다(S2-1, 재확인으로 잡히는 범위)."""
    cid, [iid] = ready(env)
    rid = redacted(env, cid, iid)["redaction"]["id"]
    storage = AfterDownload(real_storage(), hook=lambda: redacted(env, cid, iid, base=rid))
    assert blocked(env, cid, storage).reason == "changed_during_load"


def test_unredact_during_load_is_blocked(env: Env) -> None:
    cid, [iid] = ready(env)
    rid = redacted(env, cid, iid)["redaction"]["id"]

    def unredact() -> None:
        r = env.client.delete(
            f"{C}/{cid}/images/{iid}/redaction", params={"base_redaction_id": rid}
        )
        assert r.status_code == 200

    assert blocked(env, cid, AfterDownload(real_storage(), hook=unredact)).reason in {
        "changed_during_load",
        "redaction_required",
    }


@contextmanager
def commit_then_lose_connection(monkeypatch: pytest.MonkeyPatch, step: str) -> Generator[None]:
    """`step`(repository 함수)을 부른 트랜잭션이 **커밋된 뒤** 연결이 끊긴 것처럼 예외를 낸다
    (서버는 커밋, 클라이언트는 결과를 모름 — 리뷰 S1-2)."""
    from app.modules.collection import repository

    armed: list[bool] = []
    real_step = getattr(repository, step)
    real_tx = psycopg.Connection.transaction

    def arm(*args: Any, **kwargs: Any) -> Any:
        armed.append(True)
        return real_step(*args, **kwargs)

    @contextmanager
    def transaction(self: Any, *args: Any, **kwargs: Any) -> Generator[Any]:
        with real_tx(self, *args, **kwargs) as tx:
            yield tx
        if armed:
            armed.clear()
            raise psycopg.OperationalError("connection lost after commit")

    monkeypatch.setattr(repository, step, arm)
    monkeypatch.setattr(psycopg.Connection, "transaction", transaction)
    yield
    monkeypatch.undo()


def test_put_commit_unknown_keeps_current_object(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """커밋 결과 불명이면 새 객체를 지우지 않는다 — DB가 가리키므로 그대로 유효하다."""
    cid, [iid] = ready(env)
    with commit_then_lose_connection(monkeypatch, "set_redaction"):
        r = put(env, cid, iid)
    assert r.status_code == 503, r.text
    row = env.image_row(iid)
    assert row["redaction_path"] is not None  # 서버는 커밋했다
    assert redacted_objects(cid) == [row["redaction_path"]]
    assert hashlib.sha256(content(env, cid, iid, "redacted")).hexdigest() == row["redaction_sha256"]
    assert len(load(env, cid)) == 1


def test_delete_commit_unknown_keeps_object(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """해제도 커밋이 확인된 뒤에만 지운다. 불명이면 남겨 둔다(커밋됐다면 T14 고아)."""
    cid, [iid] = ready(env)
    rid = redacted(env, cid, iid)["redaction"]["id"]
    path = env.image_row(iid)["redaction_path"]
    with commit_then_lose_connection(monkeypatch, "clear_redaction"):
        r = env.client.delete(
            f"{C}/{cid}/images/{iid}/redaction", params={"base_redaction_id": rid}
        )
    assert r.status_code == 503, r.text
    assert env.image_row(iid)["redaction_id"] is None
    assert redacted_objects(cid) == [path]


def scan_only(scan: bytes) -> bytes:
    data = encode(Image.effect_noise((40, 30), 60).convert("RGB"), "JPEG")
    sos = data.index(b"\xff\xda")
    return data[: sos + 2 + int.from_bytes(data[sos + 2 : sos + 4], "big")] + scan + b"\xff\xd9"


@pytest.mark.parametrize("scan", [b"\xff", b"\xff\xd0"], ids=["fill", "rst"])
def test_display_scan_without_image_data_is_blocked(env: Env, scan: bytes) -> None:
    """재리뷰 1 S2-2 재현 입력(스캔이 채움 FF 하나 / RST 하나)이 관문에서 막힌다."""
    cid, [iid] = ready(env, kind="FLYER")
    real_storage().upload(env.image_row(iid)["display_path"], scan_only(scan), "image/jpeg")
    assert blocked(env, cid).reason == "not_jpeg"


def test_display_larger_than_display_limit_is_blocked(env: Env) -> None:
    """디코드 전 크기 상한: 긴 변이 display 상한(4096)을 넘으면 디코드하지 않고 막는다."""
    cid, [iid] = ready(env, kind="FLYER")
    wide = encode(Image.new("RGB", (4097, 8), (10, 20, 30)), "JPEG")
    real_storage().upload(env.image_row(iid)["display_path"], wide, "image/jpeg")
    assert blocked(env, cid).reason == "too_large"
    edge = encode(Image.new("RGB", (4096, 8), (10, 20, 30)), "JPEG")
    real_storage().upload(env.image_row(iid)["display_path"], edge, "image/jpeg")
    assert len(load(env, cid)) == 1


def test_gate_decoder_busy_is_blocked(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """디코드 차례를 못 얻으면 decoder_busy로 막고 한 장도 돌려주지 않는다(fail-closed)."""
    from app.modules.collection import images

    cid, _ = ready(env, kind="FLYER")
    monkeypatch.setattr(images, "DECODE_WAIT_SECONDS", 0.01)
    with images.decode_turn():
        assert blocked(env, cid).reason == "decoder_busy"
    assert len(load(env, cid)) == 1
