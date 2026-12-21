지적 있음

# T13 듀얼 리뷰 (claude-review) · 2026-12-21

- 대상: `feat/T13-ai-extraction` `7040a38`, 기준 `c0430cf` (`git diff c0430cf 7040a38`, 28파일)
- 유형: 듀얼 리뷰(WORKFLOW 8.8). codex-main 결과(`.codex-out/T13-review.md`)는 읽지 않고 작성했다
- 방법: 코드·migration·계약/스키마 문서 정독, `.codex-out/T13-test-plan.md` P0 대조. claude-2 worktree(`7040a38`, clean)에서 읽기 전용으로 `review.document_errors`·`response_schema`만 직접 실행해 확인
- 실행 근거는 요청서의 CI(run 50712887729, api-db 2039 passed)를 따랐다. **이번 리뷰에서 테스트 스위트를 다시 돌리지 않았다**. 실제 OpenAI 호출 없음

## 판정

**반영 보류 없음.** S0~S2 없음, S3 4건(아래). 모두 병합 뒤 후속(T14·T16·T17)이나 문서 수정으로 처리해도 된다.

## 중점 항목 확인

| # | 항목 | 결과 |
|---|---|---|
| ① | 이미지 경로가 `load_ai_inputs` 하나뿐, 전이 커밋 뒤에만 호출 | 확인. `extraction/` 안에서 Storage·경로 접근은 `service.py:156` `load_ai_inputs(..., allowed_statuses={PROCESSING})` 한 곳뿐이고 provider는 `AiImage.jpeg_bytes`만 쓴다(`provider.py:162`). 호출은 `begin_processing` 트랜잭션이 커밋된 뒤(`service.py:128-137`), 0행·커밋 불명이면 409/503으로 관문 전에 끝난다 |
| ② | migration | 확인. 상태 CHECK·전이 트리거(`UPLOADED→PROCESSING→PENDING_REVIEW\|FAILED`, PENDING_REVIEW는 후보 1개 이상)·처리 열 고정 트리거·일관성 CHECK 모두 기존 행(UPLOADING/UPLOADED/CANCELLED, 새 열 null)과 맞는다. `collection_images_status_rules`는 가린 본 열이 바뀔 때만 수집 행 `FOR SHARE` → 전이와 직렬화되고, 전이 쪽은 이미지 행을 잠그지 않아 교착 순서도 없다. `collection_items`는 SELECT + 열 단위 INSERT만, UPDATE·DELETE 없음. `price_records.collection_item_id`에 FK·인덱스, INSERT 권한 미부여 |
| ③ | 구조 오류/검수 오류 분리, null·0원(BR-006) | 확인. 구조 검증은 strict·extra forbid로 모양만(`output.py`), 범위·유형 조건은 저장값에서 매번 계산(`review.py`). 0·음수 금액은 저장 후 `out_of_range`, null은 `missing`으로 구별. 일부 품목만 깨져도 전체 구조 오류 |
| ④ | 장애 사유·재시도 없음·`store=false`·비밀 누출 | 확인. httpx2 요청 1회=전송 1회, 대체 모델은 `StructureError`일 때만(`service.py:63-81`). `store: False` 매 요청. 키는 헤더에만, `__repr__` 가림. `ValidationError`는 `from None`으로 끊어 응답 원문이 예외 체인에 남지 않는다. 로그는 모델·사유·status·토큰 수·수집 id·예외 종류만 |
| ⑤ | 저장 원자성·재전달 중복 | 확인. `_save`는 한 트랜잭션에서 `FOR UPDATE` 확인 → 후보 INSERT → `PENDING_REVIEW`. 실패하면 롤백 후 `save_failed` 별도 기록. 재전달은 조건부 전이 0행으로 409, `unique(collection_id, item_no)` + 삽입 트리거(PROCESSING일 때만)로 중복 후보 불가 |
| ⑥ | 계약·스키마 문서와 코드 일치 | 대체로 일치. 어긋난 곳은 S3-1·S3-3·S3-4 |

테스트 전략 P0(§1~3)은 테스트 이름 기준으로 모두 대응 항목이 있다(동시 전이 1승자, 커밋 전 가림 변경 대기·거부, BlockReason 전수, HTTP status·전송 오류별 사유·1회 전송, 로그 누출, 저장 실패 롤백, 재전달 거부 등).

## 지적

