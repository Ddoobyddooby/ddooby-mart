지적 있음 (S3 2건, 반영 보류 없음)

# T14b 듀얼 리뷰 (claude-review) · 2026-12-21

- **대상과 유형**
  - 대상: `feat/T14b-storage-cleanup` `f3c3cde`, 기준 `cbea4ef` (`git diff cbea4ef..f3c3cde`, 14파일).
  - 유형: 듀얼 독립 리뷰(WORKFLOW 8.8, PM codex-main). codex-review 결과는 읽지 않고 작성했다.
- **읽은 것**
  - 코드: migration `20261223090000`, `cleanup.py`, `storage.py`(`list_objects`·`remove`), `service.content`, router·schemas·errors.
  - 문서: 계약 5.5·5.6.6·5.9, 스키마 5.5, `.codex-out/T14-test-plan.md` T14b P0·P1, SPEC 6절(수집 이미지 보관), TASKS T14 결정.
- **실행 환경**
  - 전용 detached worktree(`f3c3cde`)에서 돌렸다.
  - DB·Storage는 **전용 격리 Supabase 스택**(`ddooby-mart-t14b-cr`, 포트 563xx, DB·auth·rest·storage·kong만)이다. 공유 DB와 다른 탭의 격리 스택은 건드리지 않았다.
  - 코드 변경·커밋·push·원격 변경·실호출은 없다.

## 판정

**반영 보류 없음.** S0~S2는 없고 S3가 2건이다. 데이터 손상·권한 문제는 찾지 못했다.

## 직접 검증

| 항목 | 결과 |
|---|---|
| API 전체(격리 스택, `CI_FORBID_SKIPS=1`) | **2249 passed**, skip 0. 변경 전 2221보다 28건 많고, 이는 새 테스트 파일의 테스트 수와 같다 |
| `test_storage_cleanup_api.py` | 28 passed |
| ruff check·format, pyright | 통과, 0 errors |
| OpenAPI 스냅숏 | `export_openapi` 재생성본과 커밋된 `openapi.json`이 바이트 단위로 같다 |
| 탐침 5건(아래) | 결과는 각 항목에 적었다 |
| 변이 11건 | 10건은 기존 테스트가 잡았다. 1건(M2)은 잡지 못했다 → S3-2 |

변이 결과:

| 변이 | 잡은 테스트 |
|---|---|
| 지우기 직전 재판정 제거 | `test_replace_committed_after_listing_is_not_deleted` |
| 고아 나이 비교 `>` → `>=` | `test_orphans_older_than_24_hours_go_current_paths_stay` |
| 업로드 만료 비교 `>` → `>=` | `test_upload_expiry_is_strictly_after_24_hours` |
| 보관 기한 비교 `<=` → `<` | `test_retention_deadline_boundary_and_variants` |
| PENDING 현재 시도 보기용 보호 제거 | `test_young_orphans_and_pending_display_are_kept` |
| content 410 제거 | 3건 |
| 취소된 수집의 나이 무관 삭제 제거 | 3건 |
| 영수증 가린 본도 삭제 | `test_retention_deadline_boundary_and_variants` |
| 목록 실패 때 `has_more` 제거 | `test_list_failure_is_partial_not_guessing` |
| 삭제 실패해도 기록 | `test_retention_storage_failure_records_nothing` |
| **M2: `_retain_chunk` 잠금 안에서 `_DUE` 재판정 제거** | **없음(28 passed)** |

## 중점 항목 확인

