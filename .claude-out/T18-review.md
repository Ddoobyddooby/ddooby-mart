지적 있음

# T18 독립 리뷰 — 참고 시세(참가격/KAMIS) 수동 수집

- 방식: claude-review 단독 대행(사용자 지정, WORKFLOW 8.8). PM codex-main
- 대상: `feat/T18-reference-prices` `1f5fc89..d668463` 실제 변경 전체(구현 `fba0b27..d668463`, 23파일). 작업 위치 `C:/Users/cheol_hi/orca/workspaces/ddooby-mart/T18-reference-prices`
- 기준: SPEC F-06·F-10·BR-010, PLAN 수집 흐름, TASKS T18, contract 5.10, schema 5.6
- 반영 보류: **없음**(S0·S1·S2 없음, S3 3건)
- 범위 밖으로 둔 것: `apps/api/app/modules/matching/`·T15 파일(읽지 않음). worktree의 커밋 안 된 PM 변경(`docs/TASKS.md`·`docs/learning/`·`docs/adr/0008`)은 대상 밖이며 건드리지 않음

## 지적

### S3-1 만료된 수집이 늦게 저장을 끝내면 값은 바뀌고 기록은 FAILED로 남는다
- 위치: `apps/api/app/modules/reference/repository.py:42-50`(`finish_ok`), `service.py:107-125`(`_save`)
- 내용: `finish_ok`·`finish_failed`는 `where status = 'RUNNING'`인데 갱신 행 수를 보지 않는다. 그래서 `_save`의 트랜잭션은 기록이 이미 `FAILED expired`여도 품목·가격 upsert를 커밋한다
- 재현 조건: 수집 A가 시작한 뒤 10분이 지나도록 저장에 들어가지 못한다(아래 S3-2처럼 응답이 천천히 오거나 DB가 멈춘 경우). 그사이 수집 B가 `expire_stale`로 A를 `FAILED expired`로 바꾸고 자기 `RUNNING`을 넣는다. 그 뒤 A의 `_save`가 가격을 `sync_log_id = A`(FAILED)로 upsert하고, `finish_ok`는 0행을 바꾼 채 커밋된다. 응답은 `FAILED expired`인데 저장값은 바뀌어 있고, "실패는 저장값을 건드리지 않는다"(contract 5.10.3·5.10.4)와 F-10의 "마지막 성공 시점" 표시가 실제와 어긋난다. A와 B의 저장이 동시에 돌 수도 있다(행 유일 제약 덕에 중복은 없음)
- 영향: 가능성은 낮다(외부 호출 시간 제한이 단계별 20초라 보통은 10분에 못 미친다). 지역 실판매가와 섞이지 않고 공공 참고값 범위 안의 기록 불일치다
- 제안: `finish_ok`가 1행을 바꾸지 못하면 예외를 던져 저장 트랜잭션 전체를 롤백한다(`save_failed`로 남기지 말고 그대로 두면 이미 FAILED다). 테스트: 저장 직전 기록을 `FAILED expired`로 바꿔 두면 가격이 안 바뀌는지 확인

### S3-2 외부 호출의 전체 시간·본문 크기 상한이 읽는 중에 강제되지 않는다
- 위치: `apps/api/app/modules/reference/provider.py:42`, `112-130`
- 내용: `httpx2.Timeout(connect=5, read=20, …)`은 단계별 제한이라 바이트를 20초 안에 조금씩 계속 보내면 전체 시간에 상한이 없다. `response.content`로 본문을 다 받은 뒤에 `MAX_BODY_BYTES`(5MB)를 검사해서 큰 본문도 메모리에 다 올린다
- 재현 조건: 출처나 그 사이 경로가 응답을 천천히 흘리거나 큰 본문을 보낸다(공공 API 장애·게이트웨이 오류 페이지 등). 요청 시간이 배포 프록시 제한(R01)을 넘고, S3-1의 10분 만료와 겹칠 수 있다
- 제안: `client.stream`으로 받으며 누적 크기가 상한을 넘으면 끊고, 전체 deadline(예: 30~60초, 10분과 R01보다 짧게)을 둔다. 둘 다 `invalid_response`·`timeout`으로 기록. 신뢰하는 공공 API에 HTTPS로만 붙으므로 S3로 둔다

