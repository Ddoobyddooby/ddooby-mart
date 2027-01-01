"""추출 평가 도구(T20): 평가 폴더·장부·정답 검사·실행(가짜 전송)·채점.

실제 OpenAI·실제 사진·정답을 쓰지 않는다. 이미지는 합성 바이트, 전송은 `MockExtractor`·대역이다.
사례는 실제 export처럼 장부에 init·export 줄을 남기고 만든다(`make_case`).
"""

import itertools
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.cli import evaluate_extraction
from app.evaluation import cases, ledger, runner, scoring
from app.evaluation import workspace as workspace_module
from app.evaluation.workspace import EvalError, Workspace, dump_json, write_replace
from app.modules.extraction.budget import PRICES, max_cost, usage_cost
from app.modules.extraction.provider import (
    DocumentExtractor,
    MockExtractor,
    MockFailure,
    Reply,
    Usage,
)

MODEL = "gpt-6-luna"
OTHER = "gpt-6.1-terra"
PRICE = PRICES[MODEL]
MAX = max_cost(PRICE, 1)
SECRET_NAME = "비밀상품명"
SECRET_STORE = "비밀마트"
SECRET_PRICE = 987654
STAGE_LIMIT = ledger.STAGE_LIMIT_PER_TYPE  # 실제 값(아래 픽스처가 대부분의 시험에서 늘린다)


@pytest.fixture(autouse=True)
def roomy_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    """단계 한도(유형별 1장)는 전용 시험에서만 본다. 나머지는 여러 사례를 보낸다."""
    monkeypatch.setattr(ledger, "STAGE_LIMIT_PER_TYPE", 100)


def item(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "product_name": SECRET_NAME,
        "brand": None,
        "quantity": 500.0,
        "quantity_unit": "g",
        "pack_count": None,
        "barcode": None,
        "price_type": "REGULAR",
        "sale_price": SECRET_PRICE,
        "regular_price": None,
        "buy_count": None,
        "free_count": None,
        "bundle_quantity": None,
        "condition_description": None,
    }
    base.update(changes)
    return base


def extracted(*items: dict[str, Any], store: str | None = SECRET_STORE) -> str:
    rows = [
        {"evidence_images": [1], "uncertain_fields": [], **i}
        for i in items  # 정답 품목 모양 + 모델 전용 두 필드
    ]
    document = {
        "store_name": store,
        "observed_at": None,
        "promotion_start": None,
        "promotion_end": None,
    }
    return json.dumps({"document": document, "items": rows}, ensure_ascii=False)


def make_case(
    ws: Workspace,
    case_id: str,
    items: list[dict[str, Any]] | None = None,
    *,
    status: str = "complete",
    kind: str = "RECEIPT",
    store: str | None = SECRET_STORE,
    data: bytes | None = None,
) -> Path:
    """export와 같은 결과(장부 init·export 줄 + 사례 폴더)를 만든다."""
    data = data or f"synthetic-jpeg-{case_id}".encode()
    digest = cases.sha256(data)
    rights = ledger.RIGHTS_BY_TYPE[kind]
    book = ledger.read_ledger(ws)
    ledger.ensure_initialized(ws, book)
    ledger.append(
        ws,
        book,
        {
            "type": "export",
            "case_id": case_id,
            "collection_type": kind,
            "rights": rights,
            "image_sha256": digest,
            "at": "2026-12-22T00:00:00+00:00",
        },
    )
    folder = ws.case_dir(case_id)
    folder.mkdir(parents=True)
    (folder / "image-1.jpg").write_bytes(data)
    info = {
        "case_id": case_id,
        "collection_type": kind,
        "rights": rights,
        "exported_at": "2026-12-22T00:00:00+00:00",
        "images": [{"position": 1, "file": "image-1.jpg", "sha256": digest}],
    }
    (folder / "case.json").write_bytes(dump_json(info))
    truth = {
        "status": status,
        "document": {**cases.EMPTY_DOCUMENT, "store_name": store},
        "items": items if items is not None else [item()],
    }
    (folder / "truth.json").write_bytes(dump_json(truth))
    return folder


def record_call(ws: Workspace, case_id: str, cost: int, *, model: str = MODEL) -> None:
    """이전 실행에서 `case_id`·`model`로 `cost`를 쓴 호출(장부 예약·정산 + 결과 파일)."""
    book = ledger.read_ledger(ws)
    exported = book.exports[case_id]
    call_id = f"old-{model}-{case_id}"
    ledger.append(
        ws,
        book,
        {
            "type": "reserve",
            "call_id": call_id,
            "case_id": case_id,
            "model": model,
            "image_sha256": exported.image_sha256,
            "collection_type": exported.collection_type,
            "max_micro": cost,
            "at": "x",
        },
    )
    ledger.append(
        ws, book, {"type": "settle", "call_id": call_id, "cost_micro": cost, "basis": "usage"}
    )
    truth = (ws.case_dir(case_id) / "truth.json").read_bytes()
    result = {
        "call_id": call_id,
        "case_id": case_id,
        "model": model,
        "image_sha256": exported.image_sha256,
        "collection_type": exported.collection_type,
        "max_micro": cost,
        "outcome": "reply",
        "failure_reason": None,
        "response_text": extracted(item()),
        "truth_sha256": cases.sha256(truth),
        "input_tokens": 1,
        "output_tokens": 1,
        "cost_micro": cost,
        "cost_basis": "usage",
        "latency_ms": 1,
        "sent_at": "x",
    }
    write_replace(ws.run_path(model, case_id), dump_json(result))


def spent(ws: Workspace, cost: int, model: str = MODEL) -> None:
    """다른 사례(old, 가격표)로 이미 `cost`를 쓴 상태. 실행 시험은 사례 ID를 명시한다."""
    make_case(ws, "old", kind="PRICE_TAG")
    record_call(ws, "old", cost, model=model)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace.open(tmp_path / "eval")


def never() -> DocumentExtractor:
    raise AssertionError("전송기를 만들었다")


def factory(mock: DocumentExtractor):
    return lambda: mock


def ledger_lines(ws: Workspace) -> list[dict[str, Any]]:
    if not ws.ledger_path.exists():
        return []
    return [json.loads(line) for line in ws.ledger_path.read_text(encoding="utf-8").splitlines()]


def call_lines(ws: Workspace) -> list[dict[str, Any]]:
    return [e for e in ledger_lines(ws) if e["type"] in ("reserve", "settle", "release")]


def result_of(ws: Workspace, case_id: str, model: str = MODEL) -> dict[str, Any]:
    return json.loads(ws.run_path(model, case_id).read_text(encoding="utf-8"))


def load(ws: Workspace, case_id: str) -> cases.Case:
    return cases.load_case(ws, ledger.read_ledger(ws), case_id)


def drop_last_lines(ws: Workspace, count: int) -> None:
    lines = ws.ledger_path.read_text(encoding="utf-8").splitlines(keepends=True)
    ws.ledger_path.write_text("".join(lines[:-count]), encoding="utf-8")


# ═════════════════════════════ 평가 폴더 ═════════════════════════════


