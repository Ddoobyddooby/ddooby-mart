지적 있음

T14a 독립 리뷰 · feat/T14a-extraction-recovery · 0ff049a → 57bad4e

**반영 보류**. S1 한 건. 동일 실패에 대한 중복 재시도가 추가 비용과 시도 소진을 일으킬 수 있다. 예외 승인 없음. 아래 재현 절차는 코드 경로 분석이며 직접 실행하지 않았다. 경로는 apps/api/app/modules/extraction 기준이다.

## S1 · 같은 실패에 대한 동시 재시도가 두 번 송신될 수 있음

- router.py:106-109, service.py:202-219,240-246, repository.py:56-72,95-101, docs/api/contract.md:1007, apps/api/tests/db/test_extraction_recovery_api.py:259
- 1회 사용한 FAILED timeout 시도 A에 관리자가 같은 화면에서 재시도 요청 두 개를 보낸다. 요청 2를 expire_stale 직후, begin_attempt 직전에 멈춘다. 요청 1은 B로 전이하고 모델이 즉시 429를 돌려 FAILED rate_limit으로 커밋한다. 이제 요청 2를 재개한다.
- 요청에는 어떤 실패에 대한 재시도인지 식별자가 없다. 행 잠금을 얻은 요청 2는 현재 B의 실패만 보고 2회 사용으로 판정해 C를 예약하고 호출한다. 두 요청으로 남은 두 기회를 모두 쓰며 송신 후 usage 없는 429도 비용 처리된다. 3회 총한도는 지키지만 계약의 패자 409·관문과 외부 호출 0회 보장이 깨진다. 기존 테스트는 승자가 PROCESSING에 머무는 경우만 확인한다.
- 제안. 재시도 대상 실패 시도 ID 또는 같은 실패에 대응하는 버전을 요청에 담아 잠금 안에서 current_attempt_id와 대조한다. 이미 바뀌었으면 예약 전에 409로 종료한다. 기존 ID 없는 행도 첫 전이 뒤 같은 요청을 재사용하지 못하게 한다.
- 해제 조건. 위 순서를 두 실제 서비스 요청과 지연 지점으로 고정해 빠른 429·timeout 각각에서 승자 한 건, 패자 409, 새 시도·관문·기본 호출 각 1회, 추가 예약 없음과 사용 횟수 2를 확인한다. B를 새로 읽은 뒤 명시적으로 3번째 시도를 할 수 있어야 한다. 수정 diff와 DB 회귀 결과를 재검증한다.

## S2 · 조회 상태·사용 횟수와 시도 이력이 서로 다른 시점에 읽힘

- service.py:420-450, repository.py:10-19,37-44,125-129
- GET의 get_extraction이 PROCESSING과 attempts_used=0을 읽은 뒤 다른 연결에서 mark_called를 커밋한다. 이어 attempts를 읽으면 같은 응답에 called=true 한 건과 사용 횟수 0이 공존한다. 그 사이 완료까지 되면 수집은 PROCESSING인데 최신 시도는 이미 종료된 것으로 표시된다. 품목 조회의 PENDING_REVIEW 조건은 이력 불일치를 막지 못한다.
- 제안. 수집과 시도 목록을 단일 SQL 스냅샷으로 읽거나 짧은 동일 스냅샷 트랜잭션을 사용한다. 두 SELECT 사이에 호출 표시·완료·재시도를 각각 커밋해 사용 횟수와 called 건수, 현재 상태가 함께 일치하는지 확인한다.

## S2 · 대체 모델 호출 승인과 만료 사이 경합

- service.py:129-134,309-314, repository.py:248-254, docs/api/contract.md:1026-1028
- A의 기본 응답이 구조 오류이고 10분 직전에 is_current가 참을 반환한 직후 요청을 멈춘다. 10분 초과 후 다른 요청이 A를 만료시키고 B를 시작한 다음 A를 재개한다. 기존 참 값으로 A의 대체 요청도 전송된다. 결과 저장은 차단되지만 추가 비용은 발생한다. 기존 DB 테스트 452행은 대체 판정 전에 이미 교체된 경우다.
- 제안. 외부 호출 동안 연결을 유지하지 않는 전제에서, 만료와 대체 송신 승인을 같은 수집 잠금으로 직렬화하고 시도·호출별 승인 상태를 기록한다. 만료가 먼저면 승인 0건, 승인이 먼저면 이미 진행 중인 호출로 취급할 경계와 정산을 계약에 명시한다. 승인 이후 실제 네트워크 송신까지의 간격은 DB 확인만으로 없앨 수 없다. 두 순서의 회귀 검증이 필요하다.

## P0 대조 및 검증 한계