### S3-3 KCA 응답의 ID 숫자 검사가 유니코드 숫자를 통과시킨다
- 위치: `apps/api/app/modules/reference/kca.py:114`
- 내용: `str.isdigit()`은 `"²"`·`"١"` 같은 비 ASCII 숫자도 참으로 본다. 요청 쪽은 `^[0-9]{1,20}$`로 막지만(schemas.py:31-36) 응답의 `goodId`는 `reference_items.source_item_key`에 그대로 들어간다(DB는 길이·공백만 검사). `entpId`는 `scope_code` CHECK(ASCII)에 걸려 `save_failed`가 된다
- 재현 조건: 응답에 `<goodId>１２３</goodId>`(전각 숫자)가 오면 별도 품목으로 저장된다
- 제안: `re.fullmatch(r"[0-9]{1,20}", …)`로 요청 검사와 같은 규칙을 쓴다. 실제로 일어날 가능성은 아주 낮다

## 점검표 결과(A~F)

| 항목 | 결과 | 근거 |
|---|---|---|
| A1 관리자 전용 | 확인 | router가 `admin_router`에만 등록, `CurrentAdmin`. 테스트 `test_reference_routes_are_admin_only_and_not_public` |
| A2 출처 허용 목록 | 확인 | `SourcePath = Literal["kamis","kca"]` → 그 밖은 422, 외부 호출·DB 전. `test_sync_http_unknown_source_is_422` |
| A3 공개 조회 | 해당 없음 | 공개 경로 없음(T27). `public_router`는 비어 있다 |
| A4 DB 권한 | 확인 | `app_api`만 SELECT와 열 단위 INSERT·UPDATE, DELETE·TRUNCATE 없음. anon·authenticated 권한 없음. 갱신 가능 열에서 식별 열(item_id·source·origin·scope·observed_on) 제외. 끝난 기록은 트리거로 불변. RLS는 `app_api` 정책만. `test_privileges` 표 목록 추가, `test_api_role_cannot_delete_or_rewrite_finished_logs` |
| B1 표 분리 | 확인 | 세 표는 price_records·price_sources·stores·products와 FK가 없다. `test_reference_tables_have_no_link_to_regional_price_tables`, `test_sync_never_writes_regional_price_data` |
| B2 통계 미사용 | 확인 | `reference_*` 표·`modules.reference`를 쓰는 곳은 `app/modules/reference/`와 v1 router 등록뿐(grep) |
| B3 기준일·범위·출처 표시 | 확인 | `ReferencePrice.observed_on`·`scope_label`·`attribution`·`notice`, `collected_at`과 구분 |
| B4 자동 매칭 없음 | 확인 | 매핑 열 없음, T27로 넘김(contract 5.10.6) |
| C1 실패 시 값 보존 | 확인(S3-1 예외) | 외부 실패는 `_fail`만 한다. `test_external_failure_keeps_stored_values_*`, `test_save_failure_keeps_previous_values` |
| C2 부분 적용 없음 | 확인 | 한 행이라도 불명확하면 응답 전체 거부(kamis·kca `parse`), 저장은 한 트랜잭션. `test_save_failure_rolls_back_the_whole_sync`, `*_one_bad_row_rejects_all` |
| C3 실패 기록·마지막 성공 | 확인 | `source_sync_logs` 상태↔열 CHECK, `observed_on`은 성공에만 |
| C4 외부 호출 중 연결 반납 | 확인(시간 상한은 S3-2) | `_start`·`_save`가 각자 `connect()`, fetch는 연결 밖 |
| C5 기준일 해석 | 확인 | 공공 조사일 보존. 오늘(KST) 이후 거부, KCA는 요청한 날짜와 다르면 거부 |
| D1 유일 | 확인 | `(item_id, scope_code, observed_on)` unique, 값이 같으면 행을 건드리지 않는다(`is distinct from`) |
| D2 동시 수집 | 확인 | `(source_type, origin)` RUNNING 부분 유일 인덱스 → 409. `test_concurrent_syncs_serialize_per_source`. 저장은 키 순서를 고정해 교착을 피한다 |
| D3 재전달 | 확인 | 재수집은 결과가 같다(`unchanged`). 본문 idempotency 키는 없지만 upsert 자체가 멱등이다 |
| E1 키 서버 전용 | 확인 | `SecretStr`, 웹·packages에 KAMIS·KCA 키 이름 없음(grep, 생성 schema 제외) |
| E2 로그·응답에 키 없음 | 확인 | httpx2·httpcore2 로거 WARNING으로 올림, `from None`, 로그는 출처·코드·status만, `__repr__`로 키 숨김. `test_kamis_success_does_not_log_key_or_url`, `test_kca_failure_does_not_leak_key`, `test_kamis_transport_errors_map_to_safe_code_without_url` |
| E3 .env.example | 확인 | 이름만 있다 |
| E4 기본 꺼짐·mock 명시 | 확인 | 기본 `disabled` → 503, 상태 변경 0. live에 키가 없으면 mock으로 대신하지 않는다. `test_live_without_keys_never_falls_back_to_mock` |
| E5 실호출 없음 | 확인 | MockTransport·MockSource만 쓴다 |
| mock/live 분리 | 확인 | items·prices의 키에 origin이 있고, 가격은 품목과 복합 FK로 origin이 일치해야 한다. 조회는 설정의 origin으로 거른다. `test_mock_data_is_invisible_unless_provider_is_mock`. 참고: sync-logs 목록은 origin으로 거르지 않지만 각 행에 `origin`이 있다 |
| F1 미확인 기록 | 확인 | contract 5.10.5에 관찰과 추정을 나눠 적었고, 실호출 확인은 0건으로 명시 |
| F2 migration | 확인 | 새 표만 만든다. migration chain 테스트에 추가 |
| F3 문서·OpenAPI | 부분 | contract·schema 갱신 확인. OpenAPI drift는 PM의 `pnpm check` 결과로 확인 필요 |