| # | 항목 | 결과 |
|---|---|---|
| ① | 만료 | 확인했다. `UPLOADING` 24시간 초과만 만료하며 1초 전·정각은 유지되고 +1µs부터 만료된다. 조건부 UPDATE와 READ COMMITTED 재평가로 verify(수집 `FOR SHARE`, Storage 업로드는 트랜잭션 밖)·finalize(`FOR UPDATE`)와 줄을 선다. `cancel_reason='expired'`이고 `cancelled_by`는 null이다. 해시 해제는 기존 취소 트리거가 한 번만 한다. `expire_stale(conn, None)`도 부른다 |
| ② | 취소·고아 보호 | 확인했다. 지우기 직전 재판정 덕분에 보호 경로와 실제 삭제 요청은 겹치지 않는다(변이로 확인).<br>보호 경로: 현재 원본, VERIFIED 보기용, PENDING 현재 시도 보기용, 현재 가린 본이다. 단, 보관 기한 삭제가 기록된 변형은 보호하지 않는다.<br>취소된 수집은 세 prefix를 나이와 무관하게 지운다. 그 밖의 객체는 `max(created_at, updated_at)` 기준 24시간 초과일 때만 지우고, 시각을 모르면 보류한다.<br>경로를 새로 쓸 때는 모두 새 uuid라 미참조 경로가 다시 현재가 되는 실제 경로는 없다. 테스트는 SQL로 이를 흉내 냈다 |
| ③ | 보관 기한·변형별 410/404 | 확인했다. 기한 1µs 전에는 지우지 않고 정각부터 지운다. 기한이 null이면 보호한다.<br>영수증은 현재 가린 본만 남고, 가린 본이 없던 영수증은 0개가 된다. 전단지는 가린 본까지 지운다.<br>삭제가 확인된 변형만 410 `GONE retention_deleted`다. 기록 전 누락은 404, Storage 장애는 기록하지 않아 200이다. 행·sha256·미해제 상태는 그대로다.<br>content 판정 순서는 이미지 없음·취소 404 → 미검증 409 → 410이다. 관리자 경로라 401·403은 `test_admin_me`의 관리자 경로 전수 테스트가 덮는다(인증 의존성이 먼저 돌고, 정리 Storage 의존성은 I/O가 없다) |
| ④ | 500 한도·재개·부분 실패·멱등성 | 확인했다. 보관 단계가 이미지 단위로 예산을 먼저 쓰고 남은 예산을 목록 청소가 쓴다. 한도에 걸리거나 목록이 불완전하면 `has_more`다. 삭제 수는 Storage 응답의 실제로 지운 목록으로 세므로 재실행·동시 실행에서 이중 집계가 없다.<br>탐침 P3: 한도 2, 보관 기한 대상 2개, 다른 수집 고아 1개 → 1차 2개 삭제·`has_more`, 2차 1개 삭제·false.<br>탐침 P1a: 보관 단계 동시 실행 두 건(A가 삭제 중 1초 지연) → B는 A 커밋 뒤 EPQ 재평가로 대상에서 빠지고, 합계 2·기록 1회다 |
| ⑤ | migration·권한 | 확인했다. CHECK는 취소 시 취소자와 사유 중 정확히 하나를 요구하고, 기존 행은 모두 `cancelled_by`가 있어 만족한다.<br>`collections_cancellation_fixed`는 `UPLOADING→CANCELLED`에서만 취소 기록을 허용한다. 삭제 기록은 null에서 값으로 한 번만, VERIFIED에서만, 기한 도달 뒤(수집 `FOR SHARE`)에만 쓸 수 있다. 영수증 가린 본 기록은 막힌다.<br>`app_api`에는 열 단위 UPDATE만 더했다. 새·바뀐 함수는 `revoke all from public`이고 `search_path=''`다 |
| ⑥ | 로그·응답 | 개수만 남는다. Storage 실패 로그는 동작·HTTP status·예외 종류뿐이고 경로·서명은 없다 |
| ⑦ | breaking | **non-breaking**(계약 7.1)이다. 엔드포인트 추가, content 응답에 410 추가(5.5.6에 "T14가 410 등으로 바꿀 수 있다"로 예고됨), 노출되지 않는 DB 열 추가뿐이다. 응답 필드 삭제·타입 변경은 없고 `cancelled_by`는 원래 응답에 없다 |

