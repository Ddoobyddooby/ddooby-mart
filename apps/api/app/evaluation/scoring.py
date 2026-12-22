"""저장된 응답 채점(score) (T20). 외부 호출 없음. 같은 입력이면 출력이 바이트까지 같다.

규칙(docs/DEVELOPMENT.md "추출 평가"와 같다):

**품목 짝짓기(1:1)** — 정답 품목과 추출 품목의 모든 쌍의 상품명 유사도를 잰다. 상품명은 NFKC 정규화·
대소문자 무시 뒤 글자·숫자만 남겨 `difflib.SequenceMatcher` 비율로 비교한다(둘 중 하나라도 비면 0).
유사도 `MATCH_THRESHOLD`(0.6) 이상만 후보다. 후보를 (유사도 → 바코드 일치 → 규격(수량·단위·입수)
일치 수 → 판매가 일치 → 정답 순번 → 추출 순번)으로 정렬해 앞에서부터 둘 다 안 쓴 쌍을 짝짓는다(탐욕,
결정적). 식별 근거(바코드·규격)를 가격보다 먼저 보므로 가격이 틀린 짝도 가격 오류로 잡힌다. 순번
말고는 구분되지 않는 경쟁 후보가 있던 짝은 "모호한 짝"으로 따로 센다(그 짝의 필드 판정은 입력 순서에
따라 달라질 수 있다).

**필드 판정**(짝지은 품목과 문서) — 정답·추출 값을 비교한다. 글자는 NFKC·공백 정리·대소문자 무시,
숫자·유형은 그대로 같아야 한다.
- 맞음 / 틀린 값(둘 다 값, 다름) / 놓침(정답 값 → 추출 null) / 지어냄(정답 null → 추출 값)
- 틀린 값 중 그 필드를 모델이 `uncertain_fields`에 넣지 않은 것은 "불확실 미표시"로 따로 센다
  (문서 필드는 불확실 표시가 없어 틀린 값이 모두 미표시다)
- 정답·추출 모두 null은 "둘 다 null"로 따로 세고 정확도 분모에 넣지 않는다
- 정확도 = 맞음 / (맞음 + 틀린 값 + 놓침 + 지어냄). 분모가 0이면 "해당 없음"

**품목 지표** — precision = 짝 / 추출 품목, recall = 짝 / 정답 품목. 수정 필요 품목 = (필드 오류가
하나라도 있는 짝 + 짝 없는 추출 품목) / 추출 품목. 상품명이 없는(null) 품목은 짝을 지을 수 없어
정답·추출별로 따로 센다.

**호출 결과 구분**(장부 기준) — 성공 / 확정 실패 / 결과 불명 / 정산 후 결과 유실 / 미실행.
- 확정 실패: 장애(보냈지만 실패)·구조 오류(`parse_output` 실패)·품목 없음
  (`no_items`, 서비스와 같다). 빼지 않는다: 그 사례의 정답 품목은 모두 놓친 것
  (recall 분모에 포함), 문서 필드는 추출 null로 판정
- 결과 불명(보냈는지 모름)·정산 후 결과 유실: 점수에 넣지 않고 건수와 장부 비용을 따로 보인다
- 비용은 장부가 기준이다. 모델별 장부 합계 = 채점한 호출 + 불명·유실 + 채점 제외 사례의 호출

장부와 결과 파일이 어긋나면(유실·복사·변조) 점수를 내지 않는다. 터미널·`summary.md`에는 숫자와 사례
ID만 쓴다. 상품명·마트명·가격 원문은 `details.json`에만.
"""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Literal

from app.evaluation import ledger as ledger_module
from app.evaluation.cases import Case, load_case, sha256
from app.evaluation.ledger import Call, RunResult
from app.evaluation.workspace import EvalError, Workspace, dump_json, write_replace
from app.modules.extraction.output import (
    ITEM_FIELDS,
    ExtractionOutput,
    StructureError,
    parse_output,
)

