지적 있음

fix/T13-cancel-guard · d6f2d4a → 3660318 · 독립 리뷰

**cancel 삭제 결함은 소스상 해소. 반영 보류 없음.** 별도 S2 한 건이다. CI 성공 여부는 병합 전 확인 필요하며 예외 승인은 없다.

## S2 · finalize가 추출 이후 상태에도 성공 응답

- apps/api/app/modules/collection/service.py:504-525, router.py:193-207, docs/api/contract.md:541,642
- PROCESSING·PENDING_REVIEW·FAILED 각각에서 관리자 POST /admin/collections/{id}/finalize를 재전송한다. CANCELLED만 거부하고 UPLOADING만 갱신한 다음 나머지는 detail을 그대로 반환하므로 FAILED 등으로도 200이 된다. 계약상 성공 상태는 UPLOADED다. 상태 변경이나 객체 삭제는 없어 이번 삭제 방지 수정의 차단 사유로 보지 않는다.
- 잠금 후 UPLOADING과 UPLOADED만 허용하고 나머지는 409 not_uploading으로 거부한다. 확정 직후 추출이 시작되면 잠금 해제 뒤 detail도 바뀔 수 있으므로 성공 응답은 같은 트랜잭션 안에서 읽는다. 6개 상태별 응답과 완료 직후 추출 경합을 검증한다.

## 삭제 경로·경합 확인

- collection/repository.py:99-107과 service.py:528-543에서 FOR UPDATE 뒤 허용 목록을 검사한다. 네 거부 상태와 미래 상태는 목록 조회·삭제 전에 종료한다. Storage 설정 누락 시 의존성에서 먼저 503이 가능하며 이때도 외부 요청은 없다.
- UPLOADING은 취소 커밋 뒤에만 삭제하고 CANCELLED는 재청소한다. 커밋 예외 시 삭제로 넘어가지 않는다. finalize와 취소는 같은 행 배타 잠금으로 직렬화된다. 추출의 조건부 UPDATE는 UPLOADED만, 가림 변경은 FOR SHARE 아래 UPLOADED만 허용하므로 어느 쪽이 선행해도 취소가 처리 중 객체를 삭제하지 않는다.
- service.py:253,289-301,411-414,474-488,632-650,693-698,738-743에서 업로드 URL·교체·검증·가림을 확인했다. 같은 VERIFIED 시도의 verify 재전송은 계약상 허용된 조회이며 새 상태에서 재검증·삭제하지 않는다. 가림은 잠금 안에서 상태를 재확인한다.
- tests/db/test_extraction_api.py:651-699의 6개 상태 및 호출 감시를 확인했다. 거부 시 객체가 존재하는 전제, 409·호출 0회·상태와 경로 보존을 검사한다. 호출 감시 범위 확인을 위해 기존 test_collection_api.py의 Faulty도 대조했다. 동시성 판단은 잠금 순서에 대한 정적 분석이다.
- git diff --check 통과. GitHub Actions 50728868332 조회 당시 진행 중. 로컬 검증은 요청자 보고이며 직접 DB·Storage 실행은 하지 않았다.

## 재리뷰 1
지적 있음

3660318 → 2f2dca3. 기존 S2 해소. collection/service.py:504-527에서 UPLOADING·UPLOADED만 허용하고 같은 행 잠금 안에서 detail을 읽는다. 계약 541·619·642행 및 6개 상태 테스트와 일치한다.

### S2 · 신규 경합 테스트가 0행 갱신을 추출 시작으로 오판

- apps/api/tests/db/test_extraction_api.py:724-752. 최초 finalize 도중에 두 번째 연결로 UPDATE를 실행한다. READ COMMITTED에서 두 번째 연결에 보이는 마지막 커밋 상태는 UPLOADING이다. WHERE status = 'UPLOADED' 조건이 거짓이라 행 잠금을 기다리지 않고 0행으로 끝날 수 있다. 이때 rowcount 확인 없이 started가 기록돼 정상 구현에서도 blocked 단언이 실패한다.
- 최초 확정은 다른 연결에서 ID만으로 SELECT ... FOR UPDATE NOWAIT를 실행해 잠금 보유를 확인한다. 실제 조건부 UPDATE 대기는 이미 UPLOADED로 커밋한 수집의 멱등 finalize에서 검증한다. 미차단 경로는 rowcount 0과 1을 구분한다.
- git diff --check 통과. GitHub Actions 50729488653 조회 당시 진행 중이며 DB 미실행으로 실패 예측은 정적 판단이다. 제품 코드에 별도 반영 보류 없음. 경합 테스트 수정 및 CI 성공 확인 전 병합 판단은 유보한다.

## 재리뷰 2
통과

2f2dca3 → a0c8d03. 경합 테스트 S2 해소, 추가 지적 및 반영 보류 없음.

- tests/db/test_extraction_api.py:725-777에서 최초 확정은 ID만으로 FOR UPDATE NOWAIT를 실행한다. 멱등 요청은 이미 확정한 행에 조건부 UPDATE를 실행한다. 초기 상태 확인을 위해 test_redaction_api.py의 ready가 finalize 완료 후 반환하는 것까지 대조했다.
- 두 경우 모두 응답 상세 조회 시점에 별도 연결의 LockNotAvailable만 blocked로 기록한다. 실행된 쿼리는 ran:0과 ran:1로 구분하므로 0행을 성공 전이로 오판하지 않는다. 멱등 요청은 응답과 후속 조회 모두 UPLOADED인지 검사한다.
- git diff --check 통과. 정적 재검토이며 DB 테스트와 구버전 대조 실행은 하지 않았다. GitHub Actions 50730046896은 조회 당시 진행 중으로 병합 전 최종 확인은 요청대로 claude-main이 맡는다.
