# ruff: noqa: F811 — T11 픽스처(collector·env)를 가져와 같은 이름의 인자로 쓴다
"""AI 추출을 실제 DB·로컬 Storage로 확인 (T13, docs/api/contract.md 5.7절, T13 테스트 전략 P0).

외부 AI는 부르지 않는다: `get_setup`을 Mock provider로 바꾼다(호출 횟수·받은 바이트를 기록).
T11·T12 테스트의 환경(고유 마트, 끝에 수집·후보 행과 객체 전부 삭제)을 그대로 쓴다.
"""

import json
import threading
import typing
import uuid
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, cast

import psycopg
import pytest
from psycopg import sql

from app.core.config import get_settings
from app.modules.collection import repository as collection_repository
from app.modules.collection.ai_input import AiInputBlocked, BlockReason, load_ai_inputs
from app.modules.collection.schemas import CollectionStatus
from app.modules.extraction import repository as extraction_repository
from app.modules.extraction.budget import Budget
from app.modules.extraction.provider import MockExtractor, MockFailure, MockStep, mock_response
from app.modules.extraction.router import Setup, get_setup
from app.modules.extraction.service import Models
from tests.db.helpers import INTEGRITY, PRIVILEGE, violates
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    C,
    Env,
    Faulty,
    collection_objects,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    err,
    jpeg,
    real_storage,
    settings_for,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_redaction_api import Recording, api_conn, put, ready, redacted

pytestmark = collection_pytestmark  # Storage 변수 없으면 건너뜀(CI api-db는 CI_FORBID_SKIPS)

PROCESSING = frozenset({"PROCESSING"})


def item(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = json.loads(mock_response(1))["items"][0]
    base.update({"product_name": "신라면", "sale_price": 4500, **changes})
    return base


def response(*items: dict[str, Any]) -> str:
    document = {
        "store_name": "다산마트",
        "observed_at": "2026-12-21T10:30",
        "promotion_start": None,
        "promotion_end": None,
    }
    return json.dumps({"document": document, "items": list(items)}, ensure_ascii=False)


@contextmanager
def extractor(
    env: Env,
    *script: MockStep,
    fallback: str | None = "fb",
    budget: Budget | None = None,
    fingerprint: str | None = None,
) -> Generator[MockExtractor]:
    mock = MockExtractor(list(script) if script else None)
    app = cast(Any, env.client.app)
    setup = Setup(mock, Models("main", fallback), budget, fingerprint)
    app.dependency_overrides[get_setup] = lambda: setup
    try:
        yield mock
    finally:
        del app.dependency_overrides[get_setup]


def start(env: Env, cid: str):
    return env.client.post(f"{C}/{cid}/extraction")


def status_of(env: Env, cid: str) -> tuple[str, str | None]:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select status, failure_reason from app.collections where id = %s", (cid,)
        ).fetchone()
    assert row is not None
    return str(row[0]), cast(str | None, row[1])


def item_count(env: Env, cid: str) -> int:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select count(*) from app.collection_items where collection_id = %s", (cid,)
        ).fetchone()
    assert row is not None
    return int(cast(int, row[0]))


def to_processing(env: Env, cid: str) -> None:
    with env.migration_connect() as conn:
        conn.execute(
            "update app.collections set status = 'PROCESSING', processing_started_at = now()"
            " where id = %s",
            (cid,),
        )


def ready_flyer(env: Env, count: int = 1) -> tuple[str, list[str]]:
    return ready(env, "FLYER", count)


# ═════════════════════════════ 성공·결과 ═════════════════════════════


