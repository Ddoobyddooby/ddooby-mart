지적 있음

## T14b 독립 듀얼 리뷰 · codex-review

2026-12-21 · cbea4ef..f3c3cdea61979e64564fda1f6710e154fa935049 변경 14파일. **반영 보류**. P0 나이 불명 객체 보호와 삭제 확인 전 완료 기록 금지가 장애 주입에서 깨졌다. 실제 Supabase의 비정상 응답 발생 여부는 확인 필요. 예외 승인 없음. 상대 결과 미열람.

### S2-1 · 수정 시각 해석 실패 시 오래된 생성일로 삭제 허용

apps/api/app/modules/collection/storage.py:98–112, cleanup.py:280–295. 비취소 미참조 경로에 created_at=48시간 전, updated_at="bad"를 넣어 _changed_at → _deletable을 실행하면 True다. 시간대 없는 값도 None이 되어 생성일만 남는다. 같은 객체에서 updated_at이 현재 시각이면 False다. 마지막 변경 시각을 확정하지 못한 객체를 24시간 초과로 분류한다. DB 보호 경로는 이 분기에 도달하지 않는다.

updated_at이 주어졌으나 잘못된 경우 나이 불명으로 보류하고 누락·null의 대체 조건을 계약에 명시한다. 파싱 실패·시간대 누락·최근 수정·정각·초과를 목록 대역으로 검증한다. 취소 수집의 나이 무관 규칙은 유지한다.

### S2-2 · 비정상 삭제 응답을 성공으로 처리해 잘못된 410·과대 집계 가능

apps/api/app/modules/collection/storage.py:314–331, cleanup.py:198–220, service.py:611–612. 기한 도래 전단지 원본 orig와 보기용 disp에 HTTP 대역이 200과 [{"name":"orig"},{"error":"failure"}]를 반환하도록 했다. 실제 SupabaseStorage.remove와 _retain_chunk 실행 결과 deleted_objects=1, failed_objects=0, UPDATE 인자 o=True·d=True였다. disp 삭제를 확인할 수 없는데도 기록되면 이후 content가 410이 되고 보관 재시도에서 빠진다. orig 항목을 세 번 반복한 응답은 대상 두 개에 삭제 수 3이었다.

정상 빈 배열이나 이미 없던 경로가 빠진 정상 응답은 그대로 허용한다. 각 항목이 요청한 이름을 가진 정상 객체인지, 중복·오류 항목이 없는지 확인한다. 비정상 응답은 StorageUnavailable로 처리해 해당 배치를 미기록하고 정상 재시도 때 수렴하는지 테스트한다.

### S3-1 · 불완전한 목록을 마지막 페이지로 간주

apps/api/app/modules/collection/storage.py:291–299, cleanup.py:316–317. HTTP 200에 objects=[], nextCursor="abc", hasNext="true"를 주면 한 페이지 뒤 has_more=False다. bool 이외의 값과 모순되는 커서 조합은 목록 실패로 분류하고 has_more=True로 재시도를 알리도록 권한다.

## 해제 조건

S2 두 건의 비정상 응답을 안전하게 처리하고 위 회귀 및 정상 재실행을 재검증하면 이 보류를 해제한다. S3은 별도 권고다.

## 직접 확인

