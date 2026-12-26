통과

# T05-F API 독립 QA · codex-review · 2026-12-26

대상은 b4bf2fcdf7d390cfd4c60b0aa8c54f54939bdb00..2b62a78519bb18fecfb3ee0da1ef74c4f4cc2941 중 API·DB와 계약이다. docs/api/contract.md §5·§5.21, TASKS T05-F, 선행 T05 S2-2·S3-5를 기준으로 판정했다. 현 듀얼 리뷰 상대 결과는 열지 않았다.

## S2 · client_ip 형식 오류가 정상 시도로 기록됨

- apps/api/app/modules/login_attempt/schemas.py:15, docs/api/contract.md:1622,1632. 계약은 문자열 IP 또는 null만 허용한다. IPvAnyAddress는 JSON 정수와 불리언도 IP로 변환한다.
- 재현. 격리 TestClient와 DB에서 유효한 내부 키와 합성 이메일로 PASSWORD 요청의 client_ip만 1, true, false로 바꿨다. 모두 200 allowed=true, attempt_id 발급. 모델에서 각각 0.0.0.1, 0.0.0.1, 0.0.0.0으로 변환됐다. 대조군 잘못된 문자열은 422, null은 200이었다. 생성된 시도는 release했다.
- 웹 서버가 잘못 보낸 값이 실제 접속 위치로 집계된다. 정상 웹 호출에 미치는 영향은 확인 필요. 관리자 권한 획득을 관찰한 것은 아니다.
- 해제 조건. IP 파싱 전 null 또는 문자열만 허용한다. 정수·불리언의 422, 응답과 로그의 원문 비노출, 기록 수 불변을 API 테스트로 확인한다. 정상 IPv4·IPv6·null과 기존 회귀를 재검증한다. 명시된 입력 계약을 충족할 때까지 보류를 권고한다.

## S3 · 시간 경계 회귀 검출 공백

- apps/api/tests/db/test_login_attempts.py:147–153. 현재 890초와 901초를 검사한다. 실제 DB에서 같은 트랜잭션의 now()에 고정해 5건 중 하나를 899.999999초 전으로 두면 대기 1초, 900초 전이면 허용됐다. 반면 비교를 정각까지 포함하도록 메모리에서만 바꿔도 이 파일 14건이 모두 통과했다. 동일 트랜잭션에서 정각 검사를 추가할 것을 권한다.
- apps/api/tests/test_security.py:259–270. 테스트가 제품의 JWKS_MAX_STALE_SECONDS를 그대로 사용한다. 모듈 로드 전에 상한을 899초로 바꿔도 test_security.py와 test_admin_me.py 88건이 통과했다. 계약값 900초를 독립적으로 고정해 검사할 것을 권한다. 실제 토큰 수명은 별도로 test_admin_auth.py:381에서 900초를 확인한다.
- 대조 실험으로 이메일·IP 한도를 4·19로 줄이자 test_sixth_attempt_is_blocked_and_not_recorded와 test_ip_limit_counts_every_email이 각각 실패했다. 모두 별도 프로세스에서만 변경했다. S3는 보류 해제의 필수 조건에서 제외한다.

## 검증 근거

- 전용 detached worktree에서 Supabase 프로젝트 이름과 포트만 격리했다(martqa07493, API 57821, DB 57822). 공유 DB를 사용하지 않았다. 요청 범위에서 트랜잭션 종료 시점은 app/db/connection.py, CI 건너뜀 판정은 .github/workflows 및 tests/conftest.py까지 대조했다.
- admin_api 묶음에 require_admin이 적용된다. 비관리자·비활성은 FORBIDDEN이 먼저이며 활성 관리자만 문자열 aal2를 요구한다. test_admin_me.py:251–268,348–359가 실제 등록 경로와 OpenAPI를 대조하고 aal1의 MFA_REQUIRED를 확인한다. 새 관리자 경로도 이 묶음에 등록해야 한다. 자동 순회에서 HEAD·OPTIONS는 제외한다.
- 목적·IP별 트랜잭션 잠금과 기록 후 커밋, 두 한도 중 긴 대기 시간의 올림, 이메일·IPv6 /64·IPv4 매핑·null 처리, 내부 키 누락·오류 및 DB 연결 실패, HMAC 저장과 422 응답을 대조했다. release는 내부 호출자가 지정한 한 건만 지우며 없는 ID도 204다. 성공 여부 판단은 웹의 책임이다. 정리는 허용 시 잠금을 얻으면 24시간 초과 행을 최대 1,000건씩 처리한다.
- 초기화는 사용자 행 잠금, 세션·인증 앱 삭제와 잔여 확인을 한 트랜잭션에서 한다. 격리 Auth의 합성 관리자에 대해 인증 앱 행을 잠시 잠그고 초기화와 정상 로그인을 겹쳤다. 두 호출이 대기한 뒤 잠금을 풀자 기존 세션 1개·앱 1개 삭제, 기존 refresh 400, 새 로그인 aal1이었다. 초기화 이후 새 로그인은 가능하다. 테스트는 중간 실패 롤백, 미등록·비관리자, 부족한 권한도 다룬다.
- S3-5 관련 발급 수명과 JWKS 상한은 900초다. 토큰 검증에는 계약 §5의 시계 오차 30초가 별도로 적용된다. 즉시 차단은 active=false가 필요하다.
- T05-F migration은 새 표·인덱스와 RLS 정책을 추가한다. app_api에는 SELECT·DELETE와 세 열 INSERT만 부여한다. 실제 권한 검사와 T04 자료의 순차 이관 후 행 수·ID·가격·카탈로그 대조가 통과했다.