### S3-1 문서 날짜 검수가 계약보다 넓은 형식을 통과시킨다
- 파일: `apps/api/app/modules/extraction/review.py:103`(`date.fromisoformat`), `:117`(`datetime.fromisoformat`)
- 계약: contract 5.7.3 `observed_at` = `YYYY-MM-DDTHH:MM` 또는 `YYYY-MM-DD`, 행사 기간 = `YYYY-MM-DD`, 그 밖은 `invalid_format`
- 재현(이번에 실행해 확인, Python 3.13): 아래 값이 모두 `review_errors: []`
  - `observed_at`: `20261221`, `2026-W51-1`, `2026-12-21T10:30+09:00`, `2026-12-21 10:30`, `2026-12-21T10`
  - `promotion_start`: `20261221`, `2026-W51-1`
- 영향: 검수자가 형식 오류 표시 없이 모호한 값을 보게 된다. 특히 시간대 오프셋이 붙은 값은 KST 해석과 다를 수 있고, T17이 다시 파싱할 때 형식이 갈린다. 공개 전에 검수(T16)·공개(T17) 단계가 있어 바로 데이터가 손상되지는 않는다
- 제안: 정규식(`^\d{4}-\d{2}-\d{2}$`, `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$`)으로 모양을 먼저 보고 그다음 `fromisoformat`으로 달력 값을 확인한다. 위 값들을 `test_document_errors`에 넣는다. (초 허용 여부는 docstring "초 허용"과 계약 표기를 하나로 맞춘다)

### S3-2 `ai_ready` 사전 확인과 전이 사이 경쟁으로 T13에서 되돌릴 수 없는 FAILED가 된다
- 파일: `apps/api/app/modules/extraction/service.py:123-131`
- 재현 조건: 영수증 수집에서 요청 A가 `ai_ready=true`를 본 직후, 요청 B(다른 탭·관리자)가 가린 본 DELETE를 커밋. A의 전이는 B의 `FOR SHARE`를 기다렸다가 성공하고, 관문이 `redaction_required`로 막아 `FAILED`가 된다. 계약 5.7.1-1이 409 `not_ai_ready`로 막으려던 "고칠 수 없는 FAILED"가 좁은 경쟁 창에서 생긴다
- 영향: 관리자 전용·동시 조작에서만, 외부 전송은 없다(관문이 막음). 데이터 노출·손상 없음
- 제안: T14의 FAILED 재시도/되돌리기에서 관문 차단 사유는 재시도 가능하게 두면 충분하다. T13에서 고치려면 전이 UPDATE 안에서 같은 조건을 다시 보는 방법이 있지만 범위 대비 이득이 작다. T14 넘김 메모만 남길 것을 제안

### S3-3 `_save`의 교착·직렬화 실패가 계약의 409 `retry`가 아니라 503이 된다
- 파일: `apps/api/app/modules/extraction/service.py:100-101`, 계약 `docs/api/contract.md` 5.7 공통 줄("40001·40P01 → 409 `retry`")
- 재현 조건: 결과 저장 트랜잭션에서 `DeadlockDetected`(OperationalError 하위)가 나면 `transient_errors()`로 감싸지 않은 채 다시 던져져 `connection.py:55`에서 503 `DATABASE_UNAVAILABLE`이 된다. 수집은 PROCESSING에 남는다(T14 만료 전제와 같음)
- 영향: READ COMMITTED·단일 행 잠금이라 실제 발생 가능성은 매우 낮다. 결과는 어느 쪽이든 PROCESSING 고착이라 동작 차이는 응답 코드뿐이다
- 제안: 코드를 바꾸기보다 계약 5.7.1의 "2 뒤 예상 밖 예외" 줄에 "결과 저장 중 40001·40P01도 503, PROCESSING 고착(T14)"을 적어 공통 줄과의 충돌을 없앤다. (409 `retry`를 주면 클라이언트 재시도가 409 `not_extractable`로 끝나 오히려 혼란스럽다)

### S3-4 스키마 문서 상태 메모가 CI 결과와 맞지 않는다
- 파일: `docs/db/schema.md:514`
- 내용: "이 PC(Windows, Docker 없음)에서 실제 DB 적용·DB 테스트는 미실행"이라고 적혀 있지만 요청서 기준 CI api-db 2039 passed(skip 0)로 migration 적용·DB 테스트가 실행됐다. contract 5.7 상단도 "리뷰 전"
- 제안: 반영 시 claude-main이 상태 메모를 "CI api-db 통과(run 50712887729)"로 갱신

## 참고(지적 아님, 확인 필요·남은 위험)

