# ruff: noqa: F811 — pytest 픽스처(env·catalog)를 가져와 같은 이름 인자로 받는다
"""T19 운영 조회: 월 AI 비용·추출 시도 기록·검수 이력 (docs/api/contract.md 5.15절).

외부 AI는 부르지 않는다(Mock provider). 원장은 다른 테스트와 섞이지 않게 아무도 쓰지 않는 과거 달을
고르고 `service.clock`으로 그 달에 시도를 만든다(시계가 실제 시작 시각보다 앞이라 만료되지 않는다).
공공 수집 상태는 tests/db/test_reference_api.py, 네 경로의 401·403은 tests/test_admin_me.py에 있다.
"""

import random
import typing
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.modules.collection.ai_input import AiImage
from app.modules.extraction import repository as extraction_repository
from app.modules.extraction import service
from app.modules.extraction.provider import MockFailure, Reply, Usage
from app.modules.extraction.service import Models, Setup
from app.modules.review import service as review_service
from tests.db.conftest import Connect
from tests.db.test_collection_api import (  # noqa: F401 — 픽스처(collector·env)를 쓴다
    C,
    Env,
    collector,  # pyright: ignore[reportUnusedImport]
    env,  # pyright: ignore[reportUnusedImport]
    err,
)
from tests.db.test_collection_api import pytestmark as collection_pytestmark
from tests.db.test_extraction_api import extractor, item, ready_flyer, response, start
from tests.db.test_extraction_recovery_api import BROKEN, ONE_CALL, budget, retry
from tests.db.test_matching_api import (  # noqa: F401 — 픽스처를 쓴다
    Catalog,
    catalog,  # pyright: ignore[reportUnusedImport]
    reviewed,
)
from tests.db.test_redaction_api import api_conn
from tests.db.test_review_api import act, actor, items, ok, patch

pytestmark = collection_pytestmark

ADMIN = "/api/v1/admin"
USAGE = f"{ADMIN}/ai-usage"
ATTEMPTS = f"{ADMIN}/extraction-attempts"
FINGERPRINT = "f1e2d3c4b5a6"


# ═════════════════════════════ 비어 있는 과거 달 ═════════════════════════════


@pytest.fixture
def months(migration_connect: Connect) -> Iterator[Callable[[], date]]:
    """아무도 쓰지 않은 과거 달(1월은 고르지 않는다 — 앞 달을 KST 경계 테스트에 쓴다).

    `env`보다 먼저 받아야 한다: 정리가 env(사용 기록 삭제) 뒤에 돌아 그 달 원장 행을 지운다."""
    taken: list[date] = []

    def fresh() -> date:
        while True:
            # 1962~1986: 서울 시각이 UTC+9로 고정된 기간(1954~1961은 +8:30, 1987·1988은 일광 절약)
            month = date(random.randint(1962, 1986), random.randint(2, 12), 1)
            with migration_connect() as conn:
                used = conn.execute(
                    "select 1 from app.ai_budget_months where month in (%s, %s)"
                    " union all select 1 from app.extraction_attempts"
                    " where budget_month in (%s, %s)",
                    (month, _prev(month), month, _prev(month)),
                ).fetchone()
            if used is None and month not in taken:
                taken.extend([month, _prev(month)])
                return month

    yield fresh
    with migration_connect() as conn:
        conn.execute(
            "delete from app.ai_budget_months m where m.month = any(%s) and not exists"
            " (select 1 from app.ai_usage_logs u where u.budget_month = m.month)",
            (taken,),
        )


def _prev(month: date) -> date:
    return (month - timedelta(days=1)).replace(day=1)


def mid(month: date) -> datetime:
    """그 달 15일 정오(KST 21시) — 달 경계에서 멀다."""
    return datetime(month.year, month.month, 15, 3, 0, tzinfo=UTC)


def at(monkeypatch: pytest.MonkeyPatch, moment: datetime | None) -> None:
    monkeypatch.setattr(service, "clock", lambda: moment)


def ym(month: date) -> str:
    return month.strftime("%Y-%m")