## 지적

### S3-1 보관 기한 단계가 Storage 삭제 동안 행 잠금을 쥐어, Storage가 5초 넘게 응답하지 않으면 경쟁하는 요청이 statement_timeout 503이 된다. 계약의 "서로 잠그지 않는다"와 다르다

- **위치**
  - `apps/api/app/modules/collection/cleanup.py:185-199`: 트랜잭션 안에서 수집 `FOR SHARE`·이미지 `FOR UPDATE`를 건 채 `storage.remove`를 부른다. Storage 읽기 제한은 20초다.
  - `app/db/connection.py:29`: `STATEMENT_TIMEOUT_MS = 5000`.
  - `docs/api/contract.md:1091`.
- **재현**(탐침, 격리 스택)
  - P1b: 실행 A의 보관 삭제가 6초 걸리게 하고, 실행 B를 API와 같은 `statement_timeout=5000` 연결로 돌렸다. B는 `_retain_chunk`의 `FOR UPDATE` 조회(`cleanup.py:187`)에서 `QueryCanceled`로 끝난다. API 경로에서는 503 `DATABASE_UNAVAILABLE`이다. A는 정상 완료(2개 삭제·기록)했다.
  - P1c: 같은 조건에서 수집 행 UPDATE(T16·T17 예정인 기한 연장을 흉내)가 5.02초 기다린 뒤 `QueryCanceled`로 끝났다.
- **영향**
  - 데이터 손상은 없다. 재실행하면 수렴한다.
  - 다만 계약 5.9.1의 "동시 실행 두 건: 서로 잠그지 않는다 … 같은 최종 상태로 수렴"은 Storage가 빠를 때만 맞다.
  - 앞으로 생길 기한 연장·상태 전이 요청이 정리 실행과 겹치면 최대 Storage 삭제 시간만큼 막히고, 5초를 넘으면 실패한다.
- **제안**(택1 또는 조합)
  - (a) `_retain_chunk` 조회를 `for share of c for update of ci skip locked`로 바꾼다. 다른 실행이 쥔 행은 건너뛰고 다음 실행에 맡긴다. 건너뛴 행이 있으면 `has_more`로 본다.
  - (b) 최소한 계약 문장을 바로잡는다. 보관 단계는 이미지 행을 잠근 채 Storage를 부르며, Storage가 느리면 동시 실행이나 수집 행 쓰기가 503이 될 수 있고 재실행하면 수렴한다고 적는다. 그리고 R01·T16 인계 표에 넣는다.
  - 잠근 채 삭제하는 설계 자체는 기한 연장 경합을 막는 데 필요하므로 유지를 권한다.
- **보류**: 아니다. 해제 조건은 따로 없고, 반영 여부는 PM이 판단한다.

### S3-2 잠금 안 보관 기한 재판정(`_DUE`)을 지켜 주는 테스트가 없다 (변이 M2 생존)

- **위치**
  - `cleanup.py:187-193`: `where ci.id = any(%(ids)s) and {_DUE} … for share of c for update of ci`.
  - 대응 테스트가 없다.
- **재현**: 이 조건을 `ci.id = any(%(ids)s)`로 바꿔도 `test_storage_cleanup_api.py` 28건이 모두 통과한다.
- **영향**
  - `_due_paths`가 이미 기록된 변형을 거르므로, 동시 실행에서는 이 조건이 없어도 이중 삭제가 나지 않는다(P1a).
  - 이 조건이 유일하게 지키는 것은 대상 선정(잠금 없음)과 잠금 사이에 기한이 늦춰지거나 지워진 경우다.
  - 조건이 빠지면 객체가 먼저 지워진다. 이어서 트리거가 기록을 거부해 롤백되고, 기한은 미래인데 객체가 없는 상태(404)가 영구히 남는다.
  - 지금은 기한을 쓰는 경로가 없어(T16·T17) 실제 영향은 없다. 하지만 회귀가 나도 테스트가 알아채지 못한다.
