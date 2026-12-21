지적 있음

T13 독립 리뷰 · feat/T13-ai-extraction · c0430cf → 7040a38

**반영 보류**. S1 한 건이 해결될 때까지 보류한다. 예외 승인 없음. 아래는 소스와 테스트 대조 결과이며 재현 절차는 미실행이다. 경로 기준은 apps/api/app/modules/extraction이다.

## S1 · 저장한 후보를 POST와 GET 모두 반환하지 못함

output.py:83-93, repository.py:58, service.py:94-99, schemas.py:48, router.py:87-99, apps/api/app/core/money.py:62-70,98-99

- 정상 Mock 응답에서 한 품목의 quantity만 JSON 숫자 1e-40으로 바꾼다. 유한하고 절댓값이 10^12 미만이라 구조 검증을 통과한다. Decimal('1e-40')은 자릿수 제한 없는 numeric에 저장되고 PENDING_REVIEW 전이가 먼저 커밋된다.
- 이후 DecimalStr은 고정 소수 표기 42자(0.과 소수 40자리)를 40자 제한으로 거부한다. POST 응답 검증이 실패하고 GET도 같은 행 때문에 전체 결과를 반환할 수 없다. 재전달은 409이고 T13에는 후보 수정 경로가 없다. 정상 형제 품목까지 검수할 수 없다.
- 제안 및 해제 조건. 저장 전 응답과 같은 길이 검사를 적용하고 표현 불가 값은 구조 오류로 처리하도록 계약에 명시하거나 후보 전용 응답 형식을 확장한다. 임의 반올림은 피한다. 1e-38(40자), 1e-39(41자), 1e-40, 음수와 정상 품목 혼합을 Mock + DB로 검증한다. POST·후속 GET 모두 정상 응답하고 읽을 수 없는 후보가 커밋되지 않음을 확인한 뒤 독립 재검증한다.

## S2 · 동시 조회에서 처리 상태와 완료 후보가 혼재

router.py:98-99, service.py:177-194, repository.py:23-30

- 연결 A의 GET이 PROCESSING을 읽은 직후 멈춘다. 연결 B가 후보 삽입과 PENDING_REVIEW를 함께 커밋한 뒤 A의 두 번째 SELECT를 진행한다. AutocommitDB의 두 조회가 다른 시점을 보므로 status=PROCESSING, document=null과 완료 품목이 함께 반환된다. 저장 트랜잭션 자체는 원자적이다.
- T13에서는 첫 상태가 PENDING_REVIEW일 때만 후보를 조회하고 나머지는 빈 배열로 반환하거나 단일 SQL 스냅샷으로 읽는다. 두 연결 사이에 동기화 지점을 두고 완료 전후 응답이 섞이지 않는지 검증한다.

## S2 · 계약 밖 날짜 형식에 검수 오류 누락

review.py:101-126, docs/api/contract.md §5.7.3~4

- promotion_start에 20261221, observed_at에 2026-12-21X12:30을 넣으면 fromisoformat이 허용하는 형식이어서 invalid_format이 빠진다. 계약은 행사일 YYYY-MM-DD, 관측일은 날짜 또는 T로 연결한 시·분이다.
- 원문은 보존하고 형식 일치와 실제 달력 유효성을 모두 검사한다. 축약일·임의 구분자·윤일을 단위 테스트하고 초 허용 여부도 계약과 통일한다.

## P0 대조와 검증 한계

- service.py:118-173과 repository.py:33-40에서 조건부 전이 트랜잭션 종료 후 PROCESSING만 관문에 전달한다. 차단 사유를 그대로 기록한다. provider.py:157-184에서 두 모델 모두 관문 바이트만 사용하고 store=false를 지정한다.
- 20261221090000_t13_extraction.sql:10-42,98-137,146-215,265-309에서 기존 상태의 새 열 null 호환, 전이 제한, 가림 변경 시 FOR SHARE 재확인, 후보 INSERT 제한·RLS·열 권한과 기존 가격의 nullable FK를 확인했다. 실제 migration 적용은 미확인이다.
- output.py:138-155, review.py:32-98, service.py:63-108에서 null과 0원 분리, 정상가 역전·유형별 조건 검수, 구조 오류만 최대 한 번 대체, 빈 품목 실패, 저장 오류 롤백 경로를 확인했다. provider.py:187-270에서 단일 HTTP 호출과 장애 분류, 키·원문을 직접 출력하지 않는 로그를 확인했다. 실제 로그 수집 환경은 미확인이다.
- test_extraction_api.py와 두 단위 테스트에서 관문 차단·가림 경합·중복 시작·저장 롤백·장애·로그 검사를 확인했다. 전이 COMMIT 결과 불명 시 관문과 외부 호출 모두 0회인지 직접 주입하는 회귀 테스트도 권고한다. TASKS의 기본 Mock 문구는 요청서에서 확정한 disabled 및 계약 §5.7.2와 동기화가 필요하다.
- 응답 길이와 조회 일관성을 확인하려고 변경 범위 밖 core/money.py와 db/connection.py를 추가로 읽었다. CI·로컬 성공 수치는 요청자 제공 기록이다. 이번 검토에서는 테스트·DB·실제 OpenAI·화면·원격 CI를 직접 실행하거나 확인하지 않았다. 상대 리뷰는 열람하지 않았다.

## 재리뷰 1
통과

7040a38 → 0b70ae6 · codex-main 반영 보류 해제. 기존 S1 한 건과 S2 두 건 해소. 듀얼 리뷰 최종 반영은 양쪽 판정에 따른다.

- S1 수량. output.py에서 저장과 같은 Decimal(repr(value))에 응답의 plain_length와 MAX_LENGTH를 적용한다. 40자 초과 시 저장 전 구조 오류로 분류한다. 1e-38 허용, 1e-39·1e-40·-1e-38 거부와 혼합 품목 대체 성공 시 POST·GET 200, 두 모델 실패 시 후보 0건과 GET 200을 테스트에서 확인했다.
- S2 조회. service.get은 최초 상태가 PENDING_REVIEW일 때만 후보를 읽는다. 첫 SELECT 직후 별도 연결이 완료를 커밋하는 DB 테스트가 이전 상태와 새 후보의 혼재를 검사한다. T13의 종료 상태 전제에서 유효하다.
- S2 날짜. review.py에서 ASCII 형식과 달력 유효성을 순차 검사한다. 축약일·임의 구분자·초·오프셋·윤일 경계를 단위 테스트와 계약 §5.7.3~4에 대조했다.
- 전이 결과 불명 테스트는 별도 연결 커밋 후 OperationalError로 503 및 관문·모델 0회를 검사한다. 실제 COMMIT 연결 단절은 모의했다. 결과 저장 중 40001·40P01 처리와 상태 메모가 문서에 반영됐다. 가림 해제 경합 후 FAILED 복구는 §5.7.6의 T14 이관 사항으로 남는다.
- git diff --check 통과. GitHub Actions 50720437900의 api-db·api-static·web·contract 성공을 직접 조회했다. 2069 passed·skip 0은 요청자 제공 수치다. 로컬 재실행·실제 OpenAI 호출·상대 재리뷰 열람은 하지 않았다.