MATCH_THRESHOLD = 0.6
DOCUMENT_FIELDS = ("store_name", "observed_at", "promotion_start", "promotion_end")
SPEC_FIELDS = ("quantity", "quantity_unit", "pack_count")
GROUPS = {
    "product_name": "상품명",
    "brand": "상품",
    "quantity": "규격",
    "quantity_unit": "규격",
    "pack_count": "규격",
    "barcode": "바코드",
    "price_type": "가격",
    "sale_price": "가격",
    "regular_price": "가격",
    "buy_count": "조건",
    "free_count": "조건",
    "bundle_quantity": "조건",
    "condition_description": "조건",
    "store_name": "마트",
    "observed_at": "관측 일시",
    "promotion_start": "기간",
    "promotion_end": "기간",
}
TEXT_FIELDS = frozenset(
    {
        "product_name",
        "brand",
        "quantity_unit",
        "barcode",
        "condition_description",
        "store_name",
        "observed_at",
        "promotion_start",
        "promotion_end",
    }
)
Verdict = Literal["correct", "wrong", "missed", "fabricated", "both_null"]
COUNTED: tuple[Verdict, ...] = ("correct", "wrong", "missed", "fabricated")


def norm_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def name_key(value: str | None) -> str:
    if value is None:
        return ""
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def similarity(a: str | None, b: str | None) -> float:
    ka, kb = name_key(a), name_key(b)
    if not ka or not kb:
        return 0.0
    return SequenceMatcher(None, ka, kb, autojunk=False).ratio()


def same(name: str, truth: Any, extracted: Any) -> bool:
    if name in TEXT_FIELDS:
        return norm_text(truth) == norm_text(extracted)
    return bool(truth == extracted)


def _agree(name: str, truth: Any, extracted: Any) -> int:
    """둘 다 값이 있고 같으면 1(짝짓기 근거). null은 근거가 아니다."""
    return int(truth is not None and extracted is not None and same(name, truth, extracted))


def verdict(name: str, truth: Any, extracted: Any) -> Verdict:
    if truth is None:
        return "both_null" if extracted is None else "fabricated"
    if extracted is None:
        return "missed"
    return "correct" if same(name, truth, extracted) else "wrong"


@dataclass(frozen=True)
class Matching:
    pairs: list[tuple[int, int]]  # (정답 순번, 추출 순번), 정답 순번 순
    ambiguous: list[tuple[int, int]]  # 순번 말고는 구분되지 않는 경쟁 후보가 있던 짝


def match(truth: list[dict[str, Any]], extracted: list[dict[str, Any]]) -> Matching:
    """정답·추출 품목의 1:1 짝. 결정적 탐욕(정렬 기준은 모듈 설명)."""
    candidates: list[tuple[tuple[float, int, int, int], int, int]] = []
    for ti, t in enumerate(truth):
        for ei, e in enumerate(extracted):
            score = similarity(t["product_name"], e["product_name"])
            if score >= MATCH_THRESHOLD:
                key = (
                    -score,
                    -_agree("barcode", t["barcode"], e["barcode"]),
                    -sum(_agree(name, t[name], e[name]) for name in SPEC_FIELDS),
                    -_agree("sale_price", t["sale_price"], e["sale_price"]),
                )
                candidates.append((key, ti, ei))
    candidates.sort()
    used_t: set[int] = set()
    used_e: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, ti, ei in candidates:
        if ti not in used_t and ei not in used_e:
            used_t.add(ti)
            used_e.add(ei)
            pairs.append((ti, ei))
    keys = {(ti, ei): key for key, ti, ei in candidates}
    by_t = dict(pairs)
    by_e = {ei: ti for ti, ei in pairs}

    def swappable(ti: int, ei: int) -> bool:
        """같은 순위로 바꿔 짝지을 수 있나(순번 말고는 구분 근거가 없나)."""
        key = keys[(ti, ei)]
        for (t2, e2), k2 in keys.items():
            if k2 != key or (t2, e2) == (ti, ei):
                continue
            if t2 == ti:  # 이 정답의 다른 추출 후보: 그 추출이 남았거나, 맞바꿔도 같은 순위
                other = by_e.get(e2)
                if other is None or keys.get((other, ei)) == key == keys[(other, e2)]:
                    return True
            if e2 == ei:  # 이 추출의 다른 정답 후보
                other = by_t.get(t2)
                if other is None or keys.get((ti, other)) == key == keys[(t2, other)]:
                    return True
        return False

    ambiguous = [pair for pair in pairs if swappable(*pair)]
    return Matching(sorted(pairs), sorted(ambiguous))