- **strict 스키마 실제 수용 여부 확인 필요**: `response_schema()` 결과는 모든 객체 `required` 전부·`additionalProperties: false`·`anyOf` + `enum`·`$defs/$ref`로 strict 모양이다(직접 실행 확인). OpenAI가 실제로 받아들이는지는 실호출 스모크 전까지 미확인
- **요청 시간·연결 점유**: 외부 호출이 HTTP 요청 안에서 동기로, DB 연결을 쥔 채 최대 약 2×(5+30+90)초 걸릴 수 있다(연결은 요청마다 새로 연다). 관리자 전용·저동시성이라 T13에선 수용 가능하지만, 배포 환경(Render 등)의 프록시 요청 시간 제한과 Supabase 연결 수는 확인 필요 — T14 작업 분리 때 같이 보길 제안
- **예상 밖 예외 traceback**: `ai_extraction_aborted` 뒤 다시 던진 예외는 서버 기본 처리기가 traceback으로 남길 수 있다. 현재 경로에서 키·이미지·응답 원문이 예외 메시지에 들어갈 곳은 찾지 못했다(Storage 오류는 관문이 사유로 바꾼다)
- 실제 모델 정확도·지시 저항성은 Mock으로 판정할 수 없다(T20, 계약 5.7.6과 같음)

## 반영 보류

없음. 해제 조건 해당 없음. S3-1은 T16 검수 화면 전에 고치는 것을 권한다.

## 재리뷰 1

통과

- 대상: `0b70ae6`, 이번 수정 범위 `git diff 7040a38 0b70ae6`(7파일). codex-main 재리뷰 결과는 읽지 않고 작성했다
- 실행: claude-2 worktree(`0b70ae6`, clean)에서 읽기 전용으로 `uv run pytest -q tests/test_extraction_output.py tests/test_extraction_provider.py` → 191 passed. `review.document_errors`를 직접 실행해 S3-1 재현값 다시 확인. DB 테스트는 다시 돌리지 않았고 요청서의 CI(run 50720437900, api-db 2069 passed, skip 0)를 따랐다. 실제 OpenAI 호출 없음

| 1차 지적 | 결과 |
|---|---|
| S3-1 날짜 검수 범위 | **해결.** `review.py`가 ASCII 정규식 `fullmatch`로 모양을 먼저 보고 `date.fromisoformat`/`strptime("%Y-%m-%dT%H:%M")`으로 달력 값을 본다. 직접 실행: `20261221`·`2026-W51-1`·`+09:00`·공백 구분·`T10`·초 포함·`T24:00`·`2026-02-29` → 모두 `invalid_format`, `2028-02-29`·`2026-12-21`·`2026-12-21T10:30` → 오류 없음. 계약 5.7.3·5.7.4·docstring이 "초·오프셋 불허"로 일치 |
| S3-2 `ai_ready`·전이 경쟁 | 계약 5.7.6 T14 넘김에 기록됨(고치지 않음, 제안대로) |
| S3-3 저장 중 40001·40P01 | 계약 5.7.1에 503·PROCESSING(T14) 명시. 코드와 일치 |
| S3-4 상태 메모 | contract·schema 상태 메모가 CI 통과로 갱신됨 |

이번에 새로 들어간 수정(codex 지적분)도 확인했다. 지적 없음:
- 수량(`output.py:_finite`): 저장값 `Decimal(repr(q))`의 고정 소수 길이가 응답 `DecimalStr` 상한(`money.MAX_LENGTH` 40)을 넘으면 구조 오류. 응답 검증과 같은 `plain_length`라 저장 뒤 POST·GET이 깨지는 경로가 없다. 반올림 없음
- 조회(`service.py:get`): 먼저 읽은 상태가 `PENDING_REVIEW`일 때만 후보를 읽는다. 후보는 PENDING_REVIEW 전이와 같은 트랜잭션에서만 생기고 T13에서 그 상태는 끝이라, 두 SELECT 시점이 달라도 섞이지 않는다. 계약 5.7.5 표·설명과 일치
- 전이 커밋 결과 불명 → 관문·모델 0회는 DB 테스트가 추가됐다(CI 근거, 이번에 직접 실행하지 않음)

## 반영 보류 (재리뷰 1)

없음(1차에도 없었음). claude-review 쪽 남은 지적 없음. 1차 "참고"(strict 스키마의 실제 수용, 동기 호출 중 DB 연결 점유·프록시 요청 시간 제한)는 그대로 확인 필요로 남는다.