- **제안**: 테스트 1건을 추가한다. `_retain_chunk`를 감싸 원래 함수를 부르기 직전에 SQL로 `originals_delete_after`를 미래로 옮긴다. 기대 결과는 삭제 0·기록 없음·content 200이다. `originals_delete_after = null`도 같은 방식으로 확인한다.
- **보류**: 아니다.

## 참고 (지적 아님)

1. **T16·T17 인계: 기한이 붙은 뒤의 가린 본 변경**
   - 지금 DB는 `UPLOADED` 수집에 `originals_delete_after`가 붙는 것을 막지 않는다. 가린 본 변경 규칙도 `*_deleted_at`을 보지 않는다.
   - 탐침 P2(전단지, 기한을 `UPLOADED`에 fixture로 넣음): 보관 삭제가 3개를 기록한다. 그 뒤 가림 해제 DELETE는 200이고, 결과는 `redaction_path` null + `redaction_deleted_at` 있음이다. 이후 content `redacted`는 409 `not_redacted`가 아니라 410이고, 다시 가리기 PUT은 503 `STORAGE_UNAVAILABLE`(보기용 없음)이다.
   - 영수증이라면 가림 해제가 남은 유일한 가린 본을 지운다.
   - T16·T17이 기한을 "가린 본 변경이 막힌 상태"에서만 쓰거나, 트리거에서 삭제 기록이 있으면 가린 본 변경을 거부하도록 정하기를 권한다.
   - 기한을 기록 뒤 늦추거나 지워도 410 기록이 남는 점도 함께 정한다.
2. **보관 삭제 뒤 다른 경로의 응답**: 보기용이 지워진 이미지에 가리기를 시도하면 503, AI 입력 로드도 객체 없음 계열 오류가 된다. 현재는 검수 뒤 상태라 도달하지 않는다. T16 화면에서 410과 같은 안내가 필요한지 함께 보면 된다.
3. **만료 쿼리 모양(nit)**: `%(now)s - created_at > %(age)s`(`cleanup.py:112`)는 `created_at`에 대해 범위 조건이 아니라, `collections_uploading_created_idx`는 부분 인덱스(`status='UPLOADING'`) 걸러내기로만 쓰인다. `created_at < %(now)s - %(age)s`로 쓰면 인덱스 범위 조건이 된다. `UPLOADING` 행은 적어 실제 영향은 작다.
4. **운영 전 확인**(계약 5.9.4와 같음): 호스팅 Storage의 list-v2 `name`(전체 경로)·`created_at`과 일괄 삭제 응답 모양을 다시 확인해야 한다(R01). 정리 실행은 운영에서 범위 없이 세 prefix 전체를 보므로, 버킷을 다른 환경(스테이징 DB 등)과 같이 쓰면 그쪽 객체가 24시간 뒤 미참조로 지워진다. 배포 때 버킷·DB를 1:1로 두는지 확인이 필요하다.
5. 테스트 범위 메모(보강 권고 아님): 목록 뒤 커밋은 교체만 테스트하지만 재판정이 범용이라 verify·가리기·해제도 같은 경로로 막힌다(변이 M1로 확인). 재업로드 `duplicate_image`는 행·`sha256`·`released_at` 유지로 간접 확인한다.

## 미확인

- `packages/api-client/src/schema.ts` 재생성 일치: node 의존성을 설치하지 않았다. OpenAPI 스냅숏 일치만 확인했고 나머지는 CI `contract` 잡에 맡긴다.
- 웹 `pnpm check`: 변경 파일에 웹 코드가 없다.
- 호스팅 Storage 동작, 대량 객체(수천) 시간·메모리, 배포 프록시 제한(R01).

## 흔적