## 검증

- 단위 테스트: `uv run pytest -q -p no:cacheprovider tests/test_reference_adapters.py tests/test_reference_service.py` → **101 passed**(바이트코드·캐시 쓰기 끔)
- DB 테스트(`tests/db/test_reference_api.py` 등)와 `pnpm check`는 PM이 진행하므로 돌리지 않았다. **미확인**
- 실호출 없음

## 미확인·참고

- 실제 공공 API 응답 구조·성공 코드·가격 단위·https 지원·호출 한도·이용 약관(contract 5.10.5). 지금 parse는 문서만 보고 만든 가정이라, 실키로 처음 호출하면 `invalid_response`로 실패할 가능성이 높다(값 보존이라 안전한 쪽). 사용자 승인 뒤 확인
- KCA XML의 DTD 차단은 바이트 문자열 검사라 UTF-16 본문은 거르지 못한다. 다만 Python 3.13에 들어 있는 expat이 외부 엔티티를 읽지 않고 엔티티 증폭을 막으며, 상대가 HTTPS 공공 API라서 지적으로 올리지 않는다
- 수집 실패를 HTTP 200으로 알리는 방식은 계약에서 정한 것이다(재검토는 T38)

## 해제 조건

반영 보류가 없다. S3 3건은 다음 태스크로 넘기거나 이번에 고칠지 PM이 판단한다. 고치면 S3-1은 "저장 직전 기록이 만료됐을 때 가격이 바뀌지 않는다"는 DB 테스트를 함께 넣는다.

## 대상 갱신: 1b01c88 증분 (d668463..1b01c88)