## 실행 결과와 미확인 범위

- 로컬 CI_FORBID_SKIPS=1 uv --directory apps/api run --locked pytest 결과 3,162건 통과, 건너뜀 0건, 경고 17건(409.36초). git diff --check 이상 없음. 격리 스택 종료와 전용 worktree 삭제 완료.
- [해당 SHA의 GitHub api-db 로그](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/51874542159/job/160379300658)에서 CI_FORBID_SKIPS=1, 수집 3,162건 전부 통과, 건너뜀 0건, 경고 17건(348.31초)을 확인했다.
- 확인 필요. 웹 화면·프록시·IP 헤더 신뢰 설정·공개 키 번들 제외·release 호출 시점과 운영 Auth 한도 및 운영 DB 소유자 권한은 이번 판정 밖이다. S2-2의 웹 연동 완료 여부는 후속 검증이 필요하다. 원문 비노출 확인은 격리 API 응답·테스트 로그·login_attempts 표에 한정한다. 운영 인프라 로그와 모든 동시 실행 순서는 확인하지 않았다.

## 재리뷰 1

통과 — dd4c39a의 기존 S2·S3 해제 및 아래에서 확인한 화면 기능 범위에 한한다. 앞의 반영 보류 사유는 해소됐다. 미검증 보안 항목과 전체 배포 판단은 포함하지 않는다.