@pytest.mark.parametrize("marker", ["dir", "file"])  # 일반 저장소·worktree(.git 파일)
def test_git_folder_is_refused(tmp_path: Path, marker: str) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    if marker == "dir":
        (repo / ".git").mkdir()
    else:
        (repo / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    for target in (repo, repo / "deep" / "eval"):
        with pytest.raises(EvalError, match="Git"):
            Workspace.open(target)
    assert not (repo / "deep").exists()  # 거부 전에 폴더를 만들지 않는다


def test_this_repository_is_refused() -> None:
    with pytest.raises(EvalError, match="Git"):
        Workspace.open(Path(__file__).parent / "eval-here")


def test_permissions_are_private(ws: Workspace) -> None:
    mock = MockExtractor([extracted(item())])
    make_case(ws, "c1")
    runner.run(ws, MODEL, [], True, factory(mock))
    if os.name == "posix":
        assert ws.root.stat().st_mode & 0o777 == 0o700
        for path in (ws.ledger_path, ws.run_path(MODEL, "c1")):
            assert path.stat().st_mode & 0o777 == 0o600
        assert ws.run_path(MODEL, "c1").parent.stat().st_mode & 0o077 == 0


def test_lock_refuses_second_command(ws: Workspace) -> None:
    make_case(ws, "c1")
    with ws.locked(), pytest.raises(EvalError, match="다른 평가 명령"):
        runner.run(ws, MODEL, [], False, never)


@pytest.mark.skipif(os.name != "posix", reason="POSIX 권한")
def test_existing_open_folder_is_refused_and_left_unchanged(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o755)
    with pytest.raises(EvalError, match="chmod 700"):
        Workspace.open(shared)
    assert shared.stat().st_mode & 0o777 == 0o755  # 조용히 바꾸지 않는다
    assert not (shared / "cases").exists()
    os.chmod(shared, 0o700)
    assert Workspace.open(shared).root == shared.resolve()


@pytest.mark.skipif(os.name != "posix", reason="POSIX 권한")
def test_new_folders_are_private_including_parents(tmp_path: Path) -> None:
    os.chmod(tmp_path, 0o755)
    ws = Workspace.open(tmp_path / "a" / "b" / "eval")
    for folder in (tmp_path / "a", tmp_path / "a" / "b", ws.root):
        assert folder.stat().st_mode & 0o777 == 0o700
    assert tmp_path.stat().st_mode & 0o777 == 0o755  # 이미 있던 상위 폴더는 그대로


# ── 6번: 링크·중첩 .git ──


@pytest.mark.skipif(os.name != "posix", reason="심볼릭 링크")
@pytest.mark.parametrize(
    "where", ["runs", "scores", "cases/c1/truth.json", "ledger.jsonl", ".lock"]
)
def test_links_inside_are_refused_before_anything(
    ws: Workspace, tmp_path: Path, where: str
) -> None:
    make_case(ws, "c1")
    outside = tmp_path / "outside"
    (outside / ".git").mkdir(parents=True)  # 링크 대상이 Git 작업 폴더라도 따라가지 않는다
    link = ws.root / where
    if where in ("runs", "scores"):
        os.symlink(outside, link)
    elif where == ".lock":
        os.symlink(outside / "lock", link)
    else:
        shutil.move(link, outside / link.name)
        os.symlink(outside / link.name, link)
    before = sorted(p.name for p in outside.iterdir())
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match="심볼릭 링크"):
        runner.run(ws, MODEL, [], True, factory(mock))
    for command in (lambda: scoring.score_and_write(ws), lambda: ws.locked().__enter__()):
        with pytest.raises(EvalError, match="심볼릭 링크"):
            command()
    assert mock.calls == [] and sorted(p.name for p in outside.iterdir()) == before


def test_nested_git_inside_is_refused(ws: Workspace) -> None:
    make_case(ws, "c1")
    (ws.root / "scores" / ".git").mkdir(parents=True)
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match=r"\.git"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == []


# ── 3번: 끝까지 쓰기 ──


def test_bytes_are_written_as_is(ws: Workspace) -> None:
    """Windows가 줄바꿈 바이트를 바꾸면 사진이 깨지고 장부의 해시와 어긋난다."""
    data = b"\xff\xd8\n\r\n\x1a\x00\xff\xd9\n"
    for name, write in (
        ("new", workspace_module.write_new),
        ("replace", workspace_module.write_replace),
        ("append", workspace_module.append_line),
    ):
        path = ws.root / name
        write(path, data)
        assert path.read_bytes() == data, name