def usage(env: Env, month: date | str | None = None) -> dict[str, Any]:
    params = {} if month is None else {"month": month if isinstance(month, str) else ym(month)}
    r = env.client.get(USAGE, params=params)
    assert r.status_code == 200, r.text
    return cast(dict[str, Any], r.json())


def month_ledger(env: Env, month: date) -> tuple[int, int]:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select reserved_micro, used_micro from app.ai_budget_months where month = %s",
            (month,),
        ).fetchone()
    assert row is not None
    return int(cast(int, row[0])), int(cast(int, row[1]))


def run_with(env: Env, *script: Any) -> tuple[str, int]:
    cid, _ = ready_flyer(env)
    with extractor(env, *script, budget=budget(10**12), fingerprint=FINGERPRINT):
        r = start(env, cid)
    return cid, r.status_code


@dataclass
class ApprovedThenExpired:
    """구조 오류 → 대체 호출 승인 → (호출 중) 만료. 대체 호출은 정산 전에 서버가 죽는다."""

    env: Env
    cid: str
    calls: list[str] = field(default_factory=list[str])

    def request(self, images: typing.Sequence[AiImage], model: str) -> Reply:
        self.calls.append(model)
        if len(self.calls) == 1:
            return Reply(BROKEN, Usage(5, 0))
        with api_conn(self.env) as conn, conn.transaction():
            later = datetime.now(UTC) + timedelta(hours=1)
            assert extraction_repository.expire(cast(Any, conn), uuid.UUID(self.cid), later) == 1
        return Reply(response(item()), Usage(7, 0))


def crash_settle_from(monkeypatch: pytest.MonkeyPatch, first_call: int) -> None:
    """call_no >= first_call 정산에서 예상 밖 예외(서버 장애) — 그 예약은 열린 채 남는다."""
    real = service._settle  # pyright: ignore[reportPrivateUsage]

    def settle(conn: Any, budget: Any, attempt: Any, call_no: int, *rest: Any) -> None:
        if call_no >= first_call:
            raise RuntimeError("settle crashed")
        real(conn, budget, attempt, call_no, *rest)

    monkeypatch.setattr(service, "_settle", settle)