- 격리 스택 `ddooby-mart-t14b-cr`은 종료하며 데이터 볼륨까지 지웠다.
- 임시 worktree·복제본·탐침 파일도 삭제했다.
- 공유 DB(54322)와 다른 탭의 격리 스택(`ddooby-mart-t14b`)에는 연결하지 않았다.

## 재리뷰 1

통과 — S3-1·S3-2 해제, 새 지적 없음, 반영 보류 없음(처음부터 없었다)

- 대상: `f3c3cde..87671f5` (`fix(T14b): 비정상 Storage 응답에서 보류·실패 처리`), 4파일
  - `storage.py`, `tests/db/test_storage_cleanup_api.py`, `tests/test_storage_cleanup_shapes.py`, `docs/api/contract.md`
- 범위: 내 지적 2건이 고쳐졌는지와, 이번 수정이 회귀를 만들었는지만 봤다.
  - codex 지적(S2-1·S2-2·S3-1)에 대한 수정은 회귀 여부만 확인했다. 그 지적 자체가 맞는지는 판단하지 않았다.
  - 상대 리뷰 결과(`.codex-out/T14b-review.md`)는 열지 않았다.

### 직접 검증

검증 환경은 `87671f5` 기준 detached worktree와 새 격리 Supabase 스택(`ddooby-mart-t14b-cr`, 563xx 포트)이다. 마이그레이션은 전부 처음부터 적용했다.

- 전체 API 테스트(`CI_FORBID_SKIPS=1`): **2288 passed**, 건너뜀 0. 구현 보고와 같다.
- ruff check, ruff format --check, pyright 모두 오류 0.
- `openapi.json`과 `packages/` 변경 없음: `git diff f3c3cde 87671f5` 결과가 비었다. API 모양이 바뀌지 않아 breaking도 아니다.
- **변이 M2 재실행**: 잠금 안의 `_DUE` 조건을 `%(now)s is not null`로 바꿔 돌렸다.
  - 처음 리뷰 때는 28개 모두 통과해 아무 테스트도 잡지 못했다.
  - 이번에는 **2 failed / 30 passed**다. 실패한 것은 `test_retention_rechecks_deadline_under_lock[future]`와 `[null]`이다.

### S3-1 (보관 단계가 행 잠금을 쥔 채 Storage를 호출) → 해제

- 내가 낸 제안 중 (b) 계약 정정을 택했다.
- 계약 5.9.1의 "서로 잠그지 않는다"는 "전용 실행 잠금(advisory lock 등)은 없다"로 바뀌었다.
- 같은 절에 새 항목이 생겼다.
  - 보관 단계는 수집 `FOR SHARE`와 이미지 `FOR UPDATE`를 쥔 채 Storage를 부른다는 사실과 그 의도를 밝혔다.
  - 대가도 적었다. Storage 읽기 제한(20초)과 DB `statement_timeout`(5초) 차이 때문에 경합한 요청이 503 `DATABASE_UNAVAILABLE`이 될 수 있다.
  - 데이터는 바뀌지 않고, 다시 부르면 수렴한다고 적었다.
  - 위 내용은 처음 리뷰의 P1b·P1c 재현 결과와 일치한다.
- 5.9.4 인계 표에 두 줄이 늘었다.
  - R01: Storage 지연 측정, 503 빈도 확인, 필요하면 `skip locked` 또는 advisory lock 도입.
  - T16·T17: 수집 행을 쓰는 새 경로가 이 잠금과 겹칠 때의 처리, 삭제 기록 뒤 가린 본 변경을 막을지. 처음 리뷰의 참고 1·2를 반영했다.
- 해제 조건이던 "계약 정정 + 인계 등록"을 충족했다. 코드는 바뀌지 않았으므로 처음 리뷰의 동작 관찰이 그대로 유효하다.
- nit(수정 불필요): 계약의 "실제로 겹치는 요청은 정리 실행끼리뿐"은 보수적인 표현이다.
  - 지금은 기한을 기록하는 경로가 없다. 따라서 보관 대상 자체가 없고, 정리 실행끼리도 이 잠금에서 겹치지 않는다.