# ───────────────────────────── 집계 ─────────────────────────────


@dataclass
class FieldCount:
    correct: int = 0
    wrong: int = 0
    wrong_unflagged: int = 0
    missed: int = 0
    fabricated: int = 0
    both_null: int = 0

    def add(self, v: Verdict, flagged: bool) -> None:
        setattr(self, v, getattr(self, v) + 1)
        if v == "wrong" and not flagged:
            self.wrong_unflagged += 1

    @property
    def denominator(self) -> int:
        return self.correct + self.wrong + self.missed + self.fabricated


@dataclass
class Stats:
    cases: list[str] = field(default_factory=lambda: [])
    failures: list[str] = field(default_factory=lambda: [])  # "사례(사유)"
    truth_items: int = 0
    extracted_items: int = 0
    nameless_truth: int = 0
    nameless_extracted: int = 0
    matched: int = 0
    ambiguous: int = 0
    needs_fix: int = 0
    fields: dict[str, FieldCount] = field(
        default_factory=lambda: {name: FieldCount() for name in (*ITEM_FIELDS, *DOCUMENT_FIELDS)}
    )
    latencies: list[int] = field(default_factory=lambda: [])
    input_tokens: int = 0
    output_tokens: int = 0
    tokens_unknown: int = 0
    cost_micro: int = 0


def ratio(num: int, den: int) -> str:
    if den == 0:
        return f"{num}/{den} (해당 없음)"
    return f"{num}/{den} ({num * 100 / den:.1f}%)"


def usd(micro: int) -> str:
    return f"${micro / 1_000_000:.6f}"


@dataclass(frozen=True)
class Outcome:
    output: ExtractionOutput | None
    failure: str | None  # 장애 사유, invalid_structure, no_items


def _outcome(result: RunResult) -> Outcome:
    if result.outcome == "failure":
        return Outcome(None, result.failure_reason)
    try:
        output = parse_output(result.response_text or "", 1)
    except StructureError:
        return Outcome(None, "invalid_structure")
    if not output.items:
        return Outcome(None, "no_items")  # 서비스와 같이 실패로 센다(계약 5.7.2)
    return Outcome(output, None)


