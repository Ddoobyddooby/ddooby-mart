"""AI 추출 SQL (T13·T14a). 트랜잭션은 서비스가 연다(autocommit 연결)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from app.db.connection import Conn, Row
from app.modules.extraction.output import ExtractionOutput

EXTRACTION_SELECT = (
    "select c.id as collection_id, c.status, c.failure_reason, c.extraction_model,"
    " c.processing_started_at, c.processed_at, c.extracted_store_name, c.extracted_observed_at,"
    " c.extracted_promotion_start, c.extracted_promotion_end,"
    " c.current_attempt_id,"
    " (select count(*) from app.extraction_attempts a where a.collection_id = c.id and a.called)"
    " as attempts_used from app.collections c"
)
ATTEMPT_SELECT = (
    "select id, started_at, finished_at, called, outcome, failure_reason, extraction_model"
    " from app.extraction_attempts"
)
# 처리 중 시간 한도(10분 **초과**면 만료). 비교는 DB 시각(now)으로 — 테스트만 시각을 넘긴다
EXPIRE_AFTER = "interval '10 minutes'"
# 귀속 월: 앱 시각(None이면 DB now())의 KST 달력 월 1일. timestamptz → KST 변환이라
# 세션 시간대와 무관하다
KST_MONTH = (
    "date_trunc('month', coalesce(%(now)s::timestamptz, now()) at time zone 'Asia/Seoul')::date"
)
# 금액은 numeric으로 읽는다(API Won은 Decimal을 받는다)
ITEM_SELECT = (
    "select i.id, i.item_no, i.status, i.version, i.product_name, i.brand, i.quantity,"
    " i.quantity_unit, i.pack_count, i.barcode, i.price_type, i.sale_price::numeric as sale_price,"
    " i.regular_price::numeric as regular_price, i.buy_count, i.free_count, i.bundle_quantity,"
    " i.condition_description, i.evidence_images, i.uncertain_fields, i.matched_product_id,"
    " p.name as matched_name, p.brand as matched_brand, p.quantity as matched_quantity,"
    " p.quantity_unit as matched_quantity_unit, p.pack_count as matched_pack_count,"
    " (p.active and g.active and c.active) as matched_active, pr.id as price_id"
    " from app.collection_items i"
    " left join app.price_records pr on pr.collection_item_id = i.id"
    " left join app.products p on p.id = i.matched_product_id"
    " left join app.product_groups g on g.id = p.group_id"
    " left join app.categories c on c.id = g.category_id"
)


def get_extraction(conn: Conn, collection_id: uuid.UUID) -> Row | None:
    return conn.execute(f"{EXTRACTION_SELECT} where c.id = %s", (collection_id,)).fetchone()


def attempts(conn: Conn, collection_id: uuid.UUID) -> list[Row]:
    return conn.execute(
        f"{ATTEMPT_SELECT} where collection_id = %s order by started_at, id", (collection_id,)
    ).fetchall()


def items(
    conn: Conn, collection_id: uuid.UUID, item_ids: list[uuid.UUID] | None = None
) -> list[Row]:
    """`item_ids`가 None이면 전부. 그 수집의 것이 아닌 id는 결과에 없다."""
    return conn.execute(
        f"{ITEM_SELECT} where i.collection_id = %(cid)s"
        " and (%(ids)s::uuid[] is null or i.id = any(%(ids)s::uuid[])) order by i.item_no",
        {"cid": collection_id, "ids": item_ids},
    ).fetchall()


# ───────────────────────────── 시도·전이 ─────────────────────────────


def lock_collection(conn: Conn, collection_id: uuid.UUID) -> Row | None:
    """시작·재시도·되돌리기 판정용. 행을 잠근 뒤 시도 수·마지막 시도의 키 지문을 따로 읽는다."""
    row = conn.execute(
        "select id, status, failure_reason, image_count, current_attempt_id from app.collections"
        " where id = %s for update",
        (collection_id,),
    ).fetchone()
    if row is None:
        return None
    extra = conn.execute(
        "select (select count(*) from app.extraction_attempts a"
        "   where a.collection_id = %s and a.called) as attempts_used,"
        " (select a.key_fingerprint from app.extraction_attempts a where a.id = %s) as failed_key",
        (collection_id, row["current_attempt_id"]),
    ).fetchone()
    assert extra is not None
    return {**row, **extra}


def insert_attempt(
    conn: Conn, attempt_id: uuid.UUID, collection_id: uuid.UUID, now: datetime | None
) -> date:
    row = conn.execute(
        f"insert into app.extraction_attempts (id, collection_id, budget_month)"
        f" values (%(id)s, %(cid)s, {KST_MONTH}) returning budget_month",
        {"id": attempt_id, "cid": collection_id, "now": now},
    ).fetchone()
    assert row is not None
    return row["budget_month"]


def begin_processing(
    conn: Conn,
    collection_id: uuid.UUID,
    attempt_id: uuid.UUID | None = None,
    from_status: str = "UPLOADED",
) -> bool:
    """UPLOADED(시작)·FAILED(재시도) → PROCESSING 조건부 전이. 이전 결과 열은 비운다.
    이미 다른 요청이 바꿨으면 False(행 잠금 뒤 재판정)."""
    cur = conn.execute(
        "update app.collections set status = 'PROCESSING', processing_started_at = now(),"
        " processed_at = null, failure_reason = null, extraction_model = null,"
        " current_attempt_id = %s where id = %s and status = %s",
        (attempt_id, collection_id, from_status),
    )
    return cur.rowcount == 1


def revert(conn: Conn, collection_id: uuid.UUID) -> bool:
    """FAILED(관문 차단) → UPLOADED. 처리 열·현재 시도를 비운다(시도 기록은 남는다)."""
    cur = conn.execute(
        "update app.collections set status = 'UPLOADED', processing_started_at = null,"
        " processed_at = null, failure_reason = null, extraction_model = null,"
        " current_attempt_id = null where id = %s and status = 'FAILED'",
        (collection_id,),
    )
    return cur.rowcount == 1


def lock_current(conn: Conn, collection_id: uuid.UUID, attempt_id: uuid.UUID) -> bool:
    """수집이 아직 이 시도로 처리 중인지(만료·새 시도면 False). 행을 잠근다."""
    row = conn.execute(
        "select 1 from app.collections where id = %s and status = 'PROCESSING'"
        " and current_attempt_id = %s for update",
        (collection_id, attempt_id),
    ).fetchone()
    return row is not None


def mark_called(conn: Conn, attempt_id: uuid.UUID, fingerprint: str | None) -> None:
    conn.execute(
        "update app.extraction_attempts set called = true, key_fingerprint = %s where id = %s",
        (fingerprint, attempt_id),
    )


def finish_attempt(
    conn: Conn,
    attempt_id: uuid.UUID,
    outcome: str,
    reason: str | None,
    model: str | None,
    at: datetime,
) -> None:
    conn.execute(
        "update app.extraction_attempts set finished_at = %s, outcome = %s, failure_reason = %s,"
        " extraction_model = %s where id = %s and outcome is null",
        (at, outcome, reason, model, attempt_id),
    )


def expire(conn: Conn, collection_id: uuid.UUID | None, now: datetime | None) -> int:
    """PROCESSING이 10분을 **넘은** 수집을 FAILED `expired`로(정확히 10분은 그대로). 조건부 갱신이라
    여러 요청이 겹쳐도 한 번만 반영된다. `collection_id`가 None이면 전부(T14b 정리 실행용)."""
    rows = conn.execute(
        "update app.collections set status = 'FAILED', failure_reason = 'expired',"
        " extraction_model = null, processed_at = coalesce(%(now)s::timestamptz, now())"
        " where status = 'PROCESSING' and (%(id)s::uuid is null or id = %(id)s::uuid)"
        f" and coalesce(%(now)s::timestamptz, now()) - processing_started_at > {EXPIRE_AFTER}"
        " returning current_attempt_id, processed_at",
        {"id": collection_id, "now": now},
    ).fetchall()
    for row in rows:
        if row["current_attempt_id"] is not None:
            finish_attempt(
                conn, row["current_attempt_id"], "FAILED", "expired", None, row["processed_at"]
            )
            release_on_expiry(conn, row["current_attempt_id"])
    return len(rows)


def release_on_expiry(conn: Conn, attempt_id: uuid.UUID) -> None:
    """만료(수집 행 잠금 안)에서 보내지 않은 것이 확실한 예약을 해제한다.

    외부 호출 전(called = false)이면 전부, 호출했으면 승인 전(RESERVED) 대체 예약만. 진행 중일 수
    있는 기본 호출·승인한 대체 호출(APPROVED)은 결과 불명이라 남긴다(사용으로 본다)."""
    rows = conn.execute(
        "select u.call_no, u.budget_month, u.reserved_micro from app.ai_usage_logs u"
        " join app.extraction_attempts a on a.id = u.attempt_id"
        " where u.attempt_id = %s and u.status = 'RESERVED' and (not a.called or u.call_no > 1)"
        " order by u.call_no for update of u",
        (attempt_id,),
    ).fetchall()
    for row in rows:
        lock_month(conn, row["budget_month"])
        settle_reservation(conn, attempt_id, row["call_no"], "RELEASED", None, None, None)
        add_to_month(conn, row["budget_month"], -int(row["reserved_micro"]), 0)


def approve_fallback(conn: Conn, attempt_id: uuid.UUID) -> None:
    """대체 호출 송신 승인을 기록한다(수집 행 잠금 안). 예약이 없으면(예산 없음) 아무것도 없다."""
    conn.execute(
        "update app.ai_usage_logs set status = 'APPROVED'"
        " where attempt_id = %s and call_no = 2 and status = 'RESERVED'",
        (attempt_id,),
    )


# ───────────────────────────── 비용 원장 ─────────────────────────────


def lock_month(conn: Conn, month: date) -> Row:
    """월 원장 행을 (없으면 만들고) 잠근다. 같은 달의 예약·정산은 이 잠금으로 줄을 선다."""
    conn.execute(
        "insert into app.ai_budget_months (month) values (%s) on conflict (month) do nothing",
        (month,),
    )
    row = conn.execute(
        "select reserved_micro, used_micro from app.ai_budget_months where month = %s for update",
        (month,),
    ).fetchone()
    assert row is not None
    return row


def add_to_month(conn: Conn, month: date, reserved: int, used: int) -> None:
    conn.execute(
        "update app.ai_budget_months set reserved_micro = reserved_micro + %s,"
        " used_micro = used_micro + %s where month = %s",
        (reserved, used, month),
    )


def insert_reservation(
    conn: Conn, attempt_id: uuid.UUID, call_no: int, month: date, model: str, amount: int
) -> None:
    conn.execute(
        "insert into app.ai_usage_logs (attempt_id, call_no, budget_month, model, reserved_micro)"
        " values (%s, %s, %s, %s, %s)",
        (attempt_id, call_no, month, model, amount),
    )


def lock_reservation(conn: Conn, attempt_id: uuid.UUID, call_no: int) -> Row | None:
    """아직 정산 전(RESERVED·APPROVED)인 예약. 이미 정산·해제됐으면 None(같은 정산을 두 번 하지
    않는다)."""
    return conn.execute(
        "select budget_month, model, reserved_micro from app.ai_usage_logs"
        " where attempt_id = %s and call_no = %s and status in ('RESERVED', 'APPROVED')"
        " for update",
        (attempt_id, call_no),
    ).fetchone()


def settle_reservation(
    conn: Conn,
    attempt_id: uuid.UUID,
    call_no: int,
    status: str,
    cost: int | None,
    input_tokens: int | None,
    output_tokens: int | None,
) -> None:
    conn.execute(
        "update app.ai_usage_logs set status = %s, cost_micro = %s, input_tokens = %s,"
        " output_tokens = %s, settled_at = now()"
        " where attempt_id = %s and call_no = %s and status in ('RESERVED', 'APPROVED')",
        (status, cost, input_tokens, output_tokens, attempt_id, call_no),
    )


def reservations_after(conn: Conn, attempt_id: uuid.UUID, made_calls: int) -> list[Row]:
    """호출하지 않은 예약(call_no > 실제 호출 수)."""
    return conn.execute(
        "select call_no from app.ai_usage_logs where attempt_id = %s and call_no > %s"
        " and status = 'RESERVED' order by call_no",
        (attempt_id, made_calls),
    ).fetchall()


def current_usage(conn: Conn, now: datetime | None) -> Row:
    row = conn.execute(
        f"select to_char(m.month, 'YYYY-MM') as month,"
        " coalesce(b.reserved_micro, 0) as reserved_micro, coalesce(b.used_micro, 0) as used_micro"
        f" from (select {KST_MONTH} as month) m"
        " left join app.ai_budget_months b on b.month = m.month",
        {"now": now},
    ).fetchone()
    assert row is not None
    return row


# ───────────────────────────── 운영 조회 (T19, 5.15) ─────────────────────────────


def kst_month(conn: Conn, now: datetime | None) -> date:
    """앱 시각(None이면 DB now())의 KST 달력 월 1일."""
    row = conn.execute(f"select {KST_MONTH} as month", {"now": now}).fetchone()
    assert row is not None and isinstance(row["month"], date)
    return row["month"]


def month_usage(conn: Conn, month: date) -> Row:
    """월 원장 + 결과 불명(정산했지만 토큰을 몰라 예약액을 사용으로 본) 금액. 기록 없으면 0."""
    row = conn.execute(
        "select coalesce((select reserved_micro from app.ai_budget_months where month = %(m)s), 0)"
        " as reserved_micro,"
        " coalesce((select used_micro from app.ai_budget_months where month = %(m)s), 0)"
        " as used_micro,"
        " coalesce((select sum(cost_micro) from app.ai_usage_logs where budget_month = %(m)s"
        "   and status = 'SETTLED' and input_tokens is null), 0) as unknown_micro",
        {"m": month},
    ).fetchone()
    assert row is not None
    return row


def model_usage(conn: Conn, month: date) -> list[Row]:
    """모델별 호출 수·토큰(아는 호출만)·사용·예약(모델 이름순)."""
    return conn.execute(
        "select model,"
        " count(*) filter (where status = 'SETTLED') as settled_calls,"
        " count(*) filter (where status in ('RESERVED', 'APPROVED')) as pending_calls,"
        " count(*) filter (where status = 'RELEASED') as released_calls,"
        " coalesce(sum(input_tokens) filter (where status = 'SETTLED'), 0) as input_tokens,"
        " coalesce(sum(output_tokens) filter (where status = 'SETTLED'), 0) as output_tokens,"
        " coalesce(sum(cost_micro) filter (where status = 'SETTLED'), 0) as used_micro,"
        " coalesce(sum(reserved_micro) filter (where status in ('RESERVED', 'APPROVED')), 0)"
        " as reserved_micro"
        " from app.ai_usage_logs where budget_month = %s group by model order by model",
        (month,),
    ).fetchall()


def attempt_counts(conn: Conn, month: date) -> Row:
    row = conn.execute(
        "select count(*) as total, count(*) filter (where called) as called,"
        " count(*) filter (where outcome = 'PENDING_REVIEW') as succeeded,"
        " count(*) filter (where outcome = 'FAILED') as failed,"
        " count(*) filter (where outcome is null) as running"
        " from app.extraction_attempts where budget_month = %s",
        (month,),
    ).fetchone()
    assert row is not None
    return row


def list_attempts(
    conn: Conn, outcome: str | None, after: tuple[datetime, uuid.UUID] | None, limit: int
) -> list[Row]:
    """시작 시각·id 최신순. 비용은 같은 쿼리의 부분 합(행마다 추가 쿼리 없음)."""
    return conn.execute(
        "select a.id, a.collection_id, c.collection_type, s.name as store_name,"
        " c.status as collection_status,"
        " coalesce(c.current_attempt_id = a.id, false) as is_current,"
        " a.started_at, a.finished_at, a.called, a.outcome, a.failure_reason, a.extraction_model,"
        " (select sum(u.cost_micro) from app.ai_usage_logs u"
        "   where u.attempt_id = a.id and u.status = 'SETTLED') as cost_micro"
        " from app.extraction_attempts a"
        " join app.collections c on c.id = a.collection_id"
        " join app.stores s on s.id = c.store_id"
        " where (%(outcome)s::text is null"
        "        or (%(outcome)s = 'RUNNING' and a.outcome is null) or a.outcome = %(outcome)s)"
        " and (%(after_at)s::timestamptz is null"
        "      or (a.started_at, a.id) < (%(after_at)s, %(after_id)s))"
        " order by a.started_at desc, a.id desc limit %(limit)s",
        {
            "outcome": outcome,
            "after_at": after[0] if after else None,
            "after_id": after[1] if after else None,
            "limit": limit,
        },
    ).fetchall()


def insert_items(conn: Conn, collection_id: uuid.UUID, output: ExtractionOutput) -> None:
    rows = [
        (
            collection_id,
            item_no,
            item.product_name,
            item.brand,
            None if item.quantity is None else Decimal(repr(item.quantity)),
            item.quantity_unit,
            item.pack_count,
            item.barcode,
            item.price_type,
            item.sale_price,
            item.regular_price,
            item.buy_count,
            item.free_count,
            item.bundle_quantity,
            item.condition_description,
            list(item.evidence_images),
            list(item.uncertain_fields),
        )
        for item_no, item in enumerate(output.items, start=1)
    ]
    with conn.cursor() as cur:
        cur.executemany(
            "insert into app.collection_items (collection_id, item_no, product_name, brand,"
            " quantity, quantity_unit, pack_count, barcode, price_type, sale_price, regular_price,"
            " buy_count, free_count, bundle_quantity, condition_description, evidence_images,"
            " uncertain_fields) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " %s, %s::smallint[], %s::text[])",
            rows,
        )


def mark_pending_review(
    conn: Conn,
    collection_id: uuid.UUID,
    attempt_id: uuid.UUID,
    output: ExtractionOutput,
    model: str,
) -> None:
    doc = output.document
    row = conn.execute(
        "update app.collections set status = 'PENDING_REVIEW', processed_at = now(),"
        " extraction_model = %s, extracted_store_name = %s, extracted_observed_at = %s,"
        " extracted_promotion_start = %s, extracted_promotion_end = %s"
        " where id = %s and status = 'PROCESSING' and current_attempt_id = %s"
        " returning processed_at",
        (
            model,
            doc.store_name,
            doc.observed_at,
            doc.promotion_start,
            doc.promotion_end,
            collection_id,
            attempt_id,
        ),
    ).fetchone()
    if row is not None:
        finish_attempt(conn, attempt_id, "PENDING_REVIEW", None, model, row["processed_at"])


def mark_failed(
    conn: Conn, collection_id: uuid.UUID, attempt_id: uuid.UUID, reason: str, model: str | None
) -> bool:
    """PROCESSING → FAILED. 이 시도로 처리 중이 아니면(만료·새 시도가 이미 바꿈) 덮어쓰지 않고
    False."""
    row = conn.execute(
        "update app.collections set status = 'FAILED', processed_at = now(), failure_reason = %s,"
        " extraction_model = %s where id = %s and status = 'PROCESSING' and current_attempt_id = %s"
        " returning processed_at",
        (reason, model, collection_id, attempt_id),
    ).fetchone()
    if row is None:
        return False
    finish_attempt(conn, attempt_id, "FAILED", reason, model, row["processed_at"])
    return True