### S3-2 (잠금 안 기한 재판정을 지키는 테스트 없음) → 해제

새 테스트 `test_retention_rechecks_deadline_under_lock`를 봤다.

- 동작: 대상을 고른 뒤 `_retain_chunk`가 잠그기 직전에 다른 연결로 기한을 바꾸고 커밋한다. 두 경우를 돈다.
  - 기한을 미래로 미루는 경우.
  - `review_completed_at`과 `originals_delete_after`를 null로 지우는 경우.
- 확인하는 것: 삭제 0, 실패 0, `*_deleted_at` 기록 없음, `content`의 original·display가 200.
- 내가 제안한 재현과 같은 모양이다.
- 위 변이 M2에서 두 경우 모두 실패하는 것을 직접 확인했다.
- 참고: 변이 상태에서 테스트를 실패시킨 것은 정리 API의 500이다. 응답 단언(`ran()`의 200 확인)에서 먼저 걸렸다.
  - 원인: 잠금 안 판정이 빠지면 객체를 지운 뒤 `*_deleted_at`을 기록하려 한다. 이때 DB 트리거(기한 ≤ now 규칙)가 그 기록을 거부한다.
  - 즉 DB 규칙이 2차 방어로 동작한다. 그래도 그 전에 Storage 삭제는 이미 일어났으므로, 테스트가 이 조건을 지키는 것은 의미가 있다.

### 수정 회귀 확인 (codex 지적 수정분)

- `_changed_at`: `updated_at`이 주어졌는데 해석할 수 없으면 보류한다. 없거나 null이면 `created_at`만 쓴다.
  - 실제 로컬 list-v2에서 모든 객체의 `changed_at`이 None이 아닌 것을 `test_real_listing_ends_normally_and_empty_is_compatible`가 확인한다.
  - 따라서 정상 객체의 고아 정리가 멈추는 회귀는 없다.
- `list_objects` 끝 판정이 엄격해졌다.
  - 빈 접두사(빈 페이지 1개)와 페이지 크기 1·2·4·5 경계에서 로컬 스택이 실패 없이 끝까지 읽는다(같은 테스트).
  - 이전 리뷰의 P3(한도 경계 + 고아로 이어서 실행)에 해당하는 기존 테스트도 전체 실행에서 통과했다.
- `_removed_names`: 비정상 삭제 응답이 오면 배치 전체를 실패로 본다.
  - 보관 단계에서 기록하지 않음 → 410이 아님 → 다시 실행하면 수렴, 이 흐름을 새 DB 테스트가 확인한다.
  - 정상 응답(빈 배열, 일부 누락)은 그대로 성공으로 처리된다.
- 남는 위험: 호스팅 Storage의 응답 모양이 로컬과 다를 수 있다.
  - 예: 마지막 페이지에 `nextCursor` 문자열이 오거나, 삭제 응답 항목에 `error`·`statusCode` 같은 키가 붙는 경우.
  - 이 경우 데이터는 손상되지 않지만, 정리가 계속 `has_more`나 실패만 내고 진행하지 못할 수 있다(liveness).
  - 이미 5.9.4의 R01 "호스팅 응답 모양 재확인" 항목으로 넘어가 있다. 지적이 아니라 참고다.

### 미확인

- `schema.ts` 재생성: 처음 리뷰와 같이 확인하지 않았다(node 없음). 다만 이번 diff에 API 모양 변경이 없다.
- 호스팅 Storage 실제 동작, 대량 객체 처리.

### 흔적

- 격리 스택 `ddooby-mart-t14b-cr`을 `--no-backup`으로 종료했다. 남은 컨테이너·볼륨 0.
- 임시 worktree와 변이 복제본을 삭제했다.
- 공유 DB와 다른 탭 스택에는 연결하지 않았다. 코드 변경·커밋·push 없음.