def _score_case(case: Case, result: RunResult, stats: Iterable[Stats]) -> dict[str, Any]:
    """한 사례·모델을 집계에 더하고 상세(원문 포함)를 돌려준다."""
    case_id = case.info.case_id
    outcome = _outcome(result)
    truth_items = [item.model_dump() for item in case.truth.items]
    truth_doc = case.truth.document.model_dump()
    extracted: list[dict[str, Any]] = []
    doc: dict[str, Any] = dict.fromkeys(DOCUMENT_FIELDS)
    if outcome.output is not None:
        extracted = [item.model_dump() for item in outcome.output.items]
        doc = outcome.output.document.model_dump()
    matching = match(truth_items, extracted)
    pairs = matching.pairs
    detail_pairs: list[dict[str, Any]] = []
    pair_verdicts: list[dict[str, Verdict]] = []
    for ti, ei in pairs:
        t, e = truth_items[ti], extracted[ei]
        verdicts: dict[str, Verdict] = {
            name: verdict(name, t[name], e[name]) for name in ITEM_FIELDS
        }
        pair_verdicts.append(verdicts)
        detail_pairs.append(
            {
                "truth_index": ti,
                "extracted_index": ei,
                "ambiguous": (ti, ei) in matching.ambiguous,
                "similarity": round(similarity(t["product_name"], e["product_name"]), 4),
                "fields": {
                    name: {"verdict": verdicts[name], "truth": t[name], "extracted": e[name]}
                    for name in ITEM_FIELDS
                },
                "uncertain_fields": e["uncertain_fields"],
            }
        )
    doc_verdicts: dict[str, Verdict] = {
        name: verdict(name, truth_doc[name], doc[name]) for name in DOCUMENT_FIELDS
    }
    flagged = [set(extracted[ei]["uncertain_fields"]) for _, ei in pairs]
    errors = sum(
        1 for v in pair_verdicts if any(x in ("wrong", "missed", "fabricated") for x in v.values())
    )
    matched_e = {ei for _, ei in pairs}
    for s in stats:
        s.cases.append(case_id)
        if outcome.failure:
            s.failures.append(f"{case_id}({outcome.failure})")
        s.truth_items += len(truth_items)
        s.extracted_items += len(extracted)
        s.nameless_truth += sum(1 for t in truth_items if not name_key(t["product_name"]))
        s.nameless_extracted += sum(1 for e in extracted if not name_key(e["product_name"]))
        s.matched += len(pairs)
        s.ambiguous += len(matching.ambiguous)
        s.needs_fix += errors + (len(extracted) - len(pairs))
        for verdicts, marks in zip(pair_verdicts, flagged, strict=True):
            for name, v in verdicts.items():
                s.fields[name].add(v, name in marks)
        for name, v in doc_verdicts.items():
            s.fields[name].add(v, False)
        if result.latency_ms is not None:
            s.latencies.append(result.latency_ms)
        if result.input_tokens is not None and result.output_tokens is not None:
            s.input_tokens += result.input_tokens
            s.output_tokens += result.output_tokens
        else:
            s.tokens_unknown += 1
        s.cost_micro += result.cost_micro or 0
    return {
        "case_id": case_id,
        "collection_type": case.info.collection_type,
        "failure": outcome.failure,
        "truth_changed_after_run": result.truth_sha256 != sha256(case.truth_bytes),
        "pairs": detail_pairs,
        "missed_truth": [
            {"truth_index": i, "product_name": t["product_name"], "sale_price": t["sale_price"]}
            for i, t in enumerate(truth_items)
            if i not in {ti for ti, _ in pairs}
        ],
        "extra_extracted": [
            {"extracted_index": i, "product_name": e["product_name"], "sale_price": e["sale_price"]}
            for i, e in enumerate(extracted)
            if i not in matched_e
        ],
        "document": {
            name: {"verdict": doc_verdicts[name], "truth": truth_doc[name], "extracted": doc[name]}
            for name in DOCUMENT_FIELDS
        },
    }


# ───────────────────────────── 출력 ─────────────────────────────


