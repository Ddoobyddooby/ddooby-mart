-- T14a 추출 처리 안정화: 시도 기록·재시도·되돌리기·만료·비용 원장 (docs/db/schema.md 5.4절,
-- docs/api/contract.md 5.8절)
--
-- * 시도(extraction_attempts): PROCESSING 전이 1회 = 시도 1행. 외부 호출까지 간 시도(called)만 세어
--   수집당 3회까지. 관문 차단 시도도 기록하지만 세지 않는다
-- * collections.current_attempt_id: 지금(또는 마지막) 시도. 결과 저장·실패 기록은 이 값이 맞을 때만
--   (만료 뒤 늦게 온 원래 요청이 새 시도를 덮어쓰지 못하게)
-- * 재시도 FAILED → PROCESSING(관문 밖 재시도 가능 사유), 되돌리기 FAILED → UPLOADED(관문 차단 사유)
-- * 비용: KST 달력 월 원장(micro-USD 정수). 호출 전 예약, 호출 뒤 실제 토큰으로 정산

-- ───────────────────────────── 시도 ─────────────────────────────

create table app.extraction_attempts (
  id uuid not null,
  collection_id uuid not null,
  started_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  -- 예약·정산이 귀속되는 KST 달력 월(1일). 시도 시작 시각 기준(대체 호출 포함)
  budget_month date not null,
  called boolean not null default false,
  -- 호출에 쓴 키의 sha256 앞 12자(키 자체는 저장하지 않는다). auth_error 재시도 판정용
  key_fingerprint text,
  finished_at timestamptz,
  outcome text,
  failure_reason text,
  extraction_model text,
  constraint extraction_attempts_pkey primary key (id),
  constraint extraction_attempts_id_collection_key unique (id, collection_id),
  constraint extraction_attempts_collection_id_fkey foreign key (collection_id)
    references app.collections (id) on delete restrict,
  constraint extraction_attempts_month_first_day check (extract(day from budget_month) = 1),
  constraint extraction_attempts_fingerprint_shape check (
    key_fingerprint is null or key_fingerprint ~ '^[0-9a-f]{12}$'),
  constraint extraction_attempts_outcome_known check (
    outcome is null or outcome in ('PENDING_REVIEW', 'FAILED')),
  constraint extraction_attempts_finished_consistent check (
    (finished_at is null) = (outcome is null)
    and (failure_reason is not null) = (outcome is not distinct from 'FAILED')
    and (finished_at is null or finished_at >= started_at)),
  constraint extraction_attempts_failure_reason_known check (failure_reason is null or failure_reason in (
    'timeout', 'rate_limit', 'upstream_error', 'auth_error', 'network_error',
    'refusal', 'incomplete', 'empty_response', 'invalid_structure', 'no_items', 'save_failed',
    'expired',
    'collection_not_found', 'collection_not_ready', 'image_not_ready', 'redaction_required',
    'unexpected_path', 'storage_unavailable', 'object_missing', 'hash_mismatch', 'not_jpeg',
    'metadata_present', 'undecodable', 'decoder_busy', 'changed_during_load', 'too_large'))
);
comment on table app.extraction_attempts is
  'AI 추출 시도(PROCESSING 전이 1회 = 1행). called = 외부 호출까지 감(수집당 3회 한도에 셈) (T14a)';
create index extraction_attempts_collection_id_idx
  on app.extraction_attempts (collection_id, started_at);

alter table app.collections
  add column current_attempt_id uuid,
  -- 시도는 그 수집의 것이어야 한다. 시도 → 수집 FK와 서로 물려 있어 NO ACTION·지연 검사로 둔다
  -- (테스트 정리가 한 트랜잭션에서 둘 다 지울 수 있게. 실행 역할은 DELETE 권한이 없다)
  add constraint collections_current_attempt_fkey foreign key (current_attempt_id, id)
    references app.extraction_attempts (id, collection_id) on delete no action
    deferrable initially deferred,
  add constraint collections_current_attempt_consistent check (
    current_attempt_id is null or status in ('PROCESSING', 'PENDING_REVIEW', 'FAILED')),
  drop constraint collections_failure_reason_known,
  add constraint collections_failure_reason_known check (failure_reason is null or failure_reason in (
    'timeout', 'rate_limit', 'upstream_error', 'auth_error', 'network_error',
    'refusal', 'incomplete', 'empty_response', 'invalid_structure', 'no_items', 'save_failed',
    'expired',
    'collection_not_found', 'collection_not_ready', 'image_not_ready', 'redaction_required',
    'unexpected_path', 'storage_unavailable', 'object_missing', 'hash_mismatch', 'not_jpeg',
    'metadata_present', 'undecodable', 'decoder_busy', 'changed_during_load', 'too_large'));