- 판정은 그대로 **지적 있음, 반영 보류 없음**. 증분에서 새 지적 없음
- 변경: migration에 `source_sync_logs.created_at`·`reference_prices.created_at`(not null default now())과 FK 선두 인덱스 `source_sync_logs_requested_by_idx`를 더하고 schema.md 5.6에 같은 내용을 반영했다(CI DB 계약 2건 대응)
- 확인:
  - 두 `created_at`은 `app_api` INSERT·UPDATE 열 GRANT에 없다. 그래서 기본값으로만 채워지고 API 역할은 고칠 수 없다(의도에 맞다)
  - `source_sync_logs_guard`의 식별 열 검사에 `created_at`은 없지만, UPDATE 권한이 없어 바뀔 경로가 없다
  - 인덱스는 `on delete restrict` FK 검사용이고, 기존 쿼리 동작은 바뀌지 않는다
  - 코드 변경이 없어 단위 101 passed 결과가 그대로 유효하다
- 미확인: 1b01c88에 대한 DB CI·`pnpm check` 결과(PM 진행). 7e7c784(PM 문서)는 대상 밖

## 재리뷰 1 (7e7c784..32ac7c8)

지적 있음

- 반영 보류: **없음**. S3-1·S3-3은 해소됐다. S3-2는 본문 단계만 해소됐고, 남은 부분을 S3-4로 올린다(S3, 문서 정정으로 닫을 수 있음)

### 1차 지적 확인

- **S3-1 해소**
  - `finish_ok`가 rowcount를 돌려주고(repository.py:42-52), 0행이면 `_save`가 `Superseded`를 던져 같은 트랜잭션의 upsert를 모두 롤백한다(service.py:127-132). `sync`는 이를 `save_failed`로 덮지 않아서 기록은 `FAILED expired` 그대로다
  - 경합 순서도 확인했다. 만료 UPDATE와 `finish_ok`는 같은 기록 행을 잠근다(READ COMMITTED). 만료가 먼저 커밋되면 `finish_ok`가 조건을 다시 평가해 0행이 되고 롤백한다. `finish_ok`가 먼저면 만료 쪽이 다시 평가해 건너뛴다
  - 교착도 없다. 만료 트랜잭션(`_start`)은 가격 행을 잡지 않고, 저장은 가격 행을 정렬된 순서로 잡은 뒤 기록 행을 마지막에 잡는다
  - 테스트: DB `test_late_finish_after_expiry_does_not_overwrite_prices`(갱신과 새 품목이 모두 롤백), 단위 `test_expired_log_keeps_expired_verdict_and_is_not_overwritten`
- **S3-3 해소**: `ID_RE = [0-9]{1,20}` fullmatch(kca.py:52, 118). `test_kca_accepts_ascii_ids_up_to_20_digits`와 거부 사례 추가
- **S3-2 일부 해소**: `client.stream` + `iter_bytes`로 받으면서 누적 크기가 5MB를 넘는 순간 끊고, 청크마다 전체 deadline(30초)을 검사한다(provider.py:110-144). 넘친 본문을 메모리에 다 올리지 않는다. 테스트는 끝없는 본문, 느린 흘림(monotonic 주입), 여러 청크로 정상 수신, 최악 시간 < 10분 만료

### S3-4 실제 시간 상한은 "본문 수신"에만 보장되고, 계약의 "최악 약 50초"는 과장이다
- 위치: `provider.py:41-47, 126-136`, `docs/api/contract.md` 5.10.2
- 내용: deadline은 연결 전에 시작하지만 **본문 루프 안에서만** 검사한다. 그 앞 단계에는 단계별 제한만 있다
  - DNS 조회: httpx 제한 밖(OS 해석기 시간)
  - 연결·TLS: connect 5초
  - 요청 전송: write 5초
  - **응답 헤더 수신**: read 20초는 "소켓 읽기 한 번 사이"의 제한이다. 헤더를 1바이트씩 20초 안에 계속 흘리면 h11의 미완성 이벤트 한도(16,384바이트, 이 환경 h11 0.16.0 확인)까지 이론상 수일 동안 막힐 수 있다
  - 헤더가 다 온 뒤 첫 청크에서 deadline을 넘겼으면 그때 `timeout`이 된다
