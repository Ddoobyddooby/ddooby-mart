판정: 통과 (S1·S2 없음, S3 3건 · 재리뷰 1 통과: S3-1 해소 · 재리뷰 2 통과: 새 S3 1건)

# T05-F 관리자 2단계 인증·로그인 시도 제한 독립 리뷰 — claude-review (듀얼 검증)

- 대상: `feat/T05-F-admin-mfa` origin/main(b4bf2fc)..27aabf9 (PR #59, 커밋 10개, 80파일 +2374/−221). 전용 detached worktree `../ddooby-mart-t05f-review`(리뷰 후 삭제)
- 기준: contract 5절·5.21, TASKS T05-F, `.claude-out/T05-review.md` S2-2·S3-5. 다른 리뷰어 결과는 보지 않았다
- 환경: 내 격리 스택(project `ddooby-mart-audit`, 583xx)에서 TOTP를 켜고 `jwt_expiry` 900으로 다시 시작했다. 이 브랜치의 migration은 psql로 적용했다. 운영 빌드 웹 :3093, API :8093. 공유 DB 54322·다른 worktree 미사용, 외부 실호출 0회. 키·비밀번호·TOTP 비밀값은 권한 600 파일에만 두고 출력하지 않았다. 리뷰가 끝난 뒤 비밀값 파일을 지웠다

## 직접 실행한 검증

| 항목 | 결과 |
|---|---|
| T05-F 관련 API 테스트(test_admin_auth·test_login_attempts·test_login_attempt_api·test_admin_me·test_security·test_reset_admin_mfa·test_privileges·test_migration_chain, 실제 Auth·DB) | 457 통과, 건너뜀 0 |
| web lint·typecheck·test | 통과(1119) |
| 운영 빌드 번들 | `SUPABASE_PUBLISHABLE_KEY`·`INTERNAL_API_KEY` 값이 `.next/static`·`.next/server` 어디에도 없음(런타임에 읽음). 로그인 HTML에도 없음 |
| 비관리자, 맞는 비밀번호 | "이메일 또는 비밀번호를 확인해 주세요."(틀렸을 때와 같은 문구). 뒤이은 `/api/v1/admin/me`는 401로, 세션이 남지 않음 |
| 비밀번호만 통과한 관리자(aal1) | `/api/v1/admin/me` 403 `MFA_REQUIRED`. 이미지 바이트 경로 403. `/admin/prices`·`/admin/security`는 `/admin/login?next=…`로 이동 |
| 첫 등록 | 이름 → QR·비밀 키 → 숫자 확인 → `/admin`, me 200. 비밀 키는 주소·localStorage·sessionStorage·document.cookie에 없고 웹·API 로그에도 없음. 이메일·비밀번호도 로그에 없음 |
| 숫자 제한 | 같은 이메일·위치에서 5번째 기록 뒤 "여러 번 틀려 잠시 막았어요. 15분 뒤에…". 막힌 동안에는 맞는 숫자도 막힘(기록 늘지 않음, DB TOTP 5건 유지) |
| 예비 앱·삭제 | aal2에서 예비 앱 등록 → 로그인에 쓴 앱 삭제 → 남은 1개는 "마지막 앱이라 지울 수 없어요" |
| 초기화 명령 | 성공 시 "지운 인증 앱 1개, 끝낸 세션 1개" rc=0. 없는 이메일과 DB 연결 실패는 "실패: …" rc=1로, 성공으로 알리지 않음 |
| 초기화 뒤 브라우저 | 남은 access token으로 관리자 화면이 계속 열림(문서대로 최대 15분). 보안 화면은 "로그인이 끝났어요"를 보여 주고, "다시 로그인"을 누르면 세션을 지우고 로그인 폼으로 감(무한 이동 없음) |
| next 외부 이동 | `/admin/login?next=https://evil.example/` → `/admin` |
| 프록시 내부 경로 | `internal`·`INTERNAL`·`intern%61l`·`%2569nternal`·`internal%2F…`·`internal;x`·`internal.json`은 모두 막힘. `internals`·전각 `ｉnternal`은 통과하지만 API에 없는 경로라 404 |
| 회귀: 수집 업로드 | aal2 관리자로 합성 JPEG 1장 업로드 성공. 표시용 이미지 바이트 200(브라우저는 공개 키 없이 서명 URL로 올림) |
| 390px·접근성 | 로그인·이름·QR·틀린 숫자 화면 모두 가로 넘침 없음. 입력마다 라벨, `one-time-code`·`inputmode=numeric`, 오류는 `aria-invalid`·`aria-describedby`·alert로 알림 |
| 변이 시험 31개 | 26개 잡힘, 4개 살아남음(S3-1), 1개는 적용 실패(정리 SQL 문자열 불일치, 판단 제외) |

## S3

### S3-1 화면 쪽 인증 앱 규칙에 테스트가 없다(변이 시험)
- `apps/web/src/app/admin/security-actions.ts`에서 살아남은 변이:
  - `if (stage === "login" && apps.length > 0) redirect(...)` 제거. aal1에서 새 앱을 붙이는 것은 Auth도 거부하며, test_admin_auth가 실제 Auth로 확인한다
  - `confirmAppAction`의 앱 수 검사를 `false`로 바꿈
  - `removeAppAction`의 `apps.length < 2`를 `< 1`로 바꿈. **마지막 앱 삭제 금지는 화면 규칙뿐**이다. Auth는 aal2에서 마지막 앱 삭제를 허용한다
- `lib/env.ts`의 `INTERNAL_API_KEY` 32자 검사 제거도 살아남았다. API도 짧은 키면 503이라 실제 영향은 없다
- 삭제 직렬화(`removing`)는 서버 프로세스 하나 안에서만 통한다(코드 주석에 적혀 있음). 인스턴스가 여러 개면 두 탭에서 동시에 지워 0개가 될 수 있다. 추정이고 재현하지 않았다
- 수정 제안: 이 세 액션은 `readAccount`·`getAdminStatus`·supabase mfa를 모의로 두고 단위 테스트를 더한다. 여러 인스턴스 경합은 R01에서 단일 인스턴스인지 확인하거나 남는 위험으로 적는다

### S3-2 비관리자 계정의 맞는 비밀번호가 응답 시간으로 구분된다(실측, 로컬)
- 위치: `apps/web/src/app/admin/actions.ts` `loginAction`. 맞는 비밀번호면 `fetchAdminMe`와 `signOut`이 더 돈다
- 근거: 비관리자 계정으로 틀린 비밀번호와 맞는 비밀번호를 번갈아 4번씩 보냄. 제출부터 완료까지 틀림 91~106ms, 맞음 116~121ms(약 25ms 차이). 문구·쿠키는 같다
- 영향: contract 5.21의 "비밀번호가 맞는지 알 수 없게"가 시간으로는 지켜지지 않는다. 시도마다 기록되어 이메일+위치당 15분 5번만 잴 수 있다. 공개 가입이 꺼져 있어 비관리자 계정은 드물고, 관리자 계정은 맞으면 다음 단계로 가므로 원래 구분된다. 영향은 작다
- 수정 제안: 고친다면 `wrong` 분기의 응답 시간을 맞춘다(지연을 더하거나 같은 호출을 거침). 아니면 contract에 "시간 차이는 막지 않는다"를 남는 위험으로 적는다

### S3-3 숫자 추측에 계정 전체 한도가 없다(설계 확인 요청)
- 한도는 이메일+위치 5번, 위치 전체 20번이다(사용자 결정은 "같은 이메일과 접속 위치에서"). 비밀번호를 아는 공격자가 위치를 바꿔 가며 시도하면 계정 하나에 위치 수 × 5번씩 숫자를 넣을 수 있다
- 다만 실제로는 Supabase의 IP별 한도가 웹 서버 IP 기준이라 전체 상한 역할을 할 수 있다(운영 미확인, contract에 남는 위험으로 적혀 있음)
- 제안(claude-main·사용자 판단): TOTP 목적에만 이메일 전체 한도를 더한다(예: 15분 30번). 숫자 단계는 비밀번호를 알아야 닿으므로, 이 한도로 관리자를 막는 것도 비밀번호를 아는 사람만 할 수 있다

## 관찰(결함 아님)
- 로그인에 쓴 앱을 지운 뒤에도 세션은 aal2로 남는다(DB `auth.sessions.aal = aal2`, me 200). 코드 주석 "새 토큰은 2단계 전이다"와 로컬 Auth 동작이 다르다. `refreshSession()`의 error도 보지 않는다. 지운 사람이 이미 2단계를 마친 본인이라 보안 영향은 없다. 주석만 고치면 된다
- `CLIENT_IP_HEADER`를 비우면 모두 한 위치(`unknown`)로 센다. 그래서 누구든 20번 틀리면 15분 동안 모든 관리자의 비밀번호 로그인이 막힌다. 사용자가 보낸 값이 그대로 통과하는 헤더를 지정하면 한도를 우회한다. DEVELOPMENT 198행에 적혀 있으니 R01 배포 점검 목록에 반드시 넣는다
- 이전 리뷰 S2-2(시도 제한이 웹 서버 IP에 걸림)는 앱 수준 제한으로 해소됐다. 다만 여러 IP로 Supabase의 웹 서버 IP 한도를 채우는 가용성 위험은 남고 contract에 남는 위험으로 적혀 있다. S3-5(로그아웃 뒤 토큰 1시간)는 900초와 aal 검사로 해소됐다
- 초기화 명령은 한 트랜잭션에서 지우고 남은 것을 다시 센다. 연결이나 커밋이 실패하면 "완료로 보지 말고 다시 실행"으로 알린다. 성공을 거짓으로 알리는 경로를 찾지 못했다

## 반영 조건
- 반영 보류 없음. S3-1 테스트 보강은 이 PR에서, S3-2·S3-3은 claude-main 판단(후속 또는 contract의 남는 위험)

## 미확인
- 운영 배포의 IP 헤더(Vercel 등)와 Supabase 운영 한도(로그인·verify)
- 여러 인스턴스에서 동시 삭제
- 15분 경계의 세션 갱신 경쟁(여러 탭이 동시에 refresh). 15분을 기다리지 않았다
- 실제 휴대폰 인증 앱(숫자는 같은 알고리즘으로 계산해 넣음), iPhone, 1280 화면
- migration은 `db reset`이 아니라 기존 격리 DB에 psql로 적용했다(test_migration_chain·test_privileges는 통과)


## 재리뷰 1 — 27aabf9..0ef258f 동작 변경 2곳 (2026-12-26)

판정: 통과 (S3-1 해소, 새 지적 없음)

- 대상: 0ef258f `apps/web/src/app/admin/security-actions.ts` `remove()`의 갱신 처리, `components/admin/security/app-list.tsx` 삭제 확인 문구. 함께 들어온 `security-actions.test.ts`(+142)·`lib/env.test.ts`(+14). T31-A 리뷰 worktree `../ddooby-mart-t31a-review`(51bf739, 0ef258f 포함)에서 확인
- **갱신 처리**: `unenroll`이 성공한 뒤의 `refreshSession()`을 try 밖으로 빼고 `.catch(() => undefined)`로 감쌌다. 전에는 갱신이 예외를 던지면 이미 지운 앱을 "다시 시도"로 알렸다(삭제는 됐는데 실패로 보임). 지금은 삭제 성공을 그대로 알린다. 갱신이 `{ error }`를 돌려주는 경우는 전에도 지금도 무시한다. 갱신하지 못하면 옛 토큰(최대 15분)이 aal2로 남지만, 지운 사람이 이미 2단계를 마친 본인이라 권한이 넓어지지 않는다(1차 리뷰 관찰과 같은 판단). `unenroll` 실패·예외는 여전히 RETRY이고 그때는 갱신하지 않는다
- **문구·주석**: "마지막으로 숫자를 확인한 앱이면 남은 앱으로 다시 확인해야 해요." 1차 리뷰 관찰("로그인에 쓴 앱을 지워도 aal2로 남음")은 예비 앱을 등록·확인한 뒤 로그인 앱을 지운 경우였다. 세션의 기준 앱이 마지막으로 확인한 앱이라는 설명과 맞는다. 주석과 실제 동작의 불일치가 해소됐다
- **테스트**: `vitest run security-actions.test.ts env.test.ts` 12 통과. 갱신을 다시 try 안에서 실패로 알리게 되돌리면 "지운 뒤 새 토큰을 받는다. 받지 못해도 삭제는 성공이다"가 실패한다(변이 잡힘)
- **S3-1 변이 재시험**: 1차에서 살아남은 4개를 다시 넣었다. 로그인 단계 앱이 있으면 되돌리기 제거, 등록 확인의 앱 수 검사 `false`, 마지막 앱 삭제 `< 2`→`< 1`, 내부 키 32자 검사 제거 모두 잡힘. 매번 원래대로 되돌렸다
- 남는 것: 여러 인스턴스에서 동시에 지우는 경합은 1차대로 미확인(R01 점검 대상)


## 재리뷰 2 — 0ef258f..8f3f306 인증 앱 숫자의 이메일 전체 한도 (2026-12-26)

판정: 통과 (S1·S2 없음, S3 1건)

- 대상: 2e23d38(contract 5.21·schema 문서), 8f3f306(`login_attempt/service.py` +41/−14, migration 부분 인덱스 1개, `test_login_attempts.py` +93). 사용자 승인(2026-12-26) 변경. 웹 변경 없음
- 기준: contract 5.21 "한도"·"남은 위험". 다른 리뷰어 결과는 보지 않았다
- 환경: 전용 detached worktree `../ddooby-mart-t05f-r2`(8f3f306), 격리 Supabase `ddooby-mart-review-r2`(포트 2873x, 이 브랜치 migration을 새 DB에 적용). 포트 3001·8002·546xx·공유 DB 54322 미사용. 키는 권한 600 파일에만 두고 출력하지 않았다. 리뷰 뒤 격리 DB와 키 파일·worktree를 지웠다. 제품 코드는 고치지 않았다. 변이는 매번 되돌렸다

### 직접 실행한 검증

| 항목 | 결과 |
|---|---|
| API 전체 pytest(`CI_FORBID_SKIPS=1`, 실제 DB·Auth) | 3184 통과, 건너뜀 0 |
| ruff check · pyright(login_attempt·테스트) | 통과 · 0 errors |
| 부분 인덱스 | 2만 행(TOTP·PASSWORD 반씩)을 넣고 ANALYZE 뒤 EXPLAIN(되돌림). 사용자 정의 계획과 일반 계획(`force_generic_plan`, psycopg가 5번째부터 쓰는 준비된 문장과 같음) 모두 `Bitmap Index Scan on login_attempts_totp_email_idx`. purpose를 상수로 적은 덕에 일반 계획에서도 부분 인덱스 조건이 성립한다 |

### 중점별 판단

- **위치가 다른 동시 요청에서 30건**: 지킨다. 같은 이메일의 TOTP 요청은 각자 다른 IP 잠금을 쥔 채 (TOTP, 이메일) 잠금에서 줄을 선다. 잠금을 얻은 뒤의 새 문장에서 세므로 앞 요청이 커밋한 행이 보인다(요청마다 `get_db` 트랜잭션 하나, 커밋에 잠금이 풀림). 아래 burst 시험에서 한도 직전 29건 + 위치가 다른 30건 동시 → 정확히 1건만 허용(5/5)
- **교착**: 없다. 모든 요청이 IP → 이메일 순서로 잡고, 이메일 잠금을 쥔 뒤에는 아무것도 기다리지 않는다. PASSWORD는 (PASSWORD, IP) 하나만 잡아 이름이 겹치지 않는다. 정리 잠금은 `pg_try_advisory_xact_lock`이라 기다리지 않는다. 정리 DELETE는 24시간 넘은 행만 건드리고 release는 방금 만든 행을 지워 행 잠금도 겹치지 않는다. 64비트 해시 충돌로 이름이 겹치면 이론상 교착이 가능하다. 그러면 Postgres가 감지해 500 하나로 끝난다. 무시해도 된다
- **가장 긴 대기**: `max(waits)`. 셋 중 어느 한도가 더 긴 경우도 테스트가 둘 다 본다(M3 잡힘)
- **PASSWORD 영향 없음**: 이메일 전체 집계는 `purpose = 'TOTP'` 행만 세고 TOTP 요청에만 더한다. PASSWORD 35건을 흩어 보내도 막히지 않고, TOTP 집계에도 들어가지 않는다(M5·M6 잡힘)
- **release와의 경합**: release는 잠금 없이 자기 행만 지운다. 세는 중에 지워질 행까지 세는 쪽으로만 어긋나 더 엄격해질 뿐 한도를 넘지 않는다. 막힌 요청은 기록하지 않는다(테스트 count 30 확인)
- **`now()`**: 트랜잭션 시작 시각이다. 잠금을 기다린 만큼(밀리초) 창이 조금 넓어지는 쪽이라 안전하다
- 문서: contract 5.21의 한도·"가장 긴 대기"·남은 위험 두 줄(숫자 재사용, 비밀번호를 아는 사람의 15분 잠금), schema 인덱스·동시성 설명이 코드와 맞는다

### 변이 시험(`test_login_attempts.py`)

| 변이 | 결과 |
|---|---|
| M1 이메일 잠금 제거 | **기존 동시성 테스트는 8번 중 3번만 잡음**(S3-4) |
| M2 잠금 순서를 이메일 → IP로 통째로 바꿈 | 안 잡힘. 순서가 일관되어 결함이 아니다(동등 변이) |
| M2'' 요청마다 순서를 무작위로 섞음 | 교착 테스트가 5/5 잡음(500) |
| M3 가장 긴 대기 → 가장 짧은 대기 | 잡힘 |
| M4 한도 30 → 31 | 잡힘 |
| M5 PASSWORD에도 이메일 전체 한도 | 잡힘 |
| M6 이메일 전체 집계에 PASSWORD 행도 셈 | 잡힘 |
| M7 창 경계 `>` → `>=` | 잡힘(900초 경계 테스트) |
| M8 이메일 전체 집계의 `order by` 제거 | 안 잡힘. 위 EXPLAIN처럼 실제 계획이 bitmap scan + Sort라 정렬은 꼭 필요하다. 다만 차단 여부는 행 수로만 정해지고 `retry_after_seconds` 값만 틀어진다. 테스트에서 다른 위치 25건의 나이가 모두 같아 순서가 달라도 같은 값이 나온다. 나이를 서로 다르게 하면 잡힌다 |

### S3-4 이메일 잠금을 빼도 동시성 테스트가 대개 통과한다
- 위치: `apps/api/tests/db/test_login_attempts.py` `test_concurrent_totp_from_many_places_never_exceeds_email_limit`
- 근거: M1(이메일 잠금 제거)을 넣고 8번 돌려 3번만 실패했다. 빈 상태에서 60건을 보내 30건째 근처에서만 경합이 생기므로 창이 좁다
- 제안: 한도 직전까지(29건) 차례로 채운 뒤 위치가 다른 30건을 `threading.Barrier(30)`로 동시에 보내고, 허용 1건·기록 30건을 단언한다. 임시로 넣어 보니 원본 5/5 통과, M1 5/5 잡힘이었다(커밋하지 않고 지움). 같은 방식으로 M8을 잡으려면 `test_totp_retry_after_is_the_longest_limit`의 다른 위치 행들의 나이를 서로 다르게 한다

### 반영 조건
- 반영 보류 없음. S3-4는 테스트 보강(claude-main 판단, 이 PR에서 하기를 권함)

### 미확인
- 운영 규모의 동시 요청(여러 API 인스턴스는 같은 DB 잠금을 써서 동일할 것으로 추정)
- 웹 화면에서 이메일 전체 한도에 걸렸을 때의 문구(이번 변경은 API만, 기존 "여러 번 틀려 잠시 막았어요" 경로를 그대로 탄다고 추정)
