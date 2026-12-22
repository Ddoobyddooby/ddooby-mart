# ruff: noqa: F811 — T11 픽스처(collector·env)를 가져와 같은 이름의 인자로 쓴다
"""평가 사례 내보내기(T20 export)를 실제 DB·로컬 Storage로 확인.

T11·T12·T13 테스트 환경(고유 마트, 끝에 수집 행·객체 전부 삭제)을 그대로 쓴다. 추출은 Mock이다.
평가 폴더는 pytest 임시 폴더(Git 밖)다.
"""

import json
import uuid
from pathlib import Path

import pytest

from app.evaluation import cases
from app.evaluation.workspace import EvalError, Workspace
from app.modules.collection.ai_input import AiInputBlocked, load_ai_inputs
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    Env,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    real_storage,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_extraction_api import extractor, start
from tests.db.test_redaction_api import api_conn, ready, redacted

pytestmark = collection_pytestmark


def pending_review(env: Env, kind: str, count: int) -> str:
    cid, ids = ready(env, kind, count)
    if kind == "RECEIPT":
        for iid in ids:
            redacted(env, cid, iid)
    with extractor(env):
        r = start(env, cid)
    assert r.status_code == 200 and r.json()["status"] == "PENDING_REVIEW", r.text
    return cid


def test_export_saves_gateway_bytes_and_empty_template(env: Env, tmp_path: Path) -> None:
    cid = pending_review(env, "RECEIPT", 2)
    ws = Workspace.open(tmp_path / "eval")
    with api_conn(env) as conn:
        info = cases.export(ws, conn, real_storage(), uuid.UUID(cid), "r01", "own_receipt")
        expected = load_ai_inputs(conn, real_storage(), uuid.UUID(cid), {"PENDING_REVIEW"})
    folder = ws.case_dir("r01")
    assert info.collection_type == "RECEIPT" and info.rights == "own_receipt"
    assert [m.position for m in info.images] == [1, 2]
    for image, meta in zip(expected, info.images, strict=True):
        data = (folder / meta.file).read_bytes()
        assert data == image.jpeg_bytes and meta.sha256 == cases.sha256(data)
    # 정답 틀은 비어 있다: mock 추출값(이름에 [Mock])이 들어가지 않는다
    truth_text = (folder / "truth.json").read_text()
    assert json.loads(truth_text) == cases.truth_template()
    assert "Mock" not in truth_text and "Mock" not in (folder / "case.json").read_text()
    # 미작성 틀은 검사에서 거부된다
    _, errors = cases.check(ws, ["r01"])
    assert errors and "정답 미완성" in errors[0]
    assert sorted(p.name for p in folder.iterdir()) == [
        "case.json",
        "image-1.jpg",
        "image-2.jpg",
        "truth.json",
    ]


def test_export_never_overwrites(env: Env, tmp_path: Path) -> None:
    cid = pending_review(env, "FLYER", 1)
    ws = Workspace.open(tmp_path / "eval")
    with api_conn(env) as conn:
        cases.export(ws, conn, real_storage(), uuid.UUID(cid), "f01", "store_permission")
        truth = ws.case_dir("f01") / "truth.json"
        truth.write_text("edited by user")
        with pytest.raises(EvalError, match="덮어쓰지 않는다"):
            cases.export(ws, conn, real_storage(), uuid.UUID(cid), "f01", "store_permission")
    assert truth.read_text() == "edited by user"


def test_uploaded_collection_is_not_exported(env: Env, tmp_path: Path) -> None:
    """가리기·추출 전(UPLOADED)은 관문이 막는다. 사례 폴더도 남지 않는다."""
    cid, _ = ready(env, "FLYER", 1)
    ws = Workspace.open(tmp_path / "eval")
    with api_conn(env) as conn, pytest.raises(AiInputBlocked) as blocked:
        cases.export(ws, conn, real_storage(), uuid.UUID(cid), "u01", "own_receipt")
    assert blocked.value.reason == "collection_not_ready"
    assert ws.case_ids() == [] and not list((ws.root / "cases").glob(".*"))


def test_unknown_collection_and_rights(env: Env, tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path / "eval")
    with api_conn(env) as conn:
        with pytest.raises(EvalError, match="수집이 없다"):
            cases.export(ws, conn, real_storage(), uuid.uuid4(), "x01", "own_receipt")
        with pytest.raises(EvalError, match="권리"):
            cases.export(ws, conn, real_storage(), uuid.uuid4(), "x01", "borrowed")