대상은 b4bf2fc..27aabf9f0767d1f948b6185f6771855bc045b753(PR #59)이다. 계약 §5·§5.21, TASKS T05-F, 선행 S2-2·S3-5를 적용했다. 전용 detached worktree와 martqa7dfa 로컬 스택(57821·57822·57831·57832), 합성 계정, 오프라인 의존성을 사용했다. 외부 서비스에 인증이나 제품 요청을 보내지 않았다. 다른 리뷰 결과는 참조하지 않았다.

### 이전 지적 해제

- S2 해제. apps/api/app/modules/login_attempt/schemas.py와 tests/db/test_login_attempts.py에서 IP 파싱 전 타입을 검사한다. 숫자·불리언 등 8개 입력은 422, 행 0건, 오류 상세 input 제외 및 응답·로그 원문 비노출 검사를 통과했다. IPv4·IPv6·IPv4 매핑·null은 각각 한 건 기록됐다.
- S3 두 건 해제. 같은 트랜잭션에서 899.999999초는 대기 1초, 900초는 허용이다. tests/test_security.py가 JWT 설정과 JWKS 상한을 각각 900으로 고정해 확인한다.
- 회귀 검출 확인. 별도 프로세스에서만 이전 스키마, 정각 포함 비교, JWKS 899초를 적용했다. 11건 중 예상한 7건(IP 5건·정각 1건·JWKS 1건)이 실패했다. 원본 대상의 CI_FORBID_SKIPS=1 pytest 5개 파일은 170건 모두 통과했다(test_login_attempts, test_security, test_login_attempt_api, test_admin_me, test_admin_auth). 앞선 전체 CI 결과는 이전 SHA의 기록이다.

### 화면 기능 및 회귀

- pnpm --dir apps/web test 59파일 1,119건 통과. 프로덕션 빌드 성공. git diff --check 이상 없음. .next/static 145개 파일에 합성 환경의 내부 키와 Supabase 공개 키 원문 일치 0건.
- 로컬 Chrome 390×844에서 /admin/security 진입 → 비밀번호 → 인증 앱 등록 → 보안 → 예비 앱 추가 → 로그아웃 → 재로그인 → 두 앱 중 주 앱 확인 → 보안 복귀를 실행했다. 로그인에 쓴 앱을 지운 뒤 숫자 확인으로 돌아갔고 예비 앱으로 확인해 보안에 복귀했다. 마지막 앱의 지우기 버튼은 0개였다.
- 두 탭에서 순서대로 등록을 시작했다. 앞 탭의 만료된 등록은 재시작 안내를 표시했고 다시 시작해 등록했다. 초기화 후 보안 화면을 새로 열면 로그인 종료 안내, 다시 로그인 선택 후 비밀번호 폼이 표시됐다. 상품 관리·사진 올리기 화면도 열었다.
- 위 화면의 문서 폭은 390px였다. 로그인·등록·코드 입력의 label 연결과 QR 로딩을 확인했다. 등록 키 원문은 검사 시점 URL·localStorage·sessionStorage에서 발견되지 않았다. 실물 인증 앱으로 QR을 스캔하지는 않았다.
- 기존 테스트 근거. actions.test.ts는 기록 → 비밀번호 확인 → 관리자 조회 → release 순서와 비관리자 실패 처리를 검사한다. login-attempts.test.ts는 오답 보존, 한도·장애·release 실패와 지정 헤더 처리를 다룬다. 프록시·리다이렉트·관리자 MFA 관련 기존 테스트도 통과했다. 계약상 비활성·비관리자는 비밀번호가 맞아도 기록을 유지한다.

### 확인 필요

인증·제한·프록시 우회 탐색은 수행하지 않았다. 서버 액션·업로드·이미지 바이트 전 경로의 직접 검증, 실제 파일 전송, 여러 서버 간 동시 삭제·동시 제출, 15분 갱신 경쟁, 운영 헤더·캐시·로그, 스크린리더·실기기 및 해당 SHA 원격 CI는 확인 필요하다. 삭제 직렬화는 security-actions.ts의 프로세스 내부 Promise 범위다. 이번에는 외부 실호출 금지에 따라 원격 CI를 조회하지 않았다. 임시 서버·DB·worktree 및 합성 계정 자료 정리를 마쳤다.

## 재리뷰 2

통과 — 0ef258f..8f3f3062d4f12bd51e24d0b1b42495c3a4cf0bb3의 TOTP 이메일 전체 한도와 27aabf9..0ef258f의 삭제 처리·안내 문구에서 새 S0~S3 지적 없음. 계약 §5.21의 한도와 남은 위험을 기준으로 확인했다.

- apps/api/app/modules/login_attempt/service.py:57–74,83–115. 요청당 한 트랜잭션에서 목적·IP를 먼저 잠그고 TOTP에만 이메일 잠금을 추가한다. READ COMMITTED에서 잠금 획득 후 별도 문장으로 집계한다. 새 시도끼리 역순으로 잠금을 요청하는 경로는 확인되지 않았다. 정리 잠금은 try 방식이며 release는 단일 행을 삭제하고 추가 잠금을 요청하지 않는다. 행 잠금 대기는 가능하다. release가 아직 커밋되지 않았다면 일시적으로 차단 판정이 나올 수 있다.
- tests/db/test_login_attempts.py:237–325. 60개 위치 요청(30개 작업 스레드)에서 30건 허용·30행 저장, 4개 위치와 4개 이메일의 교차 요청 160건에서 80건 허용. PASSWORD는 위치를 나눈 35건 전부 허용되고 TOTP와 분리됐다. 899.999999초의 대기 1초와 900초 정각 허용, 긴 대기 시간 선택도 통과했다. 추가로 같은 트랜잭션에서 세 한도의 잔여 시간이 각각 700·300·200초인 합성 자료에 700초를 반환했다.
- 별도 API 역할 연결에서 30건을 채우고 정리 잠금을 다른 연결에서 유지한 채 release 10건과 신규 10건을 동시에 시작했다. 신규 허용 10건, 추가 여유 0건, 최종 30행으로 종료했다. 이번 스케줄에서 교착·타임아웃은 없었다. 모든 순서를 보장하는 실험은 아니다.
- 별도 프로세스 메모리에서만 TOTP_EMAIL_LIMIT를 29로 줄였다. 순차·다위치 동시 테스트 각 1건이 실패했고 PASSWORD 대조군은 통과했다.
- 부분 인덱스 확인. 합성 60,000행을 추가해 ANALYZE 후 app_api 권한의 테스트 로그인으로 _totp_by_email의 실제 SQL에 EXPLAIN (ANALYZE, BUFFERS)을 적용했다. login_attempts_totp_email_idx Bitmap Index Scan 30행 → Bitmap Heap Scan → Sort 30행이었다. 인덱스 선택을 강제하지 않았다. 운영 분포와 이미 구버전 migration을 적용한 DB의 인덱스 유무는 확인 필요하다. 같은 migration 파일이 수정되어 이전 적용 환경에는 자동으로 추가되지 않는다.
- apps/web/src/app/admin/security-actions.ts:111–124 및 components/admin/security/app-list.tsx:60. 삭제 실패와 삭제 후 갱신 실패를 구분한다. 마지막으로 숫자를 확인한 앱을 기준으로 안내한다. security-actions.test.ts:121–135에서 갱신 정상·503·예외와 삭제 실패를 대조했다. 이번 화면 변경은 코드와 자동 테스트로 확인했고 실제 브라우저에서 갱신 장애를 재현하지 않았다.
- 격리 스택 martqabe9a(57921·57922)에서 CI_FORBID_SKIPS=1 API 관련 4파일 354건 통과, 웹 64파일 1,159건 통과. git diff --check 이상 없음. 해당 SHA 전체 원격 CI와 운영 Auth는 미확인이다. 계약에 명시된 숫자 재사용 및 계정 단위 차단 위험은 남는다. 전용 worktree와 격리 스택은 삭제했다.