- 늦은 성공은 lock_current 후 후보와 상태를 함께 저장하며 실패도 현재 ID와 PROCESSING을 조건으로 한다. 만료는 10분 초과만 적용한다. 관문 실패 되돌리기, 호출 횟수 3회 제한, 키 지문 비교는 서비스에서 확인했다. SQL 전이 트리거는 사유와 횟수, 키 교체는 API가 맡는다. 백필 없는 기존 행은 이전 지문이 없어 키 교체 증명은 불가능하다.
- budget.py:40-63, service.py:182-219,335-381에서 비용 올림·한도 내림, 시작 KST 월 귀속, 기본·대체 동시 예약, 월 행 잠금, RESERVED 조건 정산·해제를 확인했다. 호출 후 사용량 미상과 만료 예약은 요청서 전제로 평가했다. 전이 커밋 불명 시 모델 호출로 진행하지 않는다.
- T13 관문·store=false·로그 제한·구조와 검수 오류 분리를 대조했다. 기본·대체 모델 실행은 Connector 범위 밖이다. 관리 인증이 별도 연결을 남기는지 확인하려고 변경 범위 밖 admin/dependencies.py의 require_admin도 확인했다. migration 53-70,133-219,226-247행에서 복합 지연 FK, 전이 제약, 열별 권한과 세 표 RLS를 확인했다.
- git diff --check 통과. GitHub Actions 50738132022의 api-db·api-static·web·contract 성공을 직접 조회했다. 2210 passed·skip 0과 로컬 수치는 요청자 제공 기록이다. 로컬 테스트·DB 경합·실제 OpenAI·배포 프록시 시간은 직접 검증하지 않았다. 상대 리뷰는 읽지 않았다.

## 재리뷰 1
지적 있음

57bad4e → 73ade28. **기존 S1 반영 보류 해제**. 기존 S2 두 건도 해소됐다. 새 S2 한 건은 응답 일관성 문제로 추가 보류 없음.

### S2 · 되돌리기 응답이 직후의 새 추출 상태를 반환할 수 있음

- apps/api/app/modules/extraction/service.py:269-285,451-460, docs/api/contract.md §5.8의 revert 성공 응답.
- 관문 차단으로 FAILED인 수집 A에서 차단 원인이 해소돼 ai_ready가 될 수 있는 경우(일시적 Storage 장애 등), revert가 UPLOADED로 커밋하고 _read를 시작하기 직전에 다른 연결이 새 추출을 시작해 PROCESSING을 커밋한다. 그러면 revert는 계약의 UPLOADED·처리 열 null 대신 새 시도의 상태와 ID를 반환한다. REPEATABLE READ는 새 조회 내부만 일관되게 한다. 잘못된 전이나 중복 결제는 확인되지 않았다.
- 제안. 되돌리기 UPDATE 직후 같은 잠금 트랜잭션 안에서 _read_snapshot으로 응답을 구성한다. 별도 트랜잭션을 여는 _read를 그대로 중첩하지 않는다. 두 연결로 응답 구성 중 새 전이가 대기하는지, 응답은 UPLOADED·current_attempt_id=null이고 이후 GET만 새 시도를 보이는지 검증한다.

### 기존 지적과 해제 조건

- S1. retry·revert의 필수 attempt_id(uuid 또는 명시적 null)를 FOR UPDATE 직후 대조한다. 빠른 rate_limit·timeout 재실패 두 경우 모두 지연된 요청의 409 attempt_mismatch, 관문·모델·시도 수 불변, 패자 재개 전후 usage 행 동일, 최신 ID로 세 번째 호출 가능을 확인하는 테스트다. 대체 모델 없는 설정에서 예약 개수 상수 대신 실제 전후 행을 비교한 수정은 적절하다.
- S2 조회. REPEATABLE READ로 수집·이력·후보를 함께 읽고 called·finished·retried 중간 커밋을 검사한다.
- S2 대체 호출. 만료와 승인 모두 수집 잠금으로 직렬화한다. 만료 선행 시 미승인 대체 예약 해제, 승인 선행 시 APPROVED 유지 후 정산을 검사한다. 승인 후 송신 간격은 계약에 명시했다. called=false 만료 시 전액 해제와 월 원장 복구 테스트도 확인했다.
- git diff --check 통과. GitHub Actions 50741855365의 api-db·api-static·web·contract 성공을 직접 확인했다. 2220 passed는 요청자 보고다. 새 지적은 정적 분석이며 로컬 DB 경합 재현·실제 OpenAI 호출·상대 리뷰 열람은 하지 않았다. T16 웹 요청 연동은 범위 밖이다.

## 재리뷰 2
통과

73ade28 → ebd3b9b. 되돌리기 응답 S2 해소. 추가 지적·반영 보류 없음.

- apps/api/app/modules/extraction/service.py:274-286에서 수집 행을 잠근 트랜잭션 안에 repository.revert와 _read_snapshot이 함께 있다. 응답 데이터를 읽을 때까지 새 시도의 전이가 대기한다. 별도 읽기 트랜잭션을 중첩하지 않으며 계약 §5.8.5와 일치한다.
- apps/api/tests/db/test_extraction_recovery_api.py:1153-1184에서 다른 연결로 새 시도를 시작하고 되돌리기 응답의 UPLOADED·현재 시도·시작 시각·실패 사유 초기화와 후속 GET의 새 시도 ID를 대조한다. 0.5초 뒤 스레드 생존은 잠금 대기의 간접 지표로 연결 지연도 포함할 수 있다. 잠금 범위는 코드로 별도 확인했다.
- git diff --check 통과. GitHub Actions 50743990513의 api-db·contract·api-static·web 성공을 직접 확인했다. 2221 passed는 요청자 제공 수치다. 로컬 DB 경합 재실행과 실제 OpenAI 호출은 하지 않았다.