create index collections_current_attempt_id_idx on app.collections (current_attempt_id, id);

comment on column app.collections.current_attempt_id is
  '지금(또는 마지막) 추출 시도. 결과 저장은 이 값이 같을 때만(만료 뒤 늦은 응답 거부, T14a)';

-- ───────────────────────────── 비용 원장 ─────────────────────────────

create table app.ai_budget_months (
  month date not null,
  -- 아직 정산하지 않은 예약 합계. 결과 불명·만료 시도의 예약은 해제하지 않는다(사용으로 본다)
  reserved_micro bigint not null default 0,
  used_micro bigint not null default 0,
  created_at timestamptz not null default now(),
  constraint ai_budget_months_pkey primary key (month),
  constraint ai_budget_months_first_day check (extract(day from month) = 1),
  constraint ai_budget_months_amounts check (reserved_micro >= 0 and used_micro >= 0)
);
comment on table app.ai_budget_months is
  'AI 비용 KST 달력 월 원장(micro-USD). 새 시도는 used + reserved + 예상 최대액 <= 한도일 때만 (T14a)';

create table app.ai_usage_logs (
  id uuid not null default gen_random_uuid(),
  attempt_id uuid not null,
  call_no smallint not null,
  budget_month date not null,
  model text not null,
  reserved_micro bigint not null,
  status text not null default 'RESERVED',
  input_tokens integer,
  output_tokens integer,
  cost_micro bigint,
  created_at timestamptz not null default now(),
  settled_at timestamptz,
  constraint ai_usage_logs_pkey primary key (id),
  constraint ai_usage_logs_attempt_call_key unique (attempt_id, call_no),
  constraint ai_usage_logs_attempt_id_fkey foreign key (attempt_id)
    references app.extraction_attempts (id) on delete restrict,
  constraint ai_usage_logs_budget_month_fkey foreign key (budget_month)
    references app.ai_budget_months (month) on delete restrict,
  constraint ai_usage_logs_call_no_range check (call_no in (1, 2)),
  -- APPROVED: 대체 호출 송신을 수집 행 잠금 안에서 승인함(진행 중 호출, 만료돼도 해제하지 않는다)
  constraint ai_usage_logs_status_known check (
    status in ('RESERVED', 'APPROVED', 'SETTLED', 'RELEASED')),
  constraint ai_usage_logs_amounts check (
    reserved_micro >= 0 and (cost_micro is null or cost_micro >= 0)
    and (input_tokens is null or input_tokens >= 0)
    and (output_tokens is null or output_tokens >= 0)),
  -- 정산(SETTLED)만 비용이 있다. 예약 중(RESERVED·APPROVED)만 정산 시각이 없다
  constraint ai_usage_logs_status_consistent check (
    (cost_micro is not null) = (status = 'SETTLED')
    and (settled_at is null) = (status in ('RESERVED', 'APPROVED')))
);
comment on table app.ai_usage_logs is
  '모델 호출별 예약·정산(micro-USD). 키·이미지·응답은 저장하지 않는다 (T14a)';
create index ai_usage_logs_budget_month_idx on app.ai_usage_logs (budget_month);

-- ───────────────────────────── 상태 규칙 ─────────────────────────────