def build_mixed_month(env: Env, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """정산·결과 불명·대체 승인 뒤 만료·해제·진행 중이 섞인 달(시계는 호출자가 고정)."""
    made: dict[str, str] = {}
    # 정산(실제 토큰): main SETTLED 10, fb RELEASED
    made["settled"], code = run_with(env, Reply(response(item()), Usage(10, 3)))
    assert code == 200
    # 결과 불명(보냈는데 사용량 없음): main SETTLED = 예약액, 토큰 null
    made["unknown"], code = run_with(env, MockFailure("upstream_error"))
    assert code == 200
    # 보내지 않음: 둘 다 RELEASED
    made["released"], code = run_with(env, MockFailure("network_error", None, sent=False))
    assert code == 200
    # 대체 호출 승인 뒤 만료: main SETTLED 5, fb APPROVED(열림 — 만료가 해제하지 않는다)
    cid, _ = ready_flyer(env)
    app = cast(Any, env.client.app)
    from app.modules.extraction.router import get_setup

    racing = ApprovedThenExpired(env, cid)
    app.dependency_overrides[get_setup] = lambda: Setup(
        racing, Models("main", "fb"), budget(10**12)
    )
    with monkeypatch.context() as m:
        crash_settle_from(m, 2)
        try:
            assert start(env, cid).status_code == 500
        finally:
            del app.dependency_overrides[get_setup]
    assert racing.calls == ["main", "fb"]
    made["approved"] = cid
    # 진행 중(정산 전 장애): main·fb RESERVED, 시도 outcome null
    with monkeypatch.context() as m:
        crash_settle_from(m, 1)
        made["running"], code = run_with(env, response(item()))
    assert code == 500
    return made


def usage_statuses(env: Env, cid: str) -> list[tuple[int, str]]:
    with env.migration_connect() as conn:
        rows = conn.execute(
            "select u.call_no, u.status from app.ai_usage_logs u"
            " join app.extraction_attempts a on a.id = u.attempt_id"
            " where a.collection_id = %s order by u.call_no",
            (cid,),
        ).fetchall()
    return [(int(cast(int, r[0])), cast(str, r[1])) for r in rows]


# ═════════════════════════════ 월 비용 ═════════════════════════════


def test_model_totals_equal_month_ledger_for_every_settlement_kind(
    months: Callable[[], date], env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    month = months()
    at(monkeypatch, mid(month))
    made = build_mixed_month(env, monkeypatch)
    assert usage_statuses(env, made["approved"]) == [(1, "SETTLED"), (2, "APPROVED")]
    assert usage_statuses(env, made["running"]) == [(1, "RESERVED"), (2, "RESERVED")]
    assert usage_statuses(env, made["released"]) == [(1, "RELEASED"), (2, "RELEASED")]

    body = usage(env)
    assert body["month"] == ym(month) and body["is_current"] is True
    assert body["budget_micro"] is None  # Mock 설정: OpenAI 한도 없음
    reserved, used = month_ledger(env, month)
    assert (body["reserved_micro"], body["used_micro"]) == (reserved, used)
    assert (reserved, used) == (3 * ONE_CALL, 10 + ONE_CALL + 5)
    assert body["unknown_micro"] == ONE_CALL
    assert body["models"] == [
        {
            "model": "fb",
            "settled_calls": 0,
            "pending_calls": 2,  # 승인한 대체 호출 + 진행 중
            "released_calls": 3,
            "input_tokens": 0,
            "output_tokens": 0,
            "used_micro": 0,
            "reserved_micro": 2 * ONE_CALL,
        },
        {
            "model": "main",
            "settled_calls": 3,  # 정산·결과 불명·만료 전 기본 호출
            "pending_calls": 1,
            "released_calls": 1,
            "input_tokens": 15,  # 결과 불명은 토큰을 모르므로 더하지 않는다
            "output_tokens": 3,
            "used_micro": 10 + ONE_CALL + 5,
            "reserved_micro": ONE_CALL,
        },
    ]
    assert sum(m["used_micro"] for m in body["models"]) == used
    assert sum(m["reserved_micro"] for m in body["models"]) == reserved
    with env.migration_connect() as conn:
        called = conn.execute(
            "select count(*) from app.extraction_attempts where budget_month = %s and called",
            (month,),
        ).fetchone()
    assert called is not None
    assert body["attempts"] == {
        "total": 5,
        "called": called[0],
        "succeeded": 1,
        "failed": 3,  # 결과 불명·해제·만료
        "running": 1,
    }


def test_attempt_sent_nothing_counts_but_costs_nothing(
    months: Callable[[], date], env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """외부 호출 전 장애(called = false): 시도·예약은 세지만 사용은 0, 시도 수 called도 0."""
    month = months()
    at(monkeypatch, mid(month))

    def crash(*_: Any, **__: Any) -> Any:
        raise RuntimeError("storage client crashed")

    with monkeypatch.context() as m:
        m.setattr(service, "load_ai_inputs", crash)
        _, code = run_with(env)
    assert code == 500
    body = usage(env)
    assert body["attempts"] == {"total": 1, "called": 0, "succeeded": 0, "failed": 0, "running": 1}
    assert (body["reserved_micro"], body["used_micro"], body["unknown_micro"]) == (
        2 * ONE_CALL,
        0,
        0,
    )


def test_month_with_no_records_is_zero(months: Callable[[], date], env: Env) -> None:
    month = months()
    body = usage(env, month)
    assert body == {
        "month": ym(month),
        "is_current": False,
        "budget_micro": None,
        "reserved_micro": 0,
        "used_micro": 0,
        "unknown_micro": 0,
        "models": [],
        "attempts": {"total": 0, "called": 0, "succeeded": 0, "failed": 0, "running": 0},
    }


def test_past_month_has_no_budget_but_current_month_does(
    months: Callable[[], date], env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    month = months()
    at(monkeypatch, mid(month))
    _, code = run_with(env, Reply(response(item()), Usage(4, 0)))
    assert code == 200
    limit = budget(123_456)
    with api_conn(env) as conn:
        now = service.usage(cast(Any, conn), limit)
        at(monkeypatch, mid(month) + timedelta(days=40))  # 다음 달
        past = service.usage(cast(Any, conn), limit, ym(month))
    assert (now["month"], now["is_current"], now["budget_micro"]) == (ym(month), True, 123_456)
    assert (past["month"], past["is_current"], past["budget_micro"]) == (ym(month), False, None)
    assert past["used_micro"] == now["used_micro"] == 4


@pytest.mark.parametrize("before_midnight", [True, False])
def test_kst_month_boundary(
    months: Callable[[], date],
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
    before_midnight: bool,
) -> None:
    """KST 1일 0시(UTC 전날 15시) 직전·직후 시도는 각자의 달에만 들어가고 조회 기본 달도 따른다."""
    month = months()
    first = datetime(month.year, month.month, 1, tzinfo=ZoneInfo("Asia/Seoul")).astimezone(UTC)
    moment = first - timedelta(seconds=1) if before_midnight else first
    mine, other = (_prev(month), month) if before_midnight else (month, _prev(month))
    at(monkeypatch, moment)
    _, code = run_with(env, Reply(response(item()), Usage(6, 0)))
    assert code == 200
    assert usage(env)["month"] == ym(mine)
    assert usage(env, mine)["used_micro"] == 6
    assert usage(env, mine)["attempts"]["total"] == 1
    if before_midnight:
        assert err(env.client.get(USAGE, params={"month": ym(month)}))[0] == 422  # 아직 미래
    else:
        assert usage(env, other)["attempts"]["total"] == 0


@pytest.mark.parametrize(
    "month",
    ["0000-01", "2026-13", "2026-00", "2026-1", "202601", "2026-01-01", "26-01", " 2026-01", "x"],
)
def test_malformed_month_is_422(env: Env, month: str) -> None:
    assert err(env.client.get(USAGE, params={"month": month}))[:2] == (422, "VALIDATION_ERROR")


def test_future_month_is_422(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    at(monkeypatch, datetime(2030, 6, 15, 3, tzinfo=UTC))
    assert usage(env, "2030-06")["is_current"] is True
    r = env.client.get(USAGE, params={"month": "2030-07"})
    assert err(r) == (422, "VALIDATION_ERROR", "future_month")
    at(monkeypatch, None)  # DB now() 기준
    assert err(env.client.get(USAGE, params={"month": "2999-01"}))[2] == "future_month"


def test_usage_reads_one_repeatable_read_snapshot(
    months: Callable[[], date], env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    month = months()
    statements = count_statements(monkeypatch)
    usage(env, month)
    monkeypatch.undo()
    texts = [s if isinstance(s, str) else repr(s) for s in statements]
    snapshot = texts.index("set transaction isolation level repeatable read, read only")
    reads = [i for i, t in enumerate(texts) if "app.ai_" in t or "app.extraction_attempts" in t]
    assert len(reads) >= 3 and min(reads) > snapshot


# ═════════════════════════════ 추출 시도 기록 ═════════════════════════════


def count_statements(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    statements: list[object] = []
    original: Callable[..., Any] = psycopg.Cursor.execute

    def counting(self: Any, query: Any, *args: Any, **kwargs: Any) -> Any:
        statements.append(query)
        return original(self, query, *args, **kwargs)

    monkeypatch.setattr(psycopg.Cursor, "execute", counting)
    return statements


def all_attempts(env: Env, wanted: set[str], **params: Any) -> list[dict[str, Any]]:
    """최신순 페이지를 따라가며 wanted 수집의 시도를 모은다(다른 테스트 행은 거른다)."""
    seen: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        query = {**params, **({"cursor": cursor} if cursor else {})}
        r = env.client.get(ATTEMPTS, params=query)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["items"]) <= params.get("limit", 20)
        seen += [a for a in body["items"] if a["collection_id"] in wanted]
        cursor = body["next_cursor"]
        if cursor is None:
            return seen


def store_name(env: Env) -> str:
    with env.migration_connect() as conn:
        row = conn.execute("select name from app.stores where id = %s", (env.store_id,)).fetchone()
    assert row is not None
    return cast(str, row[0])


def test_attempt_log_fields_cost_and_order(
    months: Callable[[], date], env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    retried, _ = ready_flyer(env)
    with extractor(env, MockFailure("timeout"), budget=budget(10**12), fingerprint=FINGERPRINT):
        assert start(env, retried).json()["failure_reason"] == "timeout"
    with extractor(env, response(item()), budget=budget(10**12), fingerprint="9a8b7c6d5e4f"):
        assert retry(env, retried).json()["status"] == "PENDING_REVIEW"
    twice, code = run_with(env, Reply(BROKEN, Usage(5, 0)), Reply(response(item()), Usage(7, 0)))
    assert code == 200
    released, code = run_with(env, MockFailure("network_error", None, sent=False))
    assert code == 200
    with monkeypatch.context() as m:
        crash_settle_from(m, 1)
        running, code = run_with(env, response(item()))
    assert code == 500

    wanted = {retried, twice, released, running}
    got = all_attempts(env, wanted, limit=2)  # 페이지 경계를 여러 번 넘는다
    assert [a["collection_id"] for a in got] == [running, released, twice, retried, retried]
    keys = [(a["started_at"], a["id"]) for a in got]
    assert keys == sorted(keys, reverse=True)
    by = {(a["collection_id"], a["is_current"]): a for a in got}
    first, second = by[(retried, False)], by[(retried, True)]
    assert (first["outcome"], first["failure_reason"], first["cost_micro"]) == (
        "FAILED",
        "timeout",
        ONE_CALL,  # 결과 불명: 예약액
    )
    assert (second["outcome"], second["failure_reason"]) == ("PENDING_REVIEW", None)
    assert second["collection_status"] == "PENDING_REVIEW" and second["called"] is True
    assert by[(twice, True)]["cost_micro"] == 5 + 7  # 기본 + 대체
    assert by[(twice, True)]["extraction_model"] == "fb"
    assert by[(released, True)]["cost_micro"] is None  # 정산 없음 ≠ 0원
    run = by[(running, True)]
    assert (run["outcome"], run["finished_at"], run["cost_micro"]) == (None, None, None)
    assert run["collection_status"] == "PROCESSING"
    name = store_name(env)
    for a in got:
        assert a["store_name"] == name and a["collection_type"] == "FLYER"
        assert set(a) == {
            "id",
            "collection_id",
            "collection_type",
            "store_name",
            "collection_status",
            "is_current",
            "started_at",
            "finished_at",
            "called",
            "outcome",
            "failure_reason",
            "extraction_model",
            "cost_micro",
        }

    # outcome 필터
    def only(outcome: str) -> list[str]:
        return [a["id"] for a in all_attempts(env, wanted, outcome=outcome, limit=100)]

    assert only("RUNNING") == [run["id"]]
    assert only("PENDING_REVIEW") == [by[(twice, True)]["id"], second["id"]]
    assert only("FAILED") == [by[(released, True)]["id"], first["id"]]
    # 키 지문·저장 경로는 싣지 않는다
    text = env.client.get(ATTEMPTS, params={"limit": 100}).text
    assert FINGERPRINT not in text and "9a8b7c6d5e4f" not in text
    assert "fingerprint" not in text and "originals/" not in text


@pytest.mark.parametrize("outcome", ["running", "PROCESSING", "", "COMPLETED"])
def test_unknown_outcome_filter_is_422(env: Env, outcome: str) -> None:
    assert err(env.client.get(ATTEMPTS, params={"outcome": outcome}))[:2] == (
        422,
        "VALIDATION_ERROR",
    )


def test_attempt_list_bad_cursor_is_400(env: Env) -> None:
    for cursor in ("x", review_cursor(1)):  # 다른 목록의 커서도 400
        assert err(env.client.get(ATTEMPTS, params={"cursor": cursor}))[:2] == (
            400,
            "BAD_REQUEST",
        )


def test_attempt_list_has_no_per_row_queries(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    for _ in range(4):
        _, code = run_with(env, Reply(BROKEN, Usage(5, 0)), Reply(response(item()), Usage(7, 0)))
        assert code == 200
    counts: list[int] = []
    for limit in (1, 4):
        with monkeypatch.context() as m:
            statements = count_statements(m)
            body = env.client.get(ATTEMPTS, params={"limit": limit}).json()
        assert len(body["items"]) == limit
        counts.append(len(statements))
    assert counts[0] == counts[1]


# ═════════════════════════════ 검수 이력 ═════════════════════════════


def review_cursor(seq: int) -> str:
    from app.core.cursor import encode_cursor

    return encode_cursor(review_service.LOG_CURSOR, [seq])


def review_logs(env: Env, cid: str, **params: Any) -> dict[str, Any]:
    r = env.client.get(f"{C}/{cid}/review-logs", params=params)
    assert r.status_code == 200, r.text
    return cast(dict[str, Any], r.json())


def all_review_logs(env: Env, cid: str, limit: int) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        body = review_logs(env, cid, limit=limit, **({"cursor": cursor} if cursor else {}))
        assert len(body["items"]) <= limit
        seen += body["items"]
        cursor = body["next_cursor"]
        if cursor is None:
            return seen


def admin_name(env: Env) -> str:
    with env.migration_connect() as conn:
        row = conn.execute(
            "select display_name from app.admin_users where user_id = %s", (env.user_id,)
        ).fetchone()
    assert row is not None
    return cast(str, row[0])


def test_review_logs_show_item_admin_and_product_names(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item(product_name="새우깡"), item(product_name="감자칩"))
    first, second = items(env, cid)
    alpha, beta = catalog.ids["알파"], catalog.ids[" Beta 라면"]
    first = ok(patch(env, cid, first, matched_product_id=str(alpha)))
    first = ok(patch(env, cid, first, matched_product_id=str(beta)))
    second = ok(patch(env, cid, second, product_name="감자칩 대용량"))
    ok(act(env, cid, second, "hold"))
    with env.migration_connect() as conn:
        conn.execute("update app.products set name = name || ' 개명' where id = %s", (alpha,))

    got = review_logs(env, cid)["items"]
    assert [g["action"] for g in got] == ["HOLD", "EDIT", "SELECT_PRODUCT", "SELECT_PRODUCT"]
    assert [g["seq"] for g in got] == sorted((g["seq"] for g in got), reverse=True)
    hold, edit, to_beta, to_alpha = got
    assert (edit["item_id"], edit["item_no"], edit["item_name"]) == (
        second["id"],
        second["item_no"],
        "감자칩 대용량",  # 품목의 현재 이름
    )
    assert edit["before_values"] == {"product_name": "감자칩"}
    assert edit["after_values"] == {"product_name": "감자칩 대용량"}
    assert edit["product_names"] == {} and hold["product_names"] == {}
    assert to_alpha["before_values"] == {"matched_product_id": None}
    assert to_alpha["product_names"] == {str(alpha): catalog.name("알파") + " 개명"}
    assert to_beta["product_names"] == {
        str(alpha): catalog.name("알파") + " 개명",  # 지금 이름
        str(beta): catalog.name(" Beta 라면"),
    }
    name = admin_name(env)
    assert all(g["admin_name"] == name for g in got)
    # 상품을 비우면 이전 값에만 id가 있다: 그 한 건만 담긴 페이지도 이름을 싣는다
    ok(patch(env, cid, first, matched_product_id=None))
    (cleared,) = review_logs(env, cid, limit=1)["items"]
    assert (cleared["before_values"], cleared["after_values"]) == (
        {"matched_product_id": str(beta)},
        {"matched_product_id": None},
    )
    assert cleared["product_names"] == {str(beta): catalog.name(" Beta 라면")}
    assert set(got[0]) == {
        "id",
        "seq",
        "item_id",
        "item_no",
        "item_name",
        "admin_name",
        "action",
        "before_values",
        "after_values",
        "product_names",
        "created_at",
    }


def test_collection_reject_and_complete_have_no_item(env: Env) -> None:
    rejected = reviewed(env, item())
    ok(env.client.post(f"{C}/{rejected}/reject"))
    (log,) = review_logs(env, rejected)["items"]
    assert log["action"] == "COLLECTION_REJECT"
    assert (log["item_id"], log["item_no"], log["item_name"]) == (None, None, None)
    assert (log["before_values"], log["after_values"]) == (
        {"status": "PENDING_REVIEW"},
        {"status": "REJECTED"},
    )

    completed = reviewed(env, item())
    (it,) = items(env, completed)
    refs = [{"item_id": it["id"], "version": it["version"]}]
    ok(env.client.post(f"{C}/{completed}/complete", json={"reject_items": refs}))
    got = review_logs(env, completed)["items"]
    assert [g["action"] for g in got] == ["COLLECTION_COMPLETE", "REJECT"]
    done, reject = got
    assert (done["item_id"], done["item_no"], done["item_name"]) == (None, None, None)
    assert done["after_values"] == {"status": "COMPLETED"}
    assert reject["item_id"] == it["id"]


def insert_same_instant_logs(env: Env, cid: str, item_id: str, products: list[str]) -> None:
    """같은 시각(한 문장)에 이력 여러 건. 순서는 seq만 가른다."""
    admin = actor(env)
    with env.migration_connect() as conn:
        conn.execute(
            "insert into app.review_logs (collection_id, item_id, admin_id, action,"
            " before_values, after_values, created_at)"
            " select %s, %s, %s, 'SELECT_PRODUCT', '{}'::jsonb, v, '2026-12-23 00:00:00+00'"
            " from unnest(%s::jsonb[]) with ordinality as t(v, n) order by n",
            (
                cid,
                item_id,
                admin,
                [Jsonb({"matched_product_id": p}) for p in products],
            ),
        )


def test_same_instant_logs_page_by_seq(env: Env, catalog: Catalog) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    names = ["알파", " Beta 라면", "델타", "라벨상품원본", "다른마트상품"]
    products = [str(catalog.ids[n]) for n in names]
    insert_same_instant_logs(env, cid, it["id"], products)
    for limit in (1, 2, 3, 5, 100):
        got = all_review_logs(env, cid, limit)
        assert len({g["created_at"] for g in got}) == 1
        assert [g["after_values"]["matched_product_id"] for g in got] == products[::-1]
        assert [g["seq"] for g in got] == sorted((g["seq"] for g in got), reverse=True)
        assert [g["product_names"] for g in got] == [
            {p: catalog.name(n)} for p, n in zip(products[::-1], names[::-1], strict=True)
        ]


def test_unknown_product_id_maps_to_null(env: Env) -> None:
    cid = reviewed(env, item())
    (it,) = items(env, cid)
    ghost = str(uuid.uuid4())
    insert_same_instant_logs(env, cid, it["id"], [ghost, "not-a-uuid"])
    got = review_logs(env, cid)["items"]
    assert [g["product_names"] for g in got] == [{}, {ghost: None}]


def test_review_logs_missing_collection_and_bad_cursor(env: Env) -> None:
    assert err(env.client.get(f"{C}/{uuid.uuid4()}/review-logs"))[:2] == (404, "NOT_FOUND")
    cid = reviewed(env, item())
    assert review_logs(env, cid) == {"items": [], "next_cursor": None}  # 이력 없음
    from app.core.cursor import encode_cursor

    for cursor in ("x", encode_cursor("admin-extraction-attempts", [1]), review_cursor(-1)):
        r = env.client.get(f"{C}/{cid}/review-logs", params={"cursor": cursor})
        assert err(r)[:2] == (400, "BAD_REQUEST"), cursor


def test_review_logs_have_no_per_row_queries(
    env: Env, catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = reviewed(env, item(), item(), item())
    products = [str(catalog.ids[n]) for n in ("알파", " Beta 라면", "델타")]
    for it, product in zip(items(env, cid), products, strict=True):
        insert_same_instant_logs(env, cid, it["id"], [product, products[0]])
    counts: list[int] = []
    for limit in (1, 6):
        with monkeypatch.context() as m:
            statements = count_statements(m)
            body = review_logs(env, cid, limit=limit)
        assert len(body["items"]) == limit
        counts.append(len(statements))
    assert counts[0] == counts[1]