- 보장되는 범위: 헤더가 정상 속도로 오면 전체는 대략 connect 5 + write 5 + (헤더 대기 ≤ 20, 읽기 사이마다) + 본문 30 + 마지막 read 20초다. 그래서 계약의 "약 50초"는 정상 헤더를 전제로 한 본문 기준 값이다. 상대가 헤더를 끌면 상한이 없고, DNS 시간도 포함되지 않는다
- 영향: 데이터는 S3-1 수정으로 안전하다(10분을 넘겨 끝나도 롤백). 남는 것은 요청 하나가 오래 붙잡히는 것과 R01 프록시 시간 초과뿐이다. 상대가 HTTPS 공공 API라 가능성은 낮다
- 제안(둘 중 하나):
  - (a) 계약을 "전체 30초 상한은 본문 수신에 적용되고, 헤더 수신 전 단계는 연결 5초·읽기 간격 20초 제한만 있다"로 고친다
  - (b) 헤더 단계까지 묶으려면 별도 스레드나 프로세스로 하드 타임아웃을 건다. 단순하지 않으므로 (a)와 함께 T38(스케줄)·R01 때 다시 본다
  - (a)만 해도 S3-4는 닫는다

### 회귀 영향
- `http_get` 반환형(bytes)과 실패 코드 집합은 그대로다. 401·403·429·비200 판정은 헤더 단계에서 하고, `with` 블록을 나가며 스트림이 닫힌다
- `finish_ok` 반환형이 바뀌었지만 호출처는 `_save` 하나뿐이다(grep)
- 다른 모듈의 변경은 없다

### 검증
- 단위: `uv run pytest -q -p no:cacheprovider tests/test_reference_adapters.py tests/test_reference_service.py` → **112 passed**(1차 101 + 11, 바이트코드·캐시 쓰기 끔)
- DB 테스트(새 회귀 `test_late_finish_after_expiry_does_not_overwrite_prices` 포함)·`pnpm check`는 PM CI 담당이다. **미확인**. 7e7c784 CI 4잡 2445 passed는 요청서 근거
- 실호출 없음

### 해제 조건
반영 보류가 없다. S3-4는 (a) 계약 문구를 고치면 닫는다. 고치지 않고 넘긴다면 PM이 T38·R01 메모에 넘김을 남긴다.

## 재리뷰 2 (32ac7c8..0561fd4)

통과

- 반영 보류: **없음**. 남은 지적 없음
- **S3-4 해소**
  - contract 5.10.2가 "30초는 본문 청크마다 검사하며, 요청 전체 상한이 아니다(DNS·응답 헤더 수신에는 적용되지 않는다)"로 정정됐다
  - 5.10.6에 "요청 전체 하드 타임아웃(T38·R01)" 넘김 행이 추가됐다
  - `provider.py`의 상수 주석과 `http_get` docstring도 같은 내용으로 맞췄다
  - 재리뷰 1에서 제안한 (a)와 일치한다
- **동작 불변**
  - 앱 코드의 변경은 `provider.py`의 주석과 docstring뿐이다(diff에서 주석·docstring 밖의 변경 줄 0)
  - 테스트 변경은 함수 이름 2개와 주석뿐이고, 단정문은 그대로다
- 검증
  - 단위 `uv run pytest -q -p no:cacheprovider tests/test_reference_adapters.py tests/test_reference_service.py` → **112 passed**(재리뷰 1과 같은 수)
  - DB 테스트·`pnpm check`는 PM CI 담당이다(**미확인**)
- 남은 미확인(지적 아님)
  - 실제 공공 API의 응답 구조·https·한도·약관(사용자 승인 뒤 실호출)
  - 요청 전체 하드 타임아웃(T38·R01)

### 최종 판정
**통과**. 1차의 S3-1·S3-2·S3-3과 재리뷰 1의 S3-4가 모두 해소됐고 반영 보류는 없다.
