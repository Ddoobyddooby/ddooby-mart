-- T05-F 로그인 시도 제한: 최근 시도 기록 (docs/db/schema.md 5.9절, docs/api/contract.md 5.21절)
--
-- * 이메일·IP 원문을 두지 않는다. API가 서버 키로 만든 HMAC-SHA256(32바이트)만 저장한다
-- * 한도 판정은 API가 (목적, IP), TOTP는 이어서 (TOTP, 이메일) advisory 트랜잭션 잠금 안에서 한다.
--   DB는 형식만 지킨다
-- * 24시간이 지난 행은 API가 새 시도 때 지운다(그래서 app_api에 DELETE가 있다)

create table app.login_attempts (
  id uuid not null default gen_random_uuid(),
  purpose text not null,
  email_hash bytea not null,
  ip_hash bytea not null,
  created_at timestamptz not null default now(),
  constraint login_attempts_pkey primary key (id),
  constraint login_attempts_purpose_allowed check (purpose in ('PASSWORD', 'TOTP')),
  constraint login_attempts_email_hash_length check (octet_length(email_hash) = 32),
  constraint login_attempts_ip_hash_length check (octet_length(ip_hash) = 32)
);
-- 한도 판정: 같은 목적·IP의 최근 행(이메일+IP 한도도 이 안에서 센다)
create index login_attempts_window_idx on app.login_attempts (purpose, ip_hash, created_at desc);
-- TOTP의 이메일 전체 한도: 위치와 무관하게 같은 이메일의 최근 행. PASSWORD에는 이 한도가 없다
create index login_attempts_totp_email_idx on app.login_attempts (email_hash, created_at desc)
  where purpose = 'TOTP';
-- 오래된 행 정리
create index login_attempts_created_idx on app.login_attempts (created_at);

grant select, delete on app.login_attempts to app_api;
grant insert (purpose, email_hash, ip_hash) on app.login_attempts to app_api;

alter table app.login_attempts enable row level security;
create policy app_api_all on app.login_attempts for all to app_api using (true) with check (true);
