"""추출 평가 도구(T20): 평가 폴더·정답 검사·실행(가짜 전송)·비용 장부·채점.

실제 OpenAI·실제 사진·정답을 쓰지 않는다. 이미지는 합성 바이트, 전송은 `MockExtractor`·대역이다.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from app.cli import evaluate_extraction
from app.evaluation import cases, runner, scoring
from app.evaluation.workspace import EvalError, Workspace, dump_json
from app.modules.extraction.budget import PRICES, max_cost, usage_cost
from app.modules.extraction.provider import (
    DocumentExtractor,
    MockExtractor,
    MockFailure,
    Reply,
    Usage,
)

MODEL = "gpt-6-luna"
PRICE = PRICES[MODEL]
SECRET_NAME = "비밀상품명"
SECRET_STORE = "비밀마트"
SECRET_PRICE = 987654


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
    kind: str = "FLYER",
    rights: str = "own_receipt",
    images: int = 1,
    store: str | None = SECRET_STORE,
) -> Path:
    folder = ws.case_dir(case_id)
    folder.mkdir(parents=True)
    metas: list[dict[str, object]] = []
    for n in range(1, images + 1):
        data = f"synthetic-jpeg-{case_id}-{n}".encode()
        (folder / f"image-{n}.jpg").write_bytes(data)
        metas.append({"position": n, "file": f"image-{n}.jpg", "sha256": cases.sha256(data)})
    info = {
        "case_id": case_id,
        "collection_type": kind,
        "rights": rights,
        "exported_at": "2026-12-22T00:00:00+00:00",
        "images": metas,
    }
    (folder / "case.json").write_bytes(dump_json(info))
    truth = {
        "status": status,
        "document": {**cases.EMPTY_DOCUMENT, "store_name": store},
        "items": items if items is not None else [item()],
    }
    (folder / "truth.json").write_bytes(dump_json(truth))
    return folder


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace.open(tmp_path / "eval")


def never() -> DocumentExtractor:
    raise AssertionError("--real 없이 전송기를 만들었다")


def factory(mock: DocumentExtractor):
    return lambda: mock


def ledger_lines(ws: Workspace) -> list[dict[str, Any]]:
    if not ws.ledger_path.exists():
        return []
    return [json.loads(line) for line in ws.ledger_path.read_text().splitlines()]


def write_ledger(ws: Workspace, *entries: dict[str, Any]) -> None:
    ws.ledger_path.write_text("".join(json.dumps(e) + "\n" for e in entries))


def spent(ws: Workspace, cost: int, model: str = MODEL) -> None:
    """이전 실행에서 `cost`를 쓴 장부."""
    write_ledger(
        ws,
        {
            "type": "reserve",
            "call_id": "old",
            "case_id": "old",
            "model": model,
            "max_micro": cost,
            "at": "x",
        },
        {"type": "settle", "call_id": "old", "cost_micro": cost, "basis": "usage"},
    )


# ═════════════════════════════ 평가 폴더 ═════════════════════════════


@pytest.mark.parametrize("marker", ["dir", "file"])  # 일반 저장소·worktree(.git 파일)
def test_git_folder_is_refused(tmp_path: Path, marker: str) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    if marker == "dir":
        (repo / ".git").mkdir()
    else:
        (repo / ".git").write_text("gitdir: elsewhere\n")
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


def test_check_rejects_tampered_image_and_rights(ws: Workspace) -> None:
    folder = make_case(ws, "img")
    (folder / "image-1.jpg").write_bytes(b"changed")
    make_case(ws, "rights", rights="unknown")
    _, errors = cases.check(ws, ["img", "rights"])
    assert "sha256 불일치" in errors[0] and "case.json 오류" in errors[1]


def test_cli_check_output_has_no_raw_values(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1", [item(sale_price="987654")])
    assert evaluate_extraction.main(["--dir", str(ws.root), "check"]) == 1
    out = capsys.readouterr().out
    assert "통과 0/1" in out and SECRET_NAME not in out and "987654" not in out


# ═════════════════════════════ 실행 ═════════════════════════════


def test_without_real_nothing_is_sent(ws: Workspace) -> None:
    make_case(ws, "c1", images=2)
    report = runner.run(ws, MODEL, [], False, never)
    assert report.pending == ["c1"] and report.planned_max_micro == max_cost(PRICE, 2)
    assert not ws.ledger_path.exists() and ws.run_models() == []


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
    assert mock.calls == [] and not ws.ledger_path.exists()


def test_unknown_model_price_is_refused(ws: Workspace) -> None:
    make_case(ws, "c1")
    with pytest.raises(EvalError, match="단가"):
        runner.run(ws, "unknown-model", [], False, never)


def test_reply_is_reserved_then_settled_with_usage(ws: Workspace) -> None:
    make_case(ws, "c1")
    usage = Usage(3000, 700)
    mock = MockExtractor([Reply(extracted(item()), usage)])
    report = runner.run(ws, MODEL, [], True, factory(mock))
    assert report.sent == ["c1"] and len(mock.calls) == 1
    model, images = mock.calls[0]
    assert model == MODEL and images[0].jpeg_bytes == b"synthetic-jpeg-c1-1"
    reserve, settle = ledger_lines(ws)
    assert reserve["type"] == "reserve" and reserve["max_micro"] == max_cost(PRICE, 1)
    assert settle == {
        "type": "settle",
        "call_id": reserve["call_id"],
        "cost_micro": usage_cost(PRICE, usage),
        "basis": "usage",
    }
    result = json.loads(ws.run_path(MODEL, "c1").read_text())
    assert result["response_text"] == extracted(item())
    assert result["truth_sha256"] == cases.sha256((ws.case_dir("c1") / "truth.json").read_bytes())
    assert (result["input_tokens"], result["output_tokens"]) == (3000, 700)
    assert isinstance(result["latency_ms"], int) and result["outcome"] == "reply"
    assert report.spent_after_micro == usage_cost(PRICE, usage)


def test_same_case_and_model_is_sent_once(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([extracted(item())])
    runner.run(ws, MODEL, [], True, factory(mock))
    again = runner.run(ws, MODEL, [], True, factory(mock))  # 스크립트보다 많이 부르면 실패
    assert again.skipped == ["c1"] and again.pending == [] and len(mock.calls) == 1


def test_open_reservation_without_result_blocks_resend(ws: Workspace) -> None:
    """보냈는지 모르는 기록(정산·결과 없음)만 있어도 다시 보내지 않는다."""
    make_case(ws, "c1")
    write_ledger(
        ws,
        {
            "type": "reserve",
            "call_id": "x",
            "case_id": "c1",
            "model": MODEL,
            "max_micro": 5,
            "at": "x",
        },
    )
    report = runner.run(ws, MODEL, [], True, never)
    assert report.skipped == ["c1"] and report.spent_before_micro == 5


def test_unknown_result_keeps_maximum_and_blocks_resend(ws: Workspace) -> None:
    make_case(ws, "c1")

    class Boom:
        def request(self, images: Any, model: str) -> Reply:
            raise RuntimeError("lost")

    with pytest.raises(EvalError, match="결과 불명"):
        runner.run(ws, MODEL, [], True, lambda: Boom())
    assert [e["type"] for e in ledger_lines(ws)] == ["reserve"]
    assert runner.read_ledger(ws).spent_micro == max_cost(PRICE, 1)
    assert not ws.run_path(MODEL, "c1").exists()
    assert runner.run(ws, MODEL, [], True, never).skipped == ["c1"]


def test_sent_failure_without_usage_costs_maximum(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([MockFailure("upstream_error")])
    report = runner.run(ws, MODEL, [], True, factory(mock))
    assert report.failed == ["c1"]
    assert ledger_lines(ws)[-1]["basis"] == "max"
    assert ledger_lines(ws)[-1]["cost_micro"] == max_cost(PRICE, 1)
    result = json.loads(ws.run_path(MODEL, "c1").read_text())
    assert result["outcome"] == "failure" and result["failure_reason"] == "upstream_error"


def test_failure_with_usage_is_settled_by_usage(ws: Workspace) -> None:
    make_case(ws, "c1")
    mock = MockExtractor([MockFailure("refusal", Usage(10, 20))])
    runner.run(ws, MODEL, [], True, factory(mock))
    assert ledger_lines(ws)[-1]["cost_micro"] == usage_cost(PRICE, Usage(10, 20))


def test_surely_unsent_failure_is_released_and_retryable(ws: Workspace) -> None:
    make_case(ws, "c1")
    first = runner.run(
        ws, MODEL, [], True, factory(MockExtractor([MockFailure("network_error", sent=False)]))
    )
    assert first.released == ["c1"] and not ws.run_path(MODEL, "c1").exists()
    assert [e["type"] for e in ledger_lines(ws)] == ["reserve", "release"]
    assert runner.read_ledger(ws).spent_micro == 0
    second = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    assert second.sent == ["c1"]


def test_cumulative_cap_allows_exactly_the_cap(ws: Workspace) -> None:
    make_case(ws, "c1")
    spent(ws, runner.CAP_MICRO - max_cost(PRICE, 1))
    report = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    assert report.sent == ["c1"] and report.blocked == []


def test_cumulative_cap_blocks_one_micro_over(ws: Workspace) -> None:
    make_case(ws, "c1")
    make_case(ws, "c2")
    spent(ws, runner.CAP_MICRO - max_cost(PRICE, 1) + 1)
    mock = MockExtractor([])
    report = runner.run(ws, MODEL, [], True, factory(mock))
    assert report.blocked == ["c1", "c2"] and mock.calls == []
    assert [e["call_id"] for e in ledger_lines(ws)] == ["old", "old"]  # 예약도 하지 않았다


def test_cap_is_shared_by_all_models_and_stops_midway(ws: Workspace) -> None:
    """상한은 모델과 실행을 합친 누적이다. 남은 돈이 최대액 한 건뿐이면 한 건만 보낸다."""
    make_case(ws, "c1")
    make_case(ws, "c2")
    maximum = max_cost(PRICE, 1)
    spent(ws, runner.CAP_MICRO - 2 * maximum + 1, model="gpt-6.1-terra")  # 다른 모델이 쓴 돈
    mock = MockExtractor([Reply(extracted(item()), None)])  # 사용량 없음 → 최대액으로 정산
    report = runner.run(ws, MODEL, [], True, factory(mock))
    assert report.sent == ["c1"] and report.blocked == ["c2"] and len(mock.calls) == 1
    assert report.spent_after_micro == runner.CAP_MICRO - maximum + 1


RESERVE = (
    '{"type": "reserve", "call_id": "a", "case_id": "c", "model": "m", "max_micro": MAX, "at": "x"}'
)


@pytest.mark.parametrize(
    "content",
    [
        "not json\n",
        '{"type": "reserve", "call_id": "a"}\n',  # 키 부족
        '{"type": "settle", "call_id": "nope", "cost_micro": 1, "basis": "usage"}\n',  # 예약 없음
        RESERVE.replace("MAX", "1"),  # 끊긴 줄(줄바꿈 없음)
        RESERVE.replace("MAX", "-1") + "\n",  # 음수
    ],
)
def test_corrupt_ledger_sends_nothing(ws: Workspace, content: str) -> None:
    make_case(ws, "c1")
    ws.ledger_path.write_text(content)
    mock = MockExtractor([])
    with pytest.raises(EvalError, match="손상"):
        runner.run(ws, MODEL, [], True, factory(mock))
    assert mock.calls == []


def test_double_settlement_is_corruption(ws: Workspace) -> None:
    spent(ws, 1)
    with ws.ledger_path.open("a") as f:
        f.write(json.dumps({"type": "release", "call_id": "old"}) + "\n")
    with pytest.raises(EvalError, match="손상"):
        runner.read_ledger(ws)


def test_report_has_no_raw_values(ws: Workspace) -> None:
    make_case(ws, "c1")
    report = runner.run(ws, MODEL, [], True, factory(MockExtractor([extracted(item())])))
    text = "\n".join(report.lines())
    assert SECRET_NAME not in text and str(SECRET_PRICE) not in text and SECRET_STORE not in text


# ═════════════════════════════ 채점 ═════════════════════════════


def run_with(ws: Workspace, *steps: Any) -> None:
    runner.run(ws, MODEL, [], True, factory(MockExtractor(list(steps))))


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
    assert scoring.match(truth, got) == [(1, 0)]  # 이름 동점 → 판매가가 같은 쪽
    assert scoring.match([item(product_name="두부")], [item(product_name="콜라")]) == []
    assert scoring.match([item(product_name=None)], [item(product_name=None)]) == []


def test_greedy_matching_is_one_to_one() -> None:
    truth = [item(product_name="서울우유 1L"), item(product_name="서울우유 200mL")]
    got = [item(product_name="서울우유 1L"), item(product_name="서울우유 1L")]
    pairs = scoring.match(truth, got)
    assert pairs[0] == (0, 0) and len({e for _, e in pairs}) == len(pairs)


def test_three_error_kinds_unflagged_and_both_null(ws: Workspace) -> None:
    truth = item(
        brand="농심", barcode="8801043000000", regular_price=None, condition_description=None
    )
    make_case(ws, "c1", [truth])
    got = item(brand="오뚜기", barcode=None, regular_price=2000, condition_description=None)
    run_with(ws, extracted({**got, "uncertain_fields": []}))
    stats = scoring.Stats()
    case = cases.load_case(ws, "c1")
    result = json.loads(ws.run_path(MODEL, "c1").read_text())
    scoring._score_case(case, result, [stats])  # pyright: ignore[reportPrivateUsage]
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
    assert "실패 사례 2/3 (66.7%): bad(invalid_structure) down(timeout)" in summary
    assert "| 품목 recall | 1/4 (25.0%) |" in summary
    assert "| 품목 precision | 1/1 (100.0%) |" in summary
    # 실패 사례의 문서 필드는 추출 null(놓침)
    assert "| store_name | 마트 | 1/3 (33.3%) | 0(0) | 2 | 0 | 0 |" in summary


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


def test_truth_changed_after_run_is_reported(ws: Workspace) -> None:
    make_case(ws, "c1")
    run_with(ws, extracted(item()))
    truth = json.loads((ws.case_dir("c1") / "truth.json").read_text())
    truth["items"][0]["brand"] = "고친값"
    (ws.case_dir("c1") / "truth.json").write_bytes(dump_json(truth))
    assert "정답이 실행 뒤 바뀐 사례 1: c1" in scoring.score(ws).summary


def test_cli_score_prints_summary_without_raw(
    ws: Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    make_case(ws, "c1")
    run_with(ws, extracted(item()))
    assert evaluate_extraction.main(["--dir", str(ws.root), "score"]) == 0
    out = capsys.readouterr().out
    assert "# 추출 평가 요약" in out and SECRET_NAME not in out and SECRET_STORE not in out