def test_extraction_creates_pending_review_candidates(env: Env) -> None:
    cid, _ = ready_flyer(env, 2)
    with extractor(env, response(item(), item(sale_price=0, evidence_images=[2]))) as mock:
        r = start(env, cid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "PENDING_REVIEW" and body["failure_reason"] is None
    assert body["extraction_model"] == "main" and len(mock.calls) == 1
    assert body["document"]["store_name"] == "다산마트"
    assert [i["item_no"] for i in body["items"]] == [1, 2]
    first, second = body["items"]
    assert first["status"] == "PENDING_REVIEW" and first["sale_price"] == "4500"
    assert first["review_errors"] == []
    # 범위 밖 값은 버리지 않고 그대로(문자열 "0") + 검수 오류
    assert second["sale_price"] == "0" and second["evidence_images"] == [2]
    assert second["review_errors"] == [{"field": "sale_price", "type": "out_of_range"}]
    assert env.client.get(f"{C}/{cid}/extraction").json() == body
    # 공개 가격은 생기지 않는다
    with env.migration_connect() as conn:
        row = conn.execute(
            "select count(*) from app.price_records pr join app.collection_items ci"
            " on ci.id = pr.collection_item_id where ci.collection_id = %s",
            (cid,),
        ).fetchone()
    assert row is not None and row[0] == 0


def test_collection_list_and_detail_show_new_status(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env):
        start(env, cid)
    assert env.client.get(f"{C}/{cid}").json()["status"] == "PENDING_REVIEW"
    listed = env.client.get(C, params={"status": "PENDING_REVIEW"}).json()["items"]
    assert cid in [c["id"] for c in listed]


def test_get_before_extraction(env: Env) -> None:
    cid, _ = ready_flyer(env)
    body = env.client.get(f"{C}/{cid}/extraction").json()
    assert body["status"] == "UPLOADED" and body["items"] == [] and body["document"] is None
    assert env.client.get(f"{C}/{uuid.uuid4()}/extraction").status_code == 404
    with extractor(env) as mock:
        missing = start(env, str(uuid.uuid4()))
    assert missing.status_code == 404 and mock.calls == []


# ═════════════════════ 응답으로 돌려줄 수 없는 수량 (리뷰 1차 S1) ═════════════════════


def test_unrepresentable_quantity_is_structure_error_and_fallback_is_readable(env: Env) -> None:
    """1e-39·1e-40은 응답 DecimalStr(40자)로 못 돌려줘 구조 오류 → 대체 채택. POST·GET 모두 정상."""
    cid, _ = ready_flyer(env)
    broken = response(item(), item(quantity=1e-39), item(quantity=1e-40))
    good = response(item(quantity=1e-38), item(quantity=-1.5), item())
    with extractor(env, broken, good) as mock:
        r = start(env, cid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PENDING_REVIEW" and r.json()["extraction_model"] == "fb"
    assert len(mock.calls) == 2
    got = env.client.get(f"{C}/{cid}/extraction")
    assert got.status_code == 200, got.text
    quantities = [i["quantity"] for i in got.json()["items"]]
    assert quantities == ["0." + "0" * 37 + "1", "-1.5", None]  # 1e-38 = 40자, 반올림 없음
    assert got.json()["items"][1]["review_errors"] == [
        {"field": "quantity", "type": "out_of_range"}
    ]


def test_unrepresentable_quantity_in_both_models_commits_nothing(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env, response(item(quantity=1e-39)), response(item(quantity=-1e-38))):
        r = start(env, cid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "FAILED" and r.json()["failure_reason"] == "invalid_structure"
    assert item_count(env, cid) == 0
    assert env.client.get(f"{C}/{cid}/extraction").status_code == 200


# ═════════════════════════════ 동시 조회 (리뷰 1차 S2) ═════════════════════════════


def test_get_does_not_mix_processing_status_with_finished_items(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET이 PROCESSING을 읽은 직후 다른 연결이 후보+PENDING_REVIEW를 커밋해도 섞어 내지 않는다."""
    cid, _ = ready_flyer(env)
    to_processing(env, cid)
    real = extraction_repository.get_extraction

    def then_finish(conn: Any, collection_id: uuid.UUID) -> Any:
        row = real(conn, collection_id)  # 동기화 지점: 첫 SELECT 뒤, 후보 조회 전
        with env.migration_connect() as other, other.transaction():
            other.execute(
                "insert into app.collection_items"
                " (collection_id, item_no, evidence_images, uncertain_fields)"
                " values (%s, 1, '{1}', '{}')",
                (cid,),
            )
            other.execute(
                "update app.collections set status = 'PENDING_REVIEW', processed_at = now(),"
                " extraction_model = 'main' where id = %s",
                (cid,),
            )
        return row

    monkeypatch.setattr(extraction_repository, "get_extraction", then_finish)
    stale = env.client.get(f"{C}/{cid}/extraction").json()
    assert stale["status"] == "PROCESSING" and stale["items"] == [] and stale["document"] is None
    monkeypatch.setattr(extraction_repository, "get_extraction", real)
    fresh = env.client.get(f"{C}/{cid}/extraction").json()
    assert fresh["status"] == "PENDING_REVIEW" and len(fresh["items"]) == 1


# ═════════════════════════════ 전이 커밋 결과 불명 (리뷰 1차 권고) ═════════════════════════════


def test_unknown_transition_commit_calls_neither_gateway_nor_model(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """전이는 실제로 커밋됐지만 응답 전에 연결이 끊긴 경우: 503, 관문·외부 호출 0회, PROCESSING."""
    from app.modules.extraction import service

    cid, _ = ready_flyer(env)
    gateway_calls: list[uuid.UUID] = []

    def committed_then_lost(conn: Any, setup: Any, collection_id: uuid.UUID, retry: bool) -> Any:
        # 전이 트랜잭션(행 잠금)을 통째로 바꿔 끼운다: 다른 연결로 커밋한 뒤 응답 전에 끊긴 것처럼
        to_processing(env, str(collection_id))
        raise psycopg.OperationalError("server closed the connection unexpectedly")

    def spy(conn: Any, storage: Any, collection_id: uuid.UUID, **_: Any) -> Any:
        gateway_calls.append(collection_id)
        raise AssertionError("관문을 부르면 안 된다")

    monkeypatch.setattr(service, "begin_attempt", committed_then_lost)
    monkeypatch.setattr(service, "load_ai_inputs", spy)
    with extractor(env) as mock:
        r = start(env, cid)
    assert r.status_code == 503 and r.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert gateway_calls == [] and mock.calls == []
    assert status_of(env, cid) == ("PROCESSING", None) and item_count(env, cid) == 0


# ═════════════════════════════ 외부 전송 관문 ═════════════════════════════


def test_sends_only_gateway_bytes_and_never_originals(env: Env) -> None:
    cid, ids = ready(env, "RECEIPT", 2)
    for iid in ids:
        redacted(env, cid, iid)
    recording = Recording(real_storage())
    with env.storage_override(recording), extractor(env) as mock:
        r = start(env, cid)
    assert r.status_code == 200, r.text
    assert all(path.startswith(f"redacted/{cid}/") for path in recording.reads)
    assert not any(path.startswith("originals/") for path in recording.reads)
    _, sent = mock.calls[0]
    assert [i.position for i in sent] == [1, 2]
    assert [str(i.image_id) for i in sent] == ids
    # 관문이 돌려주는 바이트(가린 본, ICC 없음) 그대로다. 처리 뒤 가린 본은 바뀌지 않으므로
    # 비교용으로만 지금 상태를 허용해 다시 읽는다
    with api_conn(env) as conn:
        again = load_ai_inputs(conn, real_storage(), uuid.UUID(cid), {"PENDING_REVIEW"})
    assert [i.jpeg_bytes for i in sent] == [i.jpeg_bytes for i in again]


def test_unredacted_receipt_is_refused_before_state_change(env: Env) -> None:
    cid, _ = ready(env, "RECEIPT", 1)
    with extractor(env) as mock:
        r = start(env, cid)
    assert err(r) == (409, "CONFLICT", "not_ai_ready")
    assert mock.calls == [] and status_of(env, cid) == ("UPLOADED", None)


def test_gateway_block_after_transition_fails_without_call(env: Env) -> None:
    cid, ids = ready(env, "RECEIPT", 1)
    redacted(env, cid, ids[0])
    with env.migration_connect() as conn:
        row = conn.execute(
            "select redaction_path from app.collection_images where id = %s", (ids[0],)
        ).fetchone()
    assert row is not None
    real_storage().delete([str(row[0])])  # 관문 4단계에서 object_missing
    with extractor(env) as mock:
        r = start(env, cid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "FAILED" and r.json()["failure_reason"] == "object_missing"
    assert r.json()["extraction_model"] is None
    assert mock.calls == [] and item_count(env, cid) == 0


@pytest.mark.parametrize("reason", typing.get_args(BlockReason))
def test_every_block_reason_fails_with_raw_reason_without_call(
    env: Env, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """관문 차단 사유 14종 전수(테스트 전략 P0): FAILED + 사유 원값 + 외부 호출 0회 + 후보 없음.

    관문은 가짜로 바꿔 끼운다(전이 커밋 뒤 PROCESSING으로 불렸는지도 본다).
    실제 관문 재현은 위 object_missing.
    """
    from app.modules.extraction import service

    seen: list[tuple[str, frozenset[str]]] = []

    def blocked(conn: Any, storage: Any, collection_id: uuid.UUID, *, allowed_statuses: Any) -> Any:
        row = conn.execute(
            "select status from app.collections where id = %s", (collection_id,)
        ).fetchone()
        seen.append((str(row["status"]), frozenset(allowed_statuses)))  # 앱 연결은 dict_row
        raise AiInputBlocked(cast(BlockReason, reason), collection_id)

    monkeypatch.setattr(service, "load_ai_inputs", blocked)
    cid, _ = ready_flyer(env)
    with extractor(env) as mock:
        r = start(env, cid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "FAILED" and body["failure_reason"] == reason
    assert body["extraction_model"] is None and body["items"] == []
    assert seen == [("PROCESSING", PROCESSING)]
    assert mock.calls == [] and item_count(env, cid) == 0
    assert status_of(env, cid) == ("FAILED", reason)


def test_unexpected_gateway_error_is_500_and_stays_processing(
    env: Env, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """차단 밖 예외: 기록 없이 500, PROCESSING 유지(T14 만료), 외부 0회, 로그에 수집 id."""
    from app.modules.extraction import service

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(service, "load_ai_inputs", broken)
    cid, _ = ready_flyer(env)
    with extractor(env) as mock:
        r = start(env, cid)
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert mock.calls == [] and item_count(env, cid) == 0
    assert status_of(env, cid) == ("PROCESSING", None)
    assert f"ai_extraction_aborted collection_id={cid} error_type=RuntimeError" in caplog.text


def test_gateway_only_accepts_processing_for_transmission(env: Env) -> None:
    cid, _ = ready_flyer(env)
    to_processing(env, cid)
    with api_conn(env) as conn:
        assert load_ai_inputs(conn, real_storage(), uuid.UUID(cid), PROCESSING)


# ═════════════════════════════ 처리 중 가린 본 변경 거부 ═════════════════════════════


def test_redaction_changes_rejected_after_processing(env: Env) -> None:
    cid, ids = ready(env, "RECEIPT", 2)
    first = redacted(env, cid, ids[0])["redaction"]["id"]
    # 대조군: UPLOADED에서는 바뀐다
    with api_conn(env) as conn, conn.transaction(force_rollback=True):
        conn.execute(
            "update app.collection_images set redaction_boxes = '[]', redaction_no_pii = true"
            " where id = %s",
            (ids[0],),
        )
    to_processing(env, cid)
    with api_conn(env) as conn:
        for statement in (
            # 교체(정상 값)
            "update app.collection_images set redaction_boxes = '[]', redaction_no_pii = true"
            " where id = %s",
            # 해제(7열 null)
            "update app.collection_images set redaction_id = null, redaction_path = null,"
            " redaction_boxes = null, redaction_no_pii = null, redaction_sha256 = null,"
            " redacted_at = null, redacted_by = null where id = %s",
        ):
            with violates(cast(Any, conn), INTEGRITY, "collection_images_status_rules"):
                conn.execute(statement, (ids[0],))
    assert env.image_row(ids[0])["redaction_id"] == uuid.UUID(first)
    # 미가림 이미지에 새 가림도 거부(API는 409 not_redactable)
    assert err(put(env, cid, ids[1])) == (409, "CONFLICT", "not_redactable")
    r = env.client.delete(
        f"{C}/{cid}/images/{ids[0]}/redaction", params={"base_redaction_id": first}
    )
    assert err(r) == (409, "CONFLICT", "not_redactable")


def test_redaction_waits_for_uncommitted_transition_then_fails(env: Env) -> None:
    """전이가 커밋되기 전 시작한 가린 본 변경도 전이 행 잠금을 기다린 뒤 거부된다(FOR SHARE)."""
    cid, ids = ready(env, "RECEIPT", 1)
    redacted(env, cid, ids[0])
    with api_conn(env) as mover, api_conn(env) as editor:
        mover.execute("begin")
        mover.execute(
            "update app.collections set status = 'PROCESSING', processing_started_at = now()"
            " where id = %s",
            (cid,),
        )
        editor.execute("set lock_timeout = '300ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            editor.execute(
                "update app.collection_images set redaction_boxes = '[]',"
                " redaction_no_pii = true where id = %s",
                (ids[0],),
            )
        mover.execute("commit")
        with violates(cast(Any, editor), INTEGRITY, "collection_images_status_rules"):
            editor.execute(
                "update app.collection_images set redaction_boxes = '[]',"
                " redaction_no_pii = true where id = %s",
                (ids[0],),
            )


def test_transition_waits_for_uncommitted_redaction(env: Env) -> None:
    """가린 본 변경이 먼저 잠그면 전이가 그 커밋을 기다린다(관문은 커밋된 새 값을 읽는다)."""
    cid, ids = ready(env, "RECEIPT", 1)
    redacted(env, cid, ids[0])
    with api_conn(env) as editor, api_conn(env) as mover:
        editor.execute("begin")
        editor.execute(
            "update app.collection_images set redaction_boxes = '[]', redaction_no_pii = true"
            " where id = %s",
            (ids[0],),
        )
        mover.execute("set lock_timeout = '300ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            extraction_repository.begin_processing(cast(Any, mover), uuid.UUID(cid))
        editor.execute("commit")
        assert extraction_repository.begin_processing(cast(Any, mover), uuid.UUID(cid))


# ═════════════════════════════ 중복·동시 시작 ═════════════════════════════


def test_second_start_is_refused_and_does_not_call(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env) as mock:
        assert start(env, cid).status_code == 200
        r = start(env, cid)
    assert err(r) == (409, "CONFLICT", "not_extractable")
    assert len(mock.calls) == 1 and item_count(env, cid) == 1


def test_concurrent_transition_has_one_winner(env: Env) -> None:
    cid, _ = ready_flyer(env)
    results: list[bool] = []
    with api_conn(env) as first, api_conn(env) as second:
        first.execute("begin")
        assert extraction_repository.begin_processing(cast(Any, first), uuid.UUID(cid))

        def loser() -> None:
            results.append(
                extraction_repository.begin_processing(cast(Any, second), uuid.UUID(cid))
            )

        thread = threading.Thread(target=loser)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive()  # 승자의 행 잠금을 기다린다
        first.execute("commit")
        thread.join(5)
    assert results == [False]
    assert status_of(env, cid) == ("PROCESSING", None)


def test_start_refused_while_processing(env: Env) -> None:
    cid, _ = ready_flyer(env)
    to_processing(env, cid)
    with extractor(env) as mock:
        assert err(start(env, cid)) == (409, "CONFLICT", "not_extractable")
    assert mock.calls == []


@pytest.mark.parametrize("kind", ["UPLOADING", "CANCELLED"])
def test_start_refused_before_upload_done(env: Env, kind: str) -> None:
    body = env.created(1, "FLYER")
    cid = body["collection"]["id"]
    if kind == "CANCELLED":
        assert env.client.post(f"{C}/{cid}/cancel").status_code == 200
    with extractor(env) as mock:
        assert err(start(env, cid)) == (409, "CONFLICT", "not_extractable")
    assert mock.calls == []


# ═════════════════════════════ 실패 기록 ═════════════════════════════


@pytest.mark.parametrize(
    ("script", "reason", "calls"),
    [
        ([MockFailure("timeout")], "timeout", 1),
        ([MockFailure("rate_limit")], "rate_limit", 1),
        ([MockFailure("upstream_error")], "upstream_error", 1),
        ([MockFailure("auth_error")], "auth_error", 1),
        ([MockFailure("network_error")], "network_error", 1),
        ([MockFailure("refusal")], "refusal", 1),
        ([MockFailure("incomplete")], "incomplete", 1),
        ([MockFailure("empty_response")], "empty_response", 1),
        (["{", "{"], "invalid_structure", 2),
        ([response()], "no_items", 1),
    ],
)
def test_failures_recorded_without_candidates(
    env: Env, script: Sequence[MockStep], reason: str, calls: int
) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env, *script) as mock:
        r = start(env, cid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "FAILED" and r.json()["failure_reason"] == reason
    assert len(mock.calls) == calls
    assert status_of(env, cid) == ("FAILED", reason) and item_count(env, cid) == 0


def test_fallback_result_is_adopted(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env, '{"items": 1}', response(item())) as mock:
        body = start(env, cid).json()
    assert body["status"] == "PENDING_REVIEW" and body["extraction_model"] == "fb"
    assert [model for model, _ in mock.calls] == ["main", "fb"]


def test_save_failure_rolls_back_candidates(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, _ = ready_flyer(env)

    def broken(*_: object) -> None:
        raise psycopg.errors.CheckViolation("injected")

    monkeypatch.setattr(extraction_repository, "mark_pending_review", broken)
    with extractor(env, response(item())):
        body = start(env, cid).json()
    assert body["status"] == "FAILED" and body["failure_reason"] == "save_failed"
    assert item_count(env, cid) == 0


def test_ai_unavailable_does_not_change_state(env: Env) -> None:
    cid, _ = ready_flyer(env)
    app = cast(Any, env.client.app)
    original = app.dependency_overrides[get_settings]
    openai = settings_for(env.api_login).model_copy(update={"ai_provider": "openai"})
    app.dependency_overrides[get_settings] = lambda: openai  # 키·모델 없음
    try:
        r = start(env, cid)
    finally:
        app.dependency_overrides[get_settings] = original
    assert err(r)[:2] == (503, "AI_UNAVAILABLE")
    assert status_of(env, cid) == ("UPLOADED", None)


# ═════════════════════════════ DB 규칙 ═════════════════════════════


ITEM_INSERT = (
    "insert into app.collection_items (collection_id, item_no, evidence_images,"
    " uncertain_fields) values (%s, 1, %s::smallint[], '{}')"
)


def test_items_only_while_processing_and_within_image_count(env: Env) -> None:
    cid, _ = ready_flyer(env, 2)
    with (
        api_conn(env) as conn,
        violates(cast(Any, conn), INTEGRITY, "collection_items_insert_rules"),
    ):
        conn.execute(ITEM_INSERT, (cid, "{1}"))  # UPLOADED
    to_processing(env, cid)
    with api_conn(env) as conn:
        with violates(cast(Any, conn), INTEGRITY, "collection_items_insert_rules"):
            conn.execute(ITEM_INSERT, (cid, "{3}"))  # 2장인데 3번
        with conn.transaction(force_rollback=True):
            conn.execute(ITEM_INSERT, (cid, "{1,2}"))


def test_status_transition_rules(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with api_conn(env) as conn:
        # PENDING_REVIEW는 후보 1개 이상
        to_processing(env, cid)
        with violates(cast(Any, conn), INTEGRITY, "collections_status_transition"):
            conn.execute(
                "update app.collections set status = 'PENDING_REVIEW', processed_at = now(),"
                " extraction_model = 'm' where id = %s",
                (cid,),
            )
        conn.execute(
            "update app.collections set status = 'FAILED', processed_at = now(),"
            " failure_reason = 'timeout' where id = %s",
            (cid,),
        )
        # FAILED → UPLOADED(되돌리기)는 관문 차단 사유만(T14a). timeout은 재시도 대상
        with violates(cast(Any, conn), INTEGRITY, "collections_status_transition"):
            conn.execute(
                "update app.collections set status = 'UPLOADED', processing_started_at = null,"
                " processed_at = null, failure_reason = null where id = %s",
                (cid,),
            )
        with violates(cast(Any, conn), INTEGRITY, "collections_status_transition"):
            conn.execute(
                "update app.collections set status = 'PENDING_REVIEW', failure_reason = null,"
                " extraction_model = 'm' where id = %s",
                (cid,),
            )
        # 처리 열은 전이와 함께만
        with violates(cast(Any, conn), INTEGRITY, "collections_extraction_columns"):
            conn.execute(
                "update app.collections set failure_reason = 'rate_limit' where id = %s", (cid,)
            )
    other, _ = ready_flyer(env)
    to_processing(env, other)
    with (
        api_conn(env) as conn,
        violates(cast(Any, conn), "23514", "collections_failure_reason_known"),
    ):
        conn.execute(
            "update app.collections set status = 'FAILED', processed_at = now(),"
            " failure_reason = 'oops' where id = %s",
            (other,),
        )


def test_uploading_cannot_jump_to_processing(env: Env) -> None:
    cid = env.created(1, "FLYER")["collection"]["id"]
    with (
        api_conn(env) as conn,
        violates(cast(Any, conn), INTEGRITY, "collections_status_transition"),
    ):
        conn.execute(
            "update app.collections set status = 'PROCESSING',"
            " processing_started_at = now() where id = %s",
            (cid,),
        )


def test_api_role_cannot_edit_or_delete_candidates(env: Env) -> None:
    cid, _ = ready_flyer(env)
    with extractor(env):
        start(env, cid)
    with api_conn(env) as conn:
        # 값 수정은 T16이 열었다. 근거·버전은 권한이 없고, 처리자 없는 수정은 트리거가 막는다
        for column in ("evidence_images", "version", "reviewed_at"):
            with violates(cast(Any, conn), PRIVILEGE):
                conn.execute(
                    sql.SQL(
                        "update app.collection_items set {0} = {0} where collection_id = %s"
                    ).format(sql.Identifier(column)),
                    (cid,),
                )
        with violates(cast(Any, conn), INTEGRITY, "collection_items_review_rules"):
            conn.execute(
                "update app.collection_items set sale_price = 1 where collection_id = %s", (cid,)
            )
        with violates(cast(Any, conn), PRIVILEGE):
            conn.execute("delete from app.collection_items where collection_id = %s", (cid,))


# ═════════════════════════════ 취소 가드(핫픽스) ═════════════════════════════


@dataclass
class StorageCalls(Faulty):
    """Storage 동작을 기록만 한다(실패는 넣지 않는다)."""

    calls: list[str] = field(default_factory=list[str])

    def _check(self, action: str) -> None:
        self.calls.append(action)


def collection_in(env: Env, status: str) -> str:
    """객체가 남아 있는 그 상태의 수집. CANCELLED는 한 번 취소해 객체를 지운 뒤다."""
    if status in ("UPLOADING", "CANCELLED"):
        body = env.created(1, "FLYER")
        cid = body["collection"]["id"]
        env.upload(body["uploads"][0], jpeg())
        if status == "CANCELLED":
            assert env.client.post(f"{C}/{cid}/cancel").status_code == 200
        return cid
    cid, _ = ready_flyer(env)
    if status == "PROCESSING":
        to_processing(env, cid)
    elif status in ("PENDING_REVIEW", "FAILED", "REJECTED", "COMPLETED"):
        with extractor(env, response() if status == "FAILED" else response(item())):
            started = start(env, cid)
        assert started.status_code == 200
        if status == "REJECTED":
            assert env.client.post(f"{C}/{cid}/reject").status_code == 200
        if status == "COMPLETED":  # 모두 반려하고 완료. 공개한 수집은 test_publish_api
            refs = [{"item_id": i["id"], "version": i["version"]} for i in started.json()["items"]]
            r = env.client.post(f"{C}/{cid}/complete", json={"reject_items": refs})
            assert r.status_code == 200, r.text
    assert status_of(env, cid)[0] == status  # 새 상태가 늘면 여기서 알려 준다
    return cid


@pytest.mark.parametrize("status", typing.get_args(CollectionStatus))
def test_cancel_only_from_uploading_or_cancelled(env: Env, status: str) -> None:
    cid = collection_in(env, status)
    assert env.client.get(f"{C}/{cid}").json()["status"] == status
    before = collection_objects(cid)
    spy = StorageCalls(real_storage())
    with env.storage_override(spy):
        r = env.client.post(f"{C}/{cid}/cancel")
    if status in ("UPLOADING", "CANCELLED"):
        assert r.status_code == 200 and r.json()["status"] == "CANCELLED", r.text
        assert r.json()["objects_deleted"] is True
        assert "list" in spy.calls and collection_objects(cid) == []
        return
    assert before, "거부 상태의 수집에는 지우면 안 되는 객체가 있어야 한다"
    assert err(r) == (409, "CONFLICT", "not_uploading")
    assert spy.calls == []
    assert env.client.get(f"{C}/{cid}").json()["status"] == status
    assert collection_objects(cid) == before


def uploading_ready_to_finalize(env: Env) -> str:
    body = env.created(1, "FLYER")
    cid, slot = body["collection"]["id"], body["uploads"][0]
    env.upload(slot, jpeg())
    assert env.verify(cid, slot["image_id"]).status_code == 200
    return cid


@pytest.mark.parametrize("status", typing.get_args(CollectionStatus))
def test_finalize_only_from_uploading_or_uploaded(env: Env, status: str) -> None:
    cid = uploading_ready_to_finalize(env) if status == "UPLOADING" else collection_in(env, status)
    before = env.client.get(f"{C}/{cid}").json()
    assert before["status"] == status
    r = env.client.post(f"{C}/{cid}/finalize")
    if status in ("UPLOADING", "UPLOADED"):
        assert r.status_code == 200 and r.json()["status"] == "UPLOADED", r.text
        return
    assert err(r) == (409, "CONFLICT", "not_uploading")
    after = env.client.get(f"{C}/{cid}").json()
    assert (after["status"], after["uploaded_at"]) == (before["status"], before["uploaded_at"])


def probe_while_finalize_reads(
    env: Env, monkeypatch: pytest.MonkeyPatch, cid: str, sql: typing.LiteralString
) -> tuple[list[str], Any]:
    """finalize가 응답(get_summary)을 읽는 순간 다른 연결에서 sql을 한 번 실행한다.
    잠금에 막히면 "blocked", 실행되면 "ran:<행 수>"."""
    real = collection_repository.get_summary
    seen: list[str] = []

    def probing(conn: Any, collection_id: uuid.UUID) -> Any:
        if not seen:
            with env.migration_connect() as other:
                other.execute("set lock_timeout = '300ms'")
                try:
                    seen.append(f"ran:{other.execute(sql, (cid,)).rowcount}")
                except psycopg.errors.LockNotAvailable:
                    seen.append("blocked")
        return real(conn, collection_id)

    monkeypatch.setattr(collection_repository, "get_summary", probing)
    r = env.client.post(f"{C}/{cid}/finalize")
    monkeypatch.undo()
    return seen, r


def test_first_finalize_reads_response_while_holding_row_lock(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """최초 확정: 다른 연결은 아직 UPLOADING을 보므로 조건부 UPDATE 대신 행 잠금 자체를 본다.
    커밋 뒤에 읽던 코드면 NOWAIT 잠금이 성공해 "ran:1"이 된다."""
    cid = uploading_ready_to_finalize(env)
    seen, r = probe_while_finalize_reads(
        env, monkeypatch, cid, "select 1 from app.collections where id = %s for update nowait"
    )
    assert seen == ["blocked"]
    assert r.status_code == 200 and r.json()["status"] == "UPLOADED", r.text


def test_repeated_finalize_holds_off_extraction_until_response_is_read(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """이미 커밋된 UPLOADED에 멱등 finalize: 응답을 읽는 동안 UPLOADED→PROCESSING 전이는 기다린다.
    커밋 뒤에 읽던 코드면 전이가 먼저 성공해("ran:1") 응답이 PROCESSING이 된다."""
    cid, _ = ready_flyer(env)
    seen, r = probe_while_finalize_reads(
        env,
        monkeypatch,
        cid,
        "update app.collections set status = 'PROCESSING', processing_started_at = now()"
        " where id = %s and status = 'UPLOADED'",
    )
    assert seen == ["blocked"]
    assert r.status_code == 200 and r.json()["status"] == "UPLOADED", r.text
    assert env.client.get(f"{C}/{cid}").json()["status"] == "UPLOADED"