def test_partial_writes_are_completed(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    real = workspace_module._write  # pyright: ignore[reportPrivateUsage]

    def short(fd: int, data: memoryview) -> int:
        return real(fd, data[:5])  # 한 번에 5바이트만 써진다

    monkeypatch.setattr(workspace_module, "_write", short)
    make_case(ws, "c1")
    runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    assert [e["type"] for e in ledger_lines(ws)] == ["init", "export", "reserve", "settle"]
    assert result_of(ws, "c1")["response_text"] == extracted(item())


def failing_on(marker: bytes):
    real = workspace_module._write  # pyright: ignore[reportPrivateUsage]

    def fake(fd: int, data: memoryview) -> int:
        return 0 if marker in bytes(data) else real(fd, data)

    return fake


def test_reserve_write_failure_sends_nothing(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_case(ws, "c1")
    monkeypatch.setattr(workspace_module, "_write", failing_on(b'"type": "reserve"'))
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match="c1: 장부에 예약을 쓰지 못해 보내지 않았다") as error:
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == [] and call_lines(ws) == []
    assert str(ws.root) not in str(error.value) and "write returned" not in str(error.value)


def test_fsync_failure_sends_nothing(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    make_case(ws, "c1")

    def broken(fd: int) -> None:
        raise OSError("fsync")

    monkeypatch.setattr(workspace_module.os, "fsync", broken)
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match="보내지 않았다"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == []


def test_unknown_record_write_failure_releases_and_sends_nothing(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_case(ws, "c1")
    with monkeypatch.context() as m:
        m.setattr(workspace_module, "_write", failing_on(b'"outcome": "unknown"'))
        mock = MockExtractor([extracted(item())])
        with pytest.raises(EvalError, match="보내지 않았다"):
            runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == [] and [e["type"] for e in call_lines(ws)] == ["reserve", "release"]
    assert ws.run_files() == []  # 쓰다 만 임시 파일도 남지 않는다
    again = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    assert again.sent == ["c1"]


def test_settle_write_failure_leaves_unknown_at_maximum(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_case(ws, "c1")
    with monkeypatch.context() as m:
        m.setattr(workspace_module, "_write", failing_on(b'"type": "settle"'))
        mock = MockExtractor([extracted(item())])
        with pytest.raises(EvalError, match=r"c1: 보낸 뒤 정산을 장부에 쓰지 못했다.*최대액"):
            runner.run(ws, MODEL, [], True, factory(mock))
    assert len(mock.calls) == 1 and [e["type"] for e in call_lines(ws)] == ["reserve"]
    assert result_of(ws, "c1")["outcome"] == "unknown"
    assert runner.run(ws, MODEL, [], True, never).skipped == ["c1"]
    summary = scoring.score(ws).summary
    assert "결과 불명(보냈는지 모름) 1: c1" in summary
    assert (
        f"장부 비용 {scoring.usd(MAX)} = 채점 $0.000000 + 불명·유실 {scoring.usd(MAX)}" in summary
    )


# ═════════════════════════════ 정답 검사 ═════════════════════════════


def test_check_accepts_complete_and_rejects_draft(ws: Workspace) -> None:
    make_case(ws, "ok")
    make_case(ws, "draft", status="draft")
    passed, errors = cases.check(ws, ["ok", "draft"])
    assert passed == ["ok"] and len(errors) == 1 and errors[0].startswith("draft: 정답 미완성")


def test_template_is_draft_and_empty() -> None:
    template = cases.truth_template()
    assert template["status"] == "draft" and template["items"] == []
    assert all(v is None for v in template["document"].values())  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType,reportUnknownVariableType]


@pytest.mark.parametrize(
    "bad",
    [
        {"sale_price": "987654"},  # 문자열 숫자
        {"sale_price": 9876.5},  # 실수 금액
        {"price_type": "regular"},  # 미등록 유형
        {"evidence_images": [1]},  # 모델 전용 필드
        {"uncertain_fields": []},
    ],
)
def test_check_rejects_wrong_shape_without_echoing_values(
    ws: Workspace, bad: dict[str, Any]
) -> None:
    make_case(ws, "c1", [item(**bad)])
    _, errors = cases.check(ws, ["c1"])
    assert len(errors) == 1 and "형식 오류" in errors[0]
    assert SECRET_NAME not in errors[0] and "987654" not in errors[0]


def test_check_rejects_tampered_image_and_metadata(ws: Workspace) -> None:
    folder = make_case(ws, "img")
    (folder / "image-1.jpg").write_bytes(b"changed")
    folder = make_case(ws, "meta")
    info = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    info["images"][0]["sha256"] = cases.sha256(b"changed")
    (folder / "case.json").write_bytes(dump_json(info))
    _, errors = cases.check(ws, ["img", "meta"])
    assert "sha256이 장부와 다르다" in errors[0] and "내보내기 기록과 다르다" in errors[1]


def test_cli_check_output_has_no_raw_values(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1", [item(sale_price="987654")])
    assert evaluate_extraction.main(["--dir", str(ws.root), "check"]) == 1
    out = capsys.readouterr().out
    assert "통과 0/1" in out and SECRET_NAME not in out and "987654" not in out


def write_truth(ws: Workspace, case_id: str, truth: dict[str, Any]) -> None:
    (ws.case_dir(case_id) / "truth.json").write_text(
        json.dumps(truth, ensure_ascii=False), encoding="utf-8"
    )


def test_omitted_optional_keys_are_null(ws: Workspace) -> None:
    make_case(ws, "c1")
    minimal = {"product_name": "가상상품", "price_type": "REGULAR", "sale_price": 1000}
    write_truth(ws, "c1", {"status": "complete", "items": [minimal]})  # document도 생략
    case = load(ws, "c1")
    [got] = case.truth.items
    assert got.brand is None and got.barcode is None and got.sale_price == 1000
    assert case.truth.document.store_name is None
    write_truth(
        ws,
        "c1",
        {
            "status": "complete",
            "document": {"observed_at": "2026-12-22"},
            "items": [{**minimal, "sale_price": None}],
        },
    )  # 값 null은 허용
    assert load(ws, "c1").truth.document.observed_at == "2026-12-22"


@pytest.mark.parametrize("key", ["product_name", "price_type", "sale_price"])
def test_required_item_keys_must_be_present(ws: Workspace, key: str) -> None:
    make_case(ws, "c1")
    minimal = {"product_name": "가상상품", "price_type": "REGULAR", "sale_price": 1000}
    del minimal[key]
    write_truth(ws, "c1", {"status": "complete", "items": [minimal]})
    _, [error] = cases.check(ws, ["c1"])
    assert f"items.0.{key}:missing" in error


@pytest.mark.parametrize(
    "truth",
    [
        {"status": "complete", "items": [{**item(), "sale_prcie": 1}]},  # 품목 키 오타
        {"status": "complete", "document": {"store": "x"}, "items": [item()]},  # 문서 키 오타
        {"status": "complete", "items": [item()], "note": "x"},  # 최상위 모르는 키
    ],
)
def test_unknown_keys_are_still_rejected(ws: Workspace, truth: dict[str, Any]) -> None:
    make_case(ws, "c1")
    write_truth(ws, "c1", truth)
    _, [error] = cases.check(ws, ["c1"])
    assert "extra_forbidden" in error


def test_complete_without_items_is_rejected(ws: Workspace) -> None:
    make_case(ws, "c1", [])
    _, [error] = cases.check(ws, ["c1"])
    assert "품목이 없다" in error
    make_case(ws, "c2", [], status="draft")  # 작성 중 빈 품목은 미완성으로만 거부
    assert "정답 미완성" in cases.check(ws, ["c2"])[1][0]


# ── 8번: 오류 위치에 모르는 키 이름을 쓰지 않는다 ──


def test_unknown_key_name_is_not_echoed(ws: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    make_case(ws, "c1")
    write_truth(ws, "c1", {"status": "complete", "items": [{**item(), "PRIVATE_TEST_FIELD": 1}]})
    _, [error] = cases.check(ws, ["c1"])
    assert "items.0.<알 수 없는 키>:extra_forbidden" in error and "PRIVATE" not in error
    assert evaluate_extraction.main(["--dir", str(ws.root), "check"]) == 1
    captured = capsys.readouterr()
    assert "PRIVATE" not in captured.out + captured.err


def test_free_text_failure_reason_is_refused_everywhere(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1")
    runner.run(ws, MODEL, [], True, factory(MockExtractor([MockFailure("timeout")])))
    result = result_of(ws, "c1")
    result["failure_reason"] = "PRIVATE_TEST_REASON"
    write_replace(ws.run_path(MODEL, "c1"), dump_json(result))
    with pytest.raises(EvalError, match="형식"):
        scoring.score(ws)
    assert evaluate_extraction.main(["--dir", str(ws.root), "score"]) == 1
    captured = capsys.readouterr()
    assert "PRIVATE" not in captured.out + captured.err
    assert not (ws.root / "scores").exists()


# ── 7번: 권리·출처 ──


def test_rights_must_fit_type_in_ledger_and_case(ws: Workspace) -> None:
    book = ledger.read_ledger(ws)
    ledger.ensure_initialized(ws, book)
    with pytest.raises(EvalError, match="장부 규칙"):
        ledger.append(
            ws,
            book,
            {
                "type": "export",
                "case_id": "f1",
                "collection_type": "FLYER",
                "rights": "own_receipt",
                "image_sha256": cases.sha256(b"x"),
                "at": "x",
            },
        )
    folder = make_case(ws, "f2", kind="FLYER")
    info = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    info["rights"] = "own_receipt"
    (folder / "case.json").write_bytes(dump_json(info))
    assert "내보내기 기록과 다르다" in cases.check(ws, ["f2"])[1][0]


def test_hand_made_case_without_export_is_refused(ws: Workspace) -> None:
    """관문을 거치지 않은 사본(JPEG도 아닌 바이트 + 맞춘 해시)은 보내지 않는다."""
    make_case(ws, "c1")
    folder = ws.case_dir("fake")
    shutil.copytree(ws.case_dir("c1"), folder)
    (folder / "image-1.jpg").write_bytes(b"not a jpeg")
    info = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    info |= {"case_id": "fake"}
    info["images"][0]["sha256"] = cases.sha256(b"not a jpeg")
    (folder / "case.json").write_bytes(dump_json(info))
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match="fake: 장부에 내보내기 기록이 없다"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == []


def test_same_image_cannot_be_registered_twice(ws: Workspace) -> None:
    make_case(ws, "t1", data=b"same-bytes")
    with pytest.raises(EvalError, match="장부 규칙"):
        make_case(ws, "t2", data=b"same-bytes")


def test_more_than_one_image_is_refused(ws: Workspace) -> None:
    folder = make_case(ws, "c1")
    info = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    info["images"].append({**info["images"][0], "position": 2, "file": "image-2.jpg"})
    (folder / "case.json").write_bytes(dump_json(info))
    assert "case.json 오류 (images:too_long)" in cases.check(ws, ["c1"])[1][0]


# ═════════════════════════════ 실행 ═════════════════════════════


def test_without_real_nothing_is_sent(ws: Workspace) -> None:
    make_case(ws, "c1")
    report = runner.run(ws, MODEL, [], False, never)
    assert report.pending == ["c1"] and report.planned_max_micro == MAX
    assert call_lines(ws) == [] and ws.run_files() == []


def test_cli_run_without_real_never_reads_key(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1")
    monkeypatch.setattr(evaluate_extraction, "_extractor", never)
    code = evaluate_extraction.main(["--dir", str(ws.root), "run", "--model", MODEL])
    assert code == 0 and "전송 없음" in capsys.readouterr().out


def test_any_invalid_case_stops_before_sending(ws: Workspace) -> None:
    make_case(ws, "a")
    make_case(ws, "b", status="draft")
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match="b: 정답 미완성"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == [] and call_lines(ws) == []


def test_unknown_model_price_is_refused(ws: Workspace) -> None:
    make_case(ws, "c1")
    with pytest.raises(EvalError, match="단가"):
        runner.run(ws, "unknown-model", [], False, never)


def test_reply_is_reserved_recorded_then_settled(ws: Workspace) -> None:
    make_case(ws, "c1")
    usage = Usage(3000, 700)
    seen: list[dict[str, Any]] = []

    class Peek:
        def request(self, images: Any, model: str) -> Reply:
            seen.append(result_of(ws, "c1"))  # 보내는 순간 디스크에 있는 기록
            seen.append(call_lines(ws)[-1])
            return Reply(extracted(item()), usage)

    report = runner.run(ws, MODEL, [], True, lambda: Peek())
    assert report.sent == ["c1"]
    reserve, settle = call_lines(ws)
    assert seen[0]["outcome"] == "unknown" and seen[0]["call_id"] == reserve["call_id"]
    assert seen[1] == reserve and reserve["max_micro"] == MAX
    assert reserve["image_sha256"] == cases.sha256(b"synthetic-jpeg-c1")
    assert settle == {
        "type": "settle",
        "call_id": reserve["call_id"],
        "cost_micro": usage_cost(PRICE, usage),
        "basis": "usage",
    }
    result = result_of(ws, "c1")
    assert result["call_id"] == reserve["call_id"] and result["outcome"] == "reply"
    assert result["response_text"] == extracted(item())
    assert result["truth_sha256"] == cases.sha256((ws.case_dir("c1") / "truth.json").read_bytes())
    assert (result["input_tokens"], result["output_tokens"]) == (3000, 700)
    assert report.spent_after_micro == usage_cost(PRICE, usage)


def test_mock_receives_the_exported_bytes(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([extracted(item())])
    runner.run(ws, MODEL, [], True, factory(mock))
    model, images = mock.calls[0]
    assert model == MODEL and [i.jpeg_bytes for i in images] == [b"synthetic-jpeg-c1"]


def test_same_case_and_model_is_sent_once(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([extracted(item())])
    runner.run(ws, MODEL, [], True, factory(mock))
    again = runner.run(ws, MODEL, [], True, factory(mock))  # 스크립트보다 많이 부르면 실패
    assert again.skipped == ["c1"] and again.pending == [] and len(mock.calls) == 1


def test_repeated_case_id_is_sent_once(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([extracted(item()), extracted(item())])
    report = runner.run(ws, MODEL, ["c1", "c1"], True, factory(mock))
    assert len(mock.calls) == 1 and report.sent == ["c1"] and report.pending == ["c1"]
    assert report.skipped == []  # 중복은 계획 단계에서 없앤다
    assert [e["type"] for e in call_lines(ws)] == ["reserve", "settle"]


def test_unknown_result_keeps_maximum_and_blocks_resend(ws: Workspace) -> None:
    make_case(ws, "c1")

    class Boom:
        def request(self, images: Any, model: str) -> Reply:
            raise RuntimeError("lost")

    with pytest.raises(EvalError, match="결과 불명"):
        runner.run(ws, MODEL, [], True, lambda: Boom())
    assert [e["type"] for e in call_lines(ws)] == ["reserve"]
    assert ledger.read_ledger(ws).spent_micro == MAX
    assert result_of(ws, "c1")["outcome"] == "unknown"
    assert runner.run(ws, MODEL, [], True, never).skipped == ["c1"]


def test_sent_failure_without_usage_costs_maximum(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([MockFailure("upstream_error")])
    report = runner.run(ws, MODEL, [], True, factory(mock))
    assert report.failed == ["c1"]
    assert call_lines(ws)[-1]["basis"] == "max" and call_lines(ws)[-1]["cost_micro"] == MAX
    result = result_of(ws, "c1")
    assert result["outcome"] == "failure" and result["failure_reason"] == "upstream_error"


def test_failure_with_usage_is_settled_by_usage(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([MockFailure("refusal", Usage(10, 20))])
    runner.run(ws, MODEL, [], True, factory(mock))
    assert call_lines(ws)[-1]["cost_micro"] == usage_cost(PRICE, Usage(10, 20))


def test_surely_unsent_failure_is_released_and_retryable(ws: Workspace) -> None:
    make_case(ws, "c1")
    first = runner.run(
        ws, MODEL, [], True, factory(MockExtractor([MockFailure("network_error", sent=False)]))
    )
    assert first.released == ["c1"] and not ws.run_path(MODEL, "c1").exists()
    assert [e["type"] for e in call_lines(ws)] == ["reserve", "release"]
    assert ledger.read_ledger(ws).spent_micro == 0
    second = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    assert second.sent == ["c1"]


def test_released_call_with_leftover_unknown_file_is_cleaned(ws: Workspace) -> None:
    """해제 직후 끊겨 unknown 파일이 남아도 다시 보낼 수 있다."""
    make_case(ws, "c1")
    runner.run(
        ws, MODEL, [], True, factory(MockExtractor([MockFailure("network_error", sent=False)]))
    )
    book = ledger.read_ledger(ws)
    [call] = book.calls.values()
    unknown = runner._result(call, load(ws, "c1"), "x")  # pyright: ignore[reportPrivateUsage]
    write_replace(ws.run_path(MODEL, "c1"), dump_json(unknown))
    runner.run(ws, MODEL, [], False, never)
    assert not ws.run_path(MODEL, "c1").exists()  # 대조 때 정리한다
    report = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    assert report.sent == ["c1"]


def test_cumulative_cap_allows_exactly_the_cap(ws: Workspace) -> None:
    make_case(ws, "c1")
    spent(ws, runner.CAP_MICRO - MAX)
    report = runner.run(ws, MODEL, ["c1"], True, factory(MockExtractor([extracted(item())])))
    assert report.sent == ["c1"] and report.blocked == []


def test_cumulative_cap_blocks_one_micro_over(ws: Workspace) -> None:
    make_case(ws, "c1")
    make_case(ws, "c2")
    spent(ws, runner.CAP_MICRO - MAX + 1)
    mock = MockExtractor([])
    report = runner.run(ws, MODEL, ["c1", "c2"], True, factory(mock))
    assert report.blocked == ["c1", "c2"] and mock.calls == []
    assert [e["call_id"] for e in call_lines(ws)] == ["old-gpt-6-luna-old"] * 2  # 예약도 안 함


def test_cap_is_shared_by_all_models_and_stops_midway(ws: Workspace) -> None:
    """상한은 모델과 실행을 합친 누적이다. 남은 돈이 최대액 한 건뿐이면 한 건만 보낸다."""
    make_case(ws, "c1")
    make_case(ws, "c2")
    spent(ws, runner.CAP_MICRO - 2 * MAX + 1, model=OTHER)  # 다른 모델이 쓴 돈
    mock = MockExtractor([Reply(extracted(item()), None)])  # 사용량 없음 → 최대액으로 정산
    report = runner.run(ws, MODEL, ["c1", "c2"], True, factory(mock))
    assert report.sent == ["c1"] and report.blocked == ["c2"] and len(mock.calls) == 1
    assert report.spent_after_micro == runner.CAP_MICRO - MAX + 1


def test_report_has_no_raw_values(ws: Workspace) -> None:
    make_case(ws, "c1")
    report = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    text = "\n".join(report.lines())
    assert SECRET_NAME not in text and str(SECRET_PRICE) not in text and SECRET_STORE not in text


# ── 5번: 실제 비용이 추정 최대액을 넘으면 ──


def test_overrun_is_recorded_in_full_and_stops_sending(ws: Workspace) -> None:
    make_case(ws, "c1")
    make_case(ws, "c2")
    big = Usage(200_000, 16_000)
    assert usage_cost(PRICE, big) > MAX
    mock = MockExtractor([Reply(extracted(item()), big)])
    report = runner.run(ws, MODEL, [], True, factory(mock))
    assert report.sent == ["c1"] and report.overrun == ["c1"] and report.blocked == ["c2"]
    assert call_lines(ws)[-1]["cost_micro"] == usage_cost(PRICE, big)  # 자르지 않는다
    with pytest.raises(EvalError, match="예약"):
        runner.run(ws, MODEL, ["c2"], True, never)  # 다음 실행도 막는다
    assert runner.run(ws, OTHER, ["c2"], False, never).pending == ["c2"]  # 계산만은 된다


# ── 1·2번: 승인 범위 ──


@pytest.mark.parametrize("flag", ["--r", "--re", "--rea"])
def test_abbreviated_real_flag_is_refused(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    make_case(ws, "c1")
    monkeypatch.setattr(evaluate_extraction, "_extractor", never)
    with pytest.raises(SystemExit) as exited:
        evaluate_extraction.main(["--dir", str(ws.root), "run", "--model", MODEL, flag])
    assert exited.value.code == 2 and call_lines(ws) == [] and ws.run_files() == []


def test_abbreviated_top_level_options_are_refused(ws: Workspace) -> None:
    with pytest.raises(SystemExit):
        evaluate_extraction.main(["--di", str(ws.root), "check"])


def test_real_is_refused_with_dir(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1")
    monkeypatch.setattr(evaluate_extraction, "_extractor", never)
    code = evaluate_extraction.main(["--dir", str(ws.root), "run", "--model", MODEL, "--real"])
    assert code == 1 and "기본 평가 폴더" in capsys.readouterr().err
    assert call_lines(ws) == []


def default_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, provider: str) -> Workspace:
    """기본 폴더를 임시 폴더로 바꾼다(실제 ~/ddooby-mart-eval을 건드리지 않는다)."""
    monkeypatch.setattr(workspace_module, "DEFAULT_DIR", tmp_path / "default-eval")
    settings = SimpleNamespace(ai_provider=provider)
    monkeypatch.setattr(evaluate_extraction, "get_settings", lambda: settings)
    return Workspace.open()


def test_real_is_refused_when_app_uses_openai(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = default_dir(monkeypatch, tmp_path, "openai")
    make_case(ws, "c1")
    monkeypatch.setattr(evaluate_extraction, "_extractor", never)
    assert evaluate_extraction.main(["run", "--model", MODEL, "--real"]) == 1
    assert "AI_PROVIDER=openai" in capsys.readouterr().err and call_lines(ws) == []


def test_real_runs_in_default_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = default_dir(monkeypatch, tmp_path, "mock")
    make_case(ws, "c1")
    mock = MockExtractor([extracted(item())])
    monkeypatch.setattr(evaluate_extraction, "_extractor", factory(mock))
    assert evaluate_extraction.main(["run", "--model", MODEL, "--real"]) == 0
    assert len(mock.calls) == 1


def test_stage_limit_is_one_per_type_and_model(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert STAGE_LIMIT == 1  # 3장 단계. 5장으로 올리는 것은 별도 커밋
    monkeypatch.setattr(ledger, "STAGE_LIMIT_PER_TYPE", STAGE_LIMIT)
    for n in range(1, 17):  # 리뷰 재현: 영수증 16사례
        make_case(ws, f"r{n:02d}")
    make_case(ws, "f01", kind="FLYER")
    dry = runner.run(ws, MODEL, [], False, never)
    assert dry.pending == ["f01", "r01"] and len(dry.over_stage) == 15
    mock = MockExtractor([extracted(item())] * 2)
    with pytest.raises(EvalError, match="단계 한도"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == [] and call_lines(ws) == []  # 하나라도 넘치면 아무것도 안 보냄
    report = runner.run(ws, MODEL, ["r01", "f01"], True, factory(mock))
    assert report.sent == ["r01", "f01"]  # 준 순서대로
    with pytest.raises(EvalError, match="단계 한도"):  # 다음 실행에도 누적으로 센다
        runner.run(ws, MODEL, ["r02"], True, never)
    other = MockExtractor([extracted(item())])
    assert runner.run(ws, OTHER, ["r02"], True, factory(other)).sent == ["r02"]  # 모델별


# ── 4·10·11번: 장부와 결과의 대조 ──


def sent_one(ws: Workspace) -> None:
    make_case(ws, "c1")
    runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    make_case(ws, "c2")


@pytest.mark.parametrize("damage", ["empty", "missing"])
def test_lost_ledger_blocks_send_and_score(ws: Workspace, damage: str) -> None:
    sent_one(ws)
    if damage == "empty":
        ws.ledger_path.write_bytes(b"")
    else:
        ws.ledger_path.unlink()
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match="이력 유실"):
        runner.run(ws, MODEL, ["c2"], True, factory(mock))
    with pytest.raises(EvalError, match="이력 유실"):
        scoring.score(ws)
    assert mock.calls == []


@pytest.mark.parametrize(
    ("drop", "message"),
    [(1, "정산되지 않은 호출에 확정 결과"), (2, "장부에 없는 결과 파일")],
)
def test_lost_ledger_lines_block_send_and_score(ws: Workspace, drop: int, message: str) -> None:
    sent_one(ws)
    # init·export는 두고 c1의 정산(1) 또는 예약·정산(2)을 온전한 줄 단위로 없앤다
    lines = ws.ledger_path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [x for x in lines if '"export"' in x or '"init"' in x]
    calls = [x for x in lines if '"export"' not in x and '"init"' not in x]
    ws.ledger_path.write_text("".join(kept[:2] + calls[: 2 - drop] + kept[2:]), encoding="utf-8")
    mock = MockExtractor([extracted(item())])
    with pytest.raises(EvalError, match=message):
        runner.run(ws, MODEL, ["c2"], True, factory(mock))
    with pytest.raises(EvalError, match=message):
        scoring.score(ws)
    assert mock.calls == []


def test_lost_unknown_reserve_line_blocks_resend(ws: Workspace) -> None:
    """결과 불명 예약만 있던 마지막 줄이 사라져도 unknown 결과 파일이 재전송을 막는다."""
    make_case(ws, "c1")

    class Boom:
        def request(self, images: Any, model: str) -> Reply:
            raise RuntimeError("lost")

    with pytest.raises(EvalError):
        runner.run(ws, MODEL, [], True, lambda: Boom())
    drop_last_lines(ws, 1)
    with pytest.raises(EvalError, match="장부에 없는 결과 파일"):
        runner.run(ws, MODEL, [], True, never)


def test_max_settlement_must_equal_reservation(ws: Workspace) -> None:
    make_case(ws, "c1")
    runner.run(ws, MODEL, [], True, factory(MockExtractor([MockFailure("timeout")])))
    text = ws.ledger_path.read_text(encoding="utf-8")
    ws.ledger_path.write_text(
        text.replace(f'"cost_micro": {MAX}', '"cost_micro": 0'), encoding="utf-8"
    )
    with pytest.raises(EvalError, match="손상"):
        runner.run(ws, MODEL, [], False, never)


@pytest.mark.parametrize(
    "line",
    [
        "not json",
        '{"type": "reserve", "call_id": "a"}',  # 키 부족
        '{"type": "settle", "call_id": "nope", "cost_micro": 1, "basis": "usage"}',  # 예약 없음
        '{"type": "init", "version": 1, "at": "x"}',  # init 두 번
    ],
)
def test_corrupt_ledger_sends_nothing(ws: Workspace, line: str) -> None:
    make_case(ws, "c1")
    with ws.ledger_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    mock = MockExtractor([])
    with pytest.raises(EvalError, match="손상"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == []


def test_unterminated_or_initless_ledger_is_corrupt(ws: Workspace) -> None:
    make_case(ws, "c1")
    text = ws.ledger_path.read_text(encoding="utf-8")
    ws.ledger_path.write_text(text.rstrip("\n"), encoding="utf-8")  # 끊긴 줄
    with pytest.raises(EvalError, match="손상"):
        ledger.read_ledger(ws)
    ws.ledger_path.write_text(
        "".join(text.splitlines(keepends=True)[1:]), encoding="utf-8"
    )  # init 없음
    with pytest.raises(EvalError, match="손상"):
        ledger.read_ledger(ws)


def test_double_settlement_is_corruption(ws: Workspace) -> None:
    spent(ws, 1)
    with ws.ledger_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "release", "call_id": "old-gpt-6-luna-old"}) + "\n")
    with pytest.raises(EvalError, match="손상"):
        ledger.read_ledger(ws)


def test_missing_result_file_blocks_send_and_score(ws: Workspace) -> None:
    sent_one(ws)
    ws.run_path(MODEL, "c1").unlink()
    with pytest.raises(EvalError, match="결과 파일이 없다"):
        runner.run(ws, MODEL, ["c2"], True, never)
    with pytest.raises(EvalError, match=r"gpt-6-luna/c1"):
        scoring.score(ws)


def test_copied_result_is_not_counted(ws: Workspace) -> None:
    make_case(ws, "a")
    make_case(ws, "b")
    runner.run(ws, MODEL, ["a"], True, factory(MockExtractor([extracted(item())])))
    copied = ws.run_path(MODEL, "b")
    shutil.copy(ws.run_path(MODEL, "a"), copied)
    with pytest.raises(EvalError, match="위치·형식과 맞지 않는다"):
        scoring.score(ws)
    result = result_of(ws, "a") | {"case_id": "b"}  # 사례 ID까지 고친 사본
    write_replace(copied, dump_json(result))
    with pytest.raises(EvalError, match="장부의 호출과 다르다"):
        scoring.score(ws)
    copied.unlink()
    summary = scoring.score(ws).summary
    assert "미실행 사례 1: b" in summary and "| 품목 recall | 1/1 (100.0%) |" in summary


def test_leftover_temp_result_is_cleaned(ws: Workspace) -> None:
    sent_one(ws)
    temp = ws.run_path(MODEL, "c1").with_name(".c1.json.dead.tmp")
    temp.write_text("half", encoding="utf-8")
    scoring.score(ws)
    assert not temp.exists()


def test_settled_but_lost_result_is_reported_with_cost(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_case(ws, "c1")
    make_case(ws, "c2")
    usage = Usage(100, 100)
    with monkeypatch.context() as m:
        m.setattr(workspace_module, "_write", failing_on(b'"outcome": "failure"'))
        mock = MockExtractor([Reply(extracted(item()), usage), MockFailure("timeout")])
        with pytest.raises(EvalError, match="정산 뒤 결과를 쓰지 못했다"):
            runner.run(ws, MODEL, [], True, factory(mock))
    assert runner.run(ws, MODEL, [], True, never).skipped == ["c1", "c2"]  # 다시 보내지 않음
    summary = scoring.score(ws).summary
    ok = usage_cost(PRICE, usage)
    assert "정산 후 결과 유실 1: c2" in summary and "확정 실패 0/1 (0.0%)" in summary
    assert (
        f"장부 비용 {scoring.usd(ok + MAX)} = 채점 {scoring.usd(ok)}"
        f" + 불명·유실 {scoring.usd(MAX)} + 제외 사례 $0.000000"
    ) in summary
    assert ledger.read_ledger(ws).spent_micro == ok + MAX


# ═════════════════════════════ 채점 ═════════════════════════════


def run_with(ws: Workspace, *steps: Any, model: str = MODEL) -> None:
    runner.run(ws, model, [], True, factory(MockExtractor(list(steps))))


def model_details(ws: Workspace) -> list[dict[str, Any]]:
    return scoring.score(ws).details["models"][MODEL]


def test_name_match_with_wrong_price_is_a_price_error(ws: Workspace) -> None:
    make_case(ws, "c1", [item()])
    run_with(ws, extracted(item(sale_price=1000)))
    [detail] = model_details(ws)
    [pair] = detail["pairs"]
    assert pair["fields"]["sale_price"]["verdict"] == "wrong"
    assert detail["missed_truth"] == [] and detail["extra_extracted"] == []


def test_matching_normalizes_names_and_breaks_ties_by_price() -> None:
    truth = [
        item(product_name="새우깡 90g", sale_price=1500),
        item(product_name="새우깡90G", sale_price=1200),
    ]
    got = [item(product_name="새우깡 90 g", sale_price=1200)]
    assert scoring.match(truth, got).pairs == [(1, 0)]  # 이름·규격 동점 → 판매가가 같은 쪽
    assert scoring.match([item(product_name="두부")], [item(product_name="콜라")]).pairs == []
    assert scoring.match([item(product_name=None)], [item(product_name=None)]).pairs == []


def test_greedy_matching_is_one_to_one() -> None:
    truth = [item(product_name="서울우유 1L"), item(product_name="서울우유 200mL")]
    got = [item(product_name="서울우유 1L"), item(product_name="서울우유 1L")]
    pairs = scoring.match(truth, got).pairs
    assert pairs[0] == (0, 0) and len({e for _, e in pairs}) == len(pairs)


# ── 9번: 규격이 가격보다 먼저, 입력 순서와 무관 ──


def field_correct(truth: list[dict[str, Any]], got: list[dict[str, Any]]) -> dict[str, int]:
    matching = scoring.match(truth, got)
    counts = {"quantity": 0, "sale_price": 0, "ambiguous": len(matching.ambiguous)}
    for ti, ei in matching.pairs:
        for name in ("quantity", "sale_price"):
            counts[name] += scoring.verdict(name, truth[ti][name], got[ei][name]) == "correct"
    return counts


@pytest.mark.parametrize(
    ("truth", "got", "expected"),
    [
        # 같은 이름·같은 가격, 규격만 다름(리뷰 재현 1)
        (
            [item(quantity=500.0, sale_price=1200), item(quantity=900.0, sale_price=1200)],
            [item(quantity=500.0, sale_price=1200), item(quantity=900.0, sale_price=1200)],
            {"quantity": 2, "sale_price": 2, "ambiguous": 0},
        ),
        # 가격만 뒤바뀜(리뷰 재현 2): 규격으로 짝짓고 가격 오류 2건
        (
            [item(quantity=500.0, sale_price=1200), item(quantity=900.0, sale_price=1800)],
            [item(quantity=500.0, sale_price=1800), item(quantity=900.0, sale_price=1200)],
            {"quantity": 2, "sale_price": 0, "ambiguous": 0},
        ),
        # 바코드가 규격보다 먼저
        (
            [item(barcode="111", quantity=500.0), item(barcode="222", quantity=900.0)],
            [item(barcode="222", quantity=500.0), item(barcode="111", quantity=900.0)],
            {"quantity": 0, "sale_price": 2, "ambiguous": 0},
        ),
    ],
)
def test_matching_prefers_identity_and_ignores_order(
    truth: list[dict[str, Any]], got: list[dict[str, Any]], expected: dict[str, int]
) -> None:
    for t in itertools.permutations(truth):
        for g in itertools.permutations(got):
            assert field_correct(list(t), list(g)) == expected


def test_indistinguishable_pairs_are_ambiguous() -> None:
    same = item(regular_price=None)
    assert scoring.match([same, same], [same, item(regular_price=2000)]).ambiguous == [
        (0, 0),
        (1, 1),
    ]
    assert scoring.match([same], [same, same]).ambiguous == [(0, 0)]


def test_ambiguous_and_nameless_counts_in_summary(ws: Workspace) -> None:
    make_case(ws, "c1", [item(), item(), item(product_name=None)])
    run_with(ws, extracted(item(), item(), item(product_name=None)))
    summary = scoring.score(ws).summary
    assert "| 모호한 짝 | 2 |" in summary
    assert "| 이름 없는 품목 정답·추출 | 1 · 1 |" in summary
    assert "| 품목 recall | 2/3 (66.7%) |" in summary


def test_three_error_kinds_unflagged_and_both_null(ws: Workspace) -> None:
    truth = item(
        brand="농심", barcode="8801043000000", regular_price=None, condition_description=None
    )
    make_case(ws, "c1", [truth])
    got = item(brand="오뚜기", barcode=None, regular_price=2000, condition_description=None)
    run_with(ws, extracted({**got, "uncertain_fields": []}))
    stats = scoring.Stats()
    history = ledger.load_history(ws)
    [result] = history.results.values()
    scoring._score_case(load(ws, "c1"), result, [stats])  # pyright: ignore[reportPrivateUsage]
    f = stats.fields
    assert (f["brand"].wrong, f["brand"].wrong_unflagged) == (1, 1)
    assert f["barcode"].missed == 1 and f["regular_price"].fabricated == 1
    assert f["condition_description"].both_null == 1
    assert f["condition_description"].denominator == 0
    assert f["product_name"].correct == 1 and f["quantity_unit"].correct == 1
    assert stats.needs_fix == 1 and stats.matched == 1


def test_flagged_wrong_value_is_not_unflagged(ws: Workspace) -> None:
    make_case(ws, "c1", [item(brand="농심")])
    run_with(ws, extracted({**item(brand="오뚜기"), "uncertain_fields": ["brand"]}))
    summary = scoring.score(ws).summary
    assert "| brand | 상품 | 0/1 (0.0%) | 1(0) |" in summary


def test_zero_denominator_is_not_applicable(ws: Workspace) -> None:
    make_case(ws, "c1", [item()])
    run_with(ws, extracted(item()))
    summary = scoring.score(ws).summary
    assert "| buy_count | 조건 | 0/0 (해당 없음) |" in summary
    assert "| sale_price | 가격 | 1/1 (100.0%) |" in summary


def test_failures_count_in_recall(ws: Workspace) -> None:
    make_case(ws, "ok", [item()])
    make_case(ws, "bad", [item(), item(product_name="다른상품")])
    make_case(ws, "down", [item()])
    # 사례는 이름순(bad, down, ok)으로 보낸다
    run_with(ws, '{"document": {}}', MockFailure("timeout"), extracted(item()))
    summary = scoring.score(ws).summary
    assert "확정 실패 2/3 (66.7%): bad(invalid_structure) down(timeout)" in summary
    assert "| 품목 recall | 1/4 (25.0%) |" in summary
    assert "| 품목 precision | 1/1 (100.0%) |" in summary
    # 실패 사례의 문서 필드는 추출 null(놓침)
    assert "| store_name | 마트 | 1/3 (33.3%) | 0(0) | 2 | 0 | 0 |" in summary


def test_empty_items_is_a_no_items_failure(ws: Workspace) -> None:
    """서비스(계약 5.7.2)와 같이 items: []는 실패다. 문서만 맞아도 성공으로 세지 않는다."""
    make_case(ws, "c1", [item()])
    run_with(ws, extracted())
    summary = scoring.score(ws).summary
    assert "확정 실패 1/1 (100.0%): c1(no_items)" in summary
    assert "| store_name | 마트 | 0/1 (0.0%) | 0(0) | 1 |" in summary


def test_extra_items_need_fix_and_lower_precision(ws: Workspace) -> None:
    make_case(ws, "c1", [item()])
    run_with(ws, extracted(item(), item(product_name="엉뚱한것")))
    summary = scoring.score(ws).summary
    assert "| 품목 precision | 1/2 (50.0%) |" in summary
    assert "| 수정 필요 품목 | 1/2 (50.0%) |" in summary


def test_by_type_sections_and_not_run(ws: Workspace) -> None:
    make_case(ws, "r1", kind="RECEIPT")
    make_case(ws, "f1", kind="FLYER")
    runner.run(ws, MODEL, ["r1"], True, factory(MockExtractor([extracted(item())])))
    summary = scoring.score(ws).summary
    assert "미실행 사례 1: f1" in summary and "### RECEIPT" in summary
    assert "### FLYER" not in summary


def test_unknown_outcome_is_separate_from_failures(ws: Workspace) -> None:
    make_case(ws, "c1")
    make_case(ws, "c2")

    class FirstOkThenBoom:
        calls = 0

        def request(self, images: Any, model: str) -> Reply:
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("killed")
            return Reply(extracted(item()), Usage(10, 10))

    with pytest.raises(EvalError, match="결과 불명"):
        runner.run(ws, MODEL, [], True, lambda: FirstOkThenBoom())
    summary = scoring.score(ws).summary
    assert f"## {MODEL}" in summary  # 불명만 있어도 모델이 사라지지 않는다
    assert "결과 불명(보냈는지 모름) 1: c2" in summary and "확정 실패 0/1 (0.0%)" in summary
    assert f"장부 누적 사용(모든 모델) {scoring.usd(ledger.read_ledger(ws).spent_micro)}" in summary


def test_score_is_byte_identical_and_summary_has_no_raw(ws: Workspace) -> None:
    make_case(ws, "c1", [item(), item(product_name="둘째상품", sale_price=4321)])
    make_case(ws, "c2", status="draft")
    mock = MockExtractor([extracted(item(sale_price=1), item(product_name="둘째상품"))])
    runner.run(ws, MODEL, ["c1"], True, factory(mock))
    first = scoring.score_and_write(ws)
    summary_bytes = (ws.root / "scores" / "summary.md").read_bytes()
    details_bytes = (ws.root / "scores" / "details.json").read_bytes()
    second = scoring.score_and_write(ws)
    assert (ws.root / "scores" / "summary.md").read_bytes() == summary_bytes
    assert (ws.root / "scores" / "details.json").read_bytes() == details_bytes
    assert first == second
    for secret in (SECRET_NAME, SECRET_STORE, str(SECRET_PRICE), "둘째상품", "4321"):
        assert secret not in first.summary
    assert SECRET_NAME in details_bytes.decode()  # 원문은 상세에만
    assert "제외(정답 미완성·검사 실패) 1: c2" in first.summary


def test_truth_changed_after_run_and_between_models(ws: Workspace) -> None:
    make_case(ws, "c1")
    run_with(ws, extracted(item()))
    truth = json.loads((ws.case_dir("c1") / "truth.json").read_text(encoding="utf-8"))
    truth["items"][0]["sale_price"] = 1
    (ws.case_dir("c1") / "truth.json").write_bytes(dump_json(truth))
    summary = scoring.score(ws).summary
    assert "정답이 실행 뒤 바뀐 사례 1: c1" in summary
    assert "| sale_price | 가격 | 0/1 (0.0%) |" in summary  # 새 정답으로 다시 채점
    run_with(ws, extracted(item()), model=OTHER)  # 다른 모델은 고친 정답으로 실행
    assert "모델마다 실행 때 정답 버전이 달랐던 사례 1: c1" in scoring.score(ws).summary


def test_cli_score_prints_summary_without_raw(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1")
    run_with(ws, extracted(item()))
    assert evaluate_extraction.main(["--dir", str(ws.root), "score"]) == 0
    out = capsys.readouterr().out
    assert "# 추출 평가 요약" in out and SECRET_NAME not in out and SECRET_STORE not in out


# ═════════════════════════════ 병합 전 마무리 ═════════════════════════════


def test_cli_ledger_write_failure_has_no_path_or_raw(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """장부 쓰기 오류는 원문·경로 없는 안내로 끝난다(추적 정보 없이 종료 코드 1)."""
    make_case(ws, "c1")
    monkeypatch.setattr(workspace_module, "_write", failing_on(b'"type": "reserve"'))
    monkeypatch.setattr(evaluate_extraction, "_real_allowed", lambda args: None)  # pyright: ignore[reportUnknownLambdaType,reportUnknownArgumentType] — --dir 허용(시험용)
    mock = MockExtractor([])
    monkeypatch.setattr(evaluate_extraction, "_extractor", factory(mock))
    code = evaluate_extraction.main(["--dir", str(ws.root), "run", "--model", MODEL, "--real"])
    err = capsys.readouterr().err
    assert code == 1 and "보내지 않았다" in err and mock.calls == []
    assert "ledger.jsonl" not in err and "Traceback" not in err and "write returned" not in err


def test_unknown_file_names_are_not_echoed(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    """리뷰 재현: runs 아래 한글 파일명이 오류 문장에 그대로 나오지 않는다."""
    make_case(ws, "c1")
    run_with(ws, extracted(item()))
    stray = ws.run_path(MODEL, "c1").with_name(f"{SECRET_NAME}.json")
    stray.write_text("{}", encoding="utf-8")
    assert evaluate_extraction.main(["--dir", str(ws.root), "score"]) == 1
    captured = capsys.readouterr()
    assert SECRET_NAME not in captured.out + captured.err
    assert f"{MODEL}/<알 수 없는 이름>" in captured.err


@pytest.mark.skipif(os.name != "posix", reason="심볼릭 링크")
def test_unknown_link_and_git_names_are_not_echoed(
    ws: Workspace, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1")
    os.symlink(tmp_path, ws.case_dir("c1") / SECRET_NAME)
    assert evaluate_extraction.main(["--dir", str(ws.root), "check"]) == 1
    captured = capsys.readouterr()
    assert SECRET_NAME not in captured.out + captured.err
    assert "cases/c1/<알 수 없는 이름>" in captured.err
    (ws.case_dir("c1") / SECRET_NAME).unlink()
    (ws.root / SECRET_STORE / ".git").mkdir(parents=True)
    assert evaluate_extraction.main(["--dir", str(ws.root), "check"]) == 1
    captured = capsys.readouterr()
    assert SECRET_STORE not in captured.out + captured.err
    assert "<알 수 없는 이름>/.git" in captured.err


def test_known_names_are_still_shown() -> None:
    assert workspace_module.safe_path(Path("runs/gpt-6.1-terra/r01.json")) == (
        "runs/gpt-6.1-terra/r01.json"
    )
    assert workspace_module.safe_name("비밀.json") == "<알 수 없는 이름>"