def _stats_lines(title: str, s: Stats) -> list[str]:
    lat = s.latencies
    latency = f"평균 {sum(lat) // len(lat)} · 최대 {max(lat)}" if lat else "없음"
    lines = [
        f"### {title}",
        "",
        f"채점한 사례 {len(s.cases)}: {' '.join(s.cases) or '-'}",
        f"확정 실패 {ratio(len(s.failures), len(s.cases))}: {' '.join(s.failures) or '-'}",
        "",
        "| 지표 | 값 |",
        "|---|---|",
        f"| 품목 precision | {ratio(s.matched, s.extracted_items)} |",
        f"| 품목 recall | {ratio(s.matched, s.truth_items)} |",
        f"| 수정 필요 품목 | {ratio(s.needs_fix, s.extracted_items)} |",
        f"| 모호한 짝 | {s.ambiguous} |",
        f"| 이름 없는 품목 정답·추출 | {s.nameless_truth} · {s.nameless_extracted} |",
        f"| 지연(ms) | {latency} |",
        f"| 토큰 입력·출력 | {s.input_tokens} · {s.output_tokens}"
        f" (사용량 없음 {s.tokens_unknown}) |",
        f"| 비용(채점한 호출) | {usd(s.cost_micro)} |",
        "",
        "| 필드 | 묶음 | 정확도 | 틀린 값(불확실 미표시) | 놓침 | 지어냄 | 둘 다 null |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, c in s.fields.items():
        lines.append(
            f"| {name} | {GROUPS[name]} | {ratio(c.correct, c.denominator)} "
            f"| {c.wrong}({c.wrong_unflagged}) | {c.missed} | {c.fabricated} | {c.both_null} |"
        )
    return [*lines, ""]


@dataclass(frozen=True)
class ScoreResult:
    summary: str
    details: dict[str, Any]


def score(workspace: Workspace) -> ScoreResult:
    """잠금 안에서 부른다. 장부·결과가 어긋나면 EvalError(점수를 내지 않는다)."""
    history = ledger_module.load_history(workspace)
    ledger = history.ledger
    cases: dict[str, Case] = {}
    excluded: list[str] = []
    for case_id in workspace.case_ids():
        try:
            cases[case_id] = load_case(workspace, ledger, case_id)
        except EvalError:
            excluded.append(case_id)
    calls: dict[tuple[str, str], Call] = {(c.model, c.case_id): c for c in ledger.active()}
    lines = [
        "# 추출 평가 요약",
        "",
        f"정답 완성 사례 {len(cases)}: {' '.join(cases) or '-'}",
        f"제외(정답 미완성·검사 실패) {len(excluded)}: {' '.join(excluded) or '-'}",
        f"짝짓기 상품명 유사도 기준 {MATCH_THRESHOLD}",
        f"장부 누적 사용(모든 모델) {usd(ledger.spent_micro)}",
        "",
    ]
    details: dict[str, Any] = {"threshold": MATCH_THRESHOLD, "excluded": excluded, "models": {}}
    truth_versions: dict[str, set[str]] = {}
    for model in sorted({c.model for c in ledger.active()}):
        overall = Stats()
        by_type: dict[str, Stats] = {}
        model_details: list[dict[str, Any]] = []
        not_run: list[str] = []
        unknown: list[str] = []
        lost: list[str] = []
        changed: list[str] = []
        unscored_micro = 0
        for case_id, case in cases.items():
            call = calls.get((model, case_id))
            if call is None:
                not_run.append(case_id)
                continue
            result = history.results[call.call_id]
            if result.outcome == "unknown":
                (unknown if call.state == "open" else lost).append(case_id)
                unscored_micro += call.counted_micro
                continue
            truth_versions.setdefault(case_id, set()).add(result.truth_sha256)
            kind = by_type.setdefault(case.info.collection_type, Stats())
            detail = _score_case(case, result, (overall, kind))
            if detail["truth_changed_after_run"]:
                changed.append(case_id)
            model_details.append(detail)
        model_calls = [c for c in ledger.active() if c.model == model]
        total = sum(c.counted_micro for c in model_calls)
        excluded_micro = sum(c.counted_micro for c in model_calls if c.case_id not in cases)
        lines += [
            f"## {model}",
            "",
            f"장부 비용 {usd(total)} = 채점 {usd(overall.cost_micro)}"
            f" + 불명·유실 {usd(unscored_micro)} + 제외 사례 {usd(excluded_micro)}",
            f"결과 불명(보냈는지 모름) {len(unknown)}: {' '.join(unknown) or '-'}",
            f"정산 후 결과 유실 {len(lost)}: {' '.join(lost) or '-'}",
            f"미실행 사례 {len(not_run)}: {' '.join(not_run) or '-'}",
            f"정답이 실행 뒤 바뀐 사례 {len(changed)}: {' '.join(changed) or '-'}",
            "",
        ]
        lines += _stats_lines("전체", overall)
        for kind_name in sorted(by_type):
            lines += _stats_lines(kind_name, by_type[kind_name])
        details["models"][model] = model_details
    differing = sorted(case_id for case_id, v in truth_versions.items() if len(v) > 1)
    lines += [
        f"모델마다 실행 때 정답 버전이 달랐던 사례 {len(differing)}: {' '.join(differing) or '-'}"
    ]
    return ScoreResult("\n".join(lines).rstrip() + "\n", details)


def score_and_write(workspace: Workspace) -> ScoreResult:
    with workspace.locked():
        result = score(workspace)
        write_replace(workspace.root / "scores" / "summary.md", result.summary.encode())
        write_replace(workspace.root / "scores" / "details.json", dump_json(result.details))
    return result