-- 수집 상태 전이(T11 + T13 + T14a):
--   UPLOADING → UPLOADED(슬롯이 모두 VERIFIED) | CANCELLED
--   UPLOADED → PROCESSING
--   PROCESSING → PENDING_REVIEW(후보 1개 이상) | FAILED
--   FAILED → PROCESSING(재시도: 관문 밖 재시도 가능 사유, 외부 호출까지 간 시도 3회 미만)
--   FAILED → UPLOADED(되돌리기: 관문 차단 사유)
-- auth_error 재시도의 키 교체 확인은 API가 한다(키 지문은 서버 설정이라 DB가 모른다)
create or replace function app.collections_status_transition()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.status is not distinct from old.status then
    return new;
  end if;
  if not (
    (old.status = 'UPLOADING' and new.status in ('UPLOADED', 'CANCELLED'))
    or (old.status = 'UPLOADED' and new.status = 'PROCESSING')
    or (old.status = 'PROCESSING' and new.status in ('PENDING_REVIEW', 'FAILED'))
    or (old.status = 'FAILED' and new.status = 'PROCESSING' and old.failure_reason in (
      'timeout', 'rate_limit', 'upstream_error', 'network_error', 'auth_error', 'save_failed',
      'expired', 'invalid_structure', 'no_items'))
    or (old.status = 'FAILED' and new.status = 'UPLOADED' and old.failure_reason in (
      'collection_not_found', 'collection_not_ready', 'image_not_ready', 'redaction_required',
      'unexpected_path', 'storage_unavailable', 'object_missing', 'hash_mismatch', 'not_jpeg',
      'metadata_present', 'undecodable', 'decoder_busy', 'changed_during_load', 'too_large'))
  ) then
    raise exception 'collection status cannot change from % to %', old.status, new.status
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'UPLOADED' and (
    select count(*) filter (where ci.status = 'VERIFIED') <> new.image_count
           or count(*) <> new.image_count
    from app.collection_images ci where ci.collection_id = new.id
  ) then
    raise exception 'collection images are not all verified'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'PROCESSING' and (
    select count(*) from app.extraction_attempts a where a.collection_id = new.id and a.called
  ) >= 3 then
    raise exception 'extraction attempts are exhausted'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  if new.status = 'PENDING_REVIEW'
     and not exists (select 1 from app.collection_items i where i.collection_id = new.id) then
    raise exception 'pending review needs at least one extracted item'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_status_transition';
  end if;
  return new;
end
$$;

-- 처리 열은 상태 전이와 함께만 바뀐다. 현재 시도는 PROCESSING에 들어갈 때(새 시도)와 되돌리기
-- (UPLOADED, 비움)에만 바뀐다 — 처리 중·끝난 뒤에 다른 시도로 바꿔 끼우지 못한다
create or replace function app.collections_extraction_columns()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.status is not distinct from old.status and (
    new.processing_started_at, new.processed_at, new.failure_reason, new.extraction_model,
    new.extracted_store_name, new.extracted_observed_at, new.extracted_promotion_start,
    new.extracted_promotion_end, new.current_attempt_id
  ) is distinct from (
    old.processing_started_at, old.processed_at, old.failure_reason, old.extraction_model,
    old.extracted_store_name, old.extracted_observed_at, old.extracted_promotion_start,
    old.extracted_promotion_end, old.current_attempt_id
  ) then
    raise exception 'extraction columns change only with a status transition'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_extraction_columns';
  end if;
  if old.status = 'PROCESSING' and new.processing_started_at is distinct from old.processing_started_at
  then
    raise exception 'processing_started_at cannot change after processing started'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_extraction_columns';
  end if;
  if new.current_attempt_id is distinct from old.current_attempt_id
     and new.status not in ('PROCESSING', 'UPLOADED') then
    raise exception 'current attempt changes only when a new attempt starts or on revert'
      using errcode = 'integrity_constraint_violation',
            constraint = 'collections_extraction_columns';
  end if;
  return new;
end
$$;

revoke all on function app.collections_status_transition() from public;
revoke all on function app.collections_extraction_columns() from public;

-- ───────────────────────────── 권한·RLS ─────────────────────────────

grant update (current_attempt_id) on app.collections to app_api;

grant select on app.extraction_attempts to app_api;
grant insert (id, collection_id, budget_month) on app.extraction_attempts to app_api;
grant update (called, key_fingerprint, finished_at, outcome, failure_reason, extraction_model)
  on app.extraction_attempts to app_api;

grant select on app.ai_budget_months to app_api;
grant insert (month) on app.ai_budget_months to app_api;
grant update (reserved_micro, used_micro) on app.ai_budget_months to app_api;

grant select on app.ai_usage_logs to app_api;
grant insert (attempt_id, call_no, budget_month, model, reserved_micro) on app.ai_usage_logs to app_api;
grant update (status, input_tokens, output_tokens, cost_micro, settled_at)
  on app.ai_usage_logs to app_api;

alter table app.extraction_attempts enable row level security;
alter table app.ai_budget_months enable row level security;
alter table app.ai_usage_logs enable row level security;
create policy app_api_all on app.extraction_attempts for all to app_api using (true) with check (true);
create policy app_api_all on app.ai_budget_months for all to app_api using (true) with check (true);
create policy app_api_all on app.ai_usage_logs for all to app_api using (true) with check (true);