- git archive 격리본. SPEC 3·6, PLAN 3·5, TASKS T14, contract 5.5~5.6·5.9, schema 및 T14-test-plan P0/P1 대조. 권한·전이·잠금 확인을 위해 관리자 라우터, extraction.service.expire_stale, 기존 migration과 verify 흐름까지 확인했다.
- 네트워크 없는 일회용 PostgreSQL 17, auth.users·storage.buckets 대역, migration 9개 적용. app_api로 동일 트랜잭션 기준 24시간 ±1초와 정각 세 수집 중 초과 한 건만 CANCELLED·expired·취소자 null, released_at 한 건. 기한 정각 수집 FOR SHARE·이미지 FOR UPDATE와 원본·보기용 삭제 시각 UPDATE 성공. 합성 SQL 검증이며 실제 객체 삭제 없음.
- verify만 먼저 끝나도 UPLOADING이면 만료 가능하다. finalize가 먼저 UPLOADED로 확정하면 조건부 UPDATE에서 제외된다. 경합은 코드와 테스트로 검토했다. 목록 뒤 재조회 및 새 UUID 사용, PENDING의 현재 시도 display 보호 확인. 상태 대역에서 PROCESSING·PENDING_REVIEW·FAILED 현재 세 경로 삭제 대상 0, CANCELLED는 세 경로 모두 대상. 기한 도래 시 RECEIPT는 원본·보기용만, FLYER·PRICE_TAG는 세 변형 모두 대상.
- 고아 대역 501개를 한도 500에서 실행해 삭제 500/1/0, has_more 참/거짓/거짓, 배치 최대 100. 첫 100개 실패 주입 시 삭제 400·실패 100·잔여 101·has_more 참. 선두 500개가 계속 실패하면 뒤 대상 진행은 장애 해소에 의존한다.
- TestClient 및 인증·DB·Storage 대역으로 미인증 401·일반 사용자 403에서 청소 의존성 호출 0, 관리자 200. 같은 이미지의 삭제 기록 원본 410 GONE, 누락 display 404, 가린 본 미생성 409 확인.
- 기존 OpenAPI 스키마 전부 동일. cleanup POST 추가, 기존 경로 변경은 content 410 추가뿐이다. 생성 TS 추가 129줄·삭제 0줄. 기존 성공 응답 형태 변경 없음. 새 410 분기와 DB 열 의존성이 있어 migration을 API보다 먼저 적용해야 한다.
- apps/api에서 python -B -m pytest -q -p no:cacheprovider tests/test_{collection*,admin_me,openapi,export_openapi}.py 결과 114 passed.

## 미확인

실제 Storage·Auth, 배포 지연·대량 목록 성능, 두 연결 경합, 신규 tests/db 통합 및 전체 API·CI는 직접 실행하지 않았다. 변경 전 2221건은 PM 전달값이다. 공유 DB·원격·제품 코드 변경 없음.

## 재리뷰 1

통과 · f3c3cde → 87671f5f78a0a181d17ac928bfcdb36472fbafef 변경 4파일. **codex-review 반영 보류 해제**. S2 두 건의 해제 조건 충족, S3도 해소. 수정 범위에서 새 회귀 없음. 예외 승인 없음. 상대 결과 미열람, 듀얼 최종 판정은 PM 별도 확인.

- S2-1 해소. storage.py:108–125. 생성 48시간 전·updated_at="bad"의 삭제 판정이 구버전 True에서 False로 바뀌었다. 변경 시각의 시간대 누락·숫자·최근·정각은 보류, 24시간+1μs는 허용, 누락·null은 생성일 기준, 취소는 나이 무관이라는 계약과 자동 테스트가 일치한다.
- S2-2 해소. storage.py:128–149,351–373. 두 버전에서 같은 HTTP·DB 대역으로 remove → _retain_chunk를 실행했다. 오류 혼합과 동일 이름 3회 응답은 각각 기존 삭제 1·3건 및 UPDATE 각 1회에서 모두 삭제 0·실패 2·UPDATE 0회로 바뀌었다. 정상 재시도에서 남은 disp만 반환하거나 빈 배열이면 각각 삭제 1·0, 실패 0, UPDATE 각 1회다. 이미 없는 경로를 중복 집계하지 않는다.
- S3-1 해소. storage.py:328–348. 문자열 hasNext="true"·nextCursor="abc"·빈 목록을 _sweep에 넣으면 기존 has_more=False가 True로 바뀐다. 정상 빈 끝 페이지·다중 페이지와 모순·직전 커서 반복 회귀도 통과했다.
- 두 git archive에서 같은 신규 test_storage_cleanup_shapes.py를 실행했다. 구버전 20 failed, 15 passed. 수정본은 test_collection_storage_stream.py까지 합쳐 45 passed(신규 35 포함). python -B -m pytest -p no:cacheprovider 사용. 보관 기한 잠금 코드는 변경 없고, 기한 연장·null 재판정 및 비정상 삭제 후 410 전환·목록 호환 DB 테스트 추가와 계약 변경을 소스로 확인했다.
- 신규 DB 통합·실제 Storage·잠금 지연·변이 실행·전체 API는 직접 실행하지 않았다. 구버전 21 실패, 변이 2 실패, 수정 후 대상 67·전체 2288 통과는 구현 보고다. 직접 실행한 구버전 20 실패는 단위 파일에 한정된다.
