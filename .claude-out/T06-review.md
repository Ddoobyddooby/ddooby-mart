지적 있음 (재리뷰 2회차, API `bd566fe`·웹 `e6a2a2c`. **반영 보류 아님**. 남은 S2 1건 RR2-1은 병합 전 한 줄 수정 + 테스트, 해제 확인은 claude-main 테스트 실행으로 충분 — 맨 아래 "재리뷰 2회차" 절)

> 재리뷰 1회차 판정(`0e7a7c8`·`8cfc041`): 통과 (재리뷰 1회차, API `0e7a7c8`·웹 `8cfc041`. 반영 보류 사유 없음. 1차 S2 2건·S3 5건 해제, 새 S3 참고 2건 — 맨 아래 "재리뷰 1회차" 절)

> 1차 판정(`a177ca4`·`704b8cc`): 지적 있음

# T06 듀얼 독립 리뷰 · PR #13(API·DB) · PR #14(웹) — 참조 무결성 (claude-review)

- 대상: PR #13 `feat/T06-api-catalog-admin` `a177ca4`, PR #14 `feat/T06-web-catalog-admin` `704b8cc`. 둘 다 main `8fec040` 기준
- 방식: 듀얼 검증(WORKFLOW 8.8 — DB 변경·참조 무결성). codex-main 결과는 열람하지 않음
- 작성: claude-review · 2026-12-11

## 판정

**반영 보류 아님.** S0·S1은 없다. S2 2건, S3 5건이다.

- 참조 무결성의 뼈대는 맞다. 공개 목록·상세·지역 필터가 모두 `s.active and r.active`로 걸러진다. 불변 열은 PATCH 스키마(extra forbid), `app_api` 열 단위 UPDATE 권한, 소유자 트리거로 3중으로 막혀 있다. 이름 키 함수는 `app_api`에만 EXECUTE가 있다. 지역 비활성화와 마트 생성의 경합은 `FOR SHARE`로 직렬화된다
- **S2-1(커밋이 응답 뒤에 실행됨)은 이 PR에서 고치기를 강하게 권한다.** T06의 단일 문장 쓰기에서는 커밋이 실패할 일이 드물다. 그러나 T07·T08(가격 쓰기)이 같은 `get_db`를 쓰면 "201을 받았는데 저장 안 됨"이 실제로 생길 수 있다. 수정은 한 줄이다
- S2-2는 누구나 공개 경로에서 500을 낼 수 있는 계약 위반이다(정보 노출은 없음)

## 검증한 것

| 항목 | 결과 |
|---|---|
| API 전체 테스트(실제 DB·Auth, claude-2 worktree) | **789 통과** |
| 웹 `vitest run`(claude-1 worktree) | **186 통과** |
| 재현 시험(아래 지적 근거) | 저장소 밖 임시 테스트를 기존 `api` 픽스처(임시 `app_api` 로그인 역할, 만든 행 삭제)로 실행. 6건 모두 실행 |
| FastAPI 의존성 종료 시점 | 0.166.0에서 최소 앱으로 확인(S2-1) |
| DB 상태 | 콜레이션 `en_US.UTF-8`, provider ICU. 제약 이름이 `integrity.RULES`의 16개와 모두 일치. 마이그레이션 `20261211120000` 적용 |
| 권한 | `store_name_key` ACL = postgres·app_api만. `app_api` UPDATE는 regions(name,active)·stores(name,address,active)·categories(name,base_quantity,sort_order,active)만. anon·authenticated는 표 권한 없음 |
| 정리 | 실행 뒤 regions 1·stores 0·categories 8(seed만), auth.users 0, 테스트 역할 0. 두 worktree 깨끗 |
| 미실행 | 서버 기동·브라우저(claude-1 통합 결과 인용), 운영 DB 콜레이션 |

## 지적 사항

### S2-1 · PR #13 · DB 커밋이 응답을 보낸 **뒤에** 실행된다 — 커밋 실패가 201·200으로 보고되고, 연결 실패 503 경로는 동작하지 않는다

- 위치: `apps/api/app/db/connection.py:34`~59(`get_db`의 `with conn.transaction(): yield conn`), `:59`(`DB = Annotated[Conn, Depends(get_db)]`)
- 근거: FastAPI 0.166의 `yield` 의존성은 기본 scope가 `"request"`다. 이 scope에서는 종료 코드(여기서는 `transaction()` 블록을 빠져나오며 하는 COMMIT)가 **응답을 보낸 뒤** 실행된다. 같은 버전 최소 앱으로 확인했다
  - `yield` 뒤에서 예외를 내는 의존성 → 클라이언트는 **201**, 실행 순서는 `['endpoint', 'exit']`
  - `Depends(dep, scope="function")`로 바꾸면 같은 상황에서 **500**(응답 전에 종료 코드가 실행됨)
- 재현 조건: 엔드포인트가 정상 반환한 뒤 COMMIT이 실패하는 경우. 예: COMMIT 직전 연결 끊김, T08 이후 직렬화 실패나 지연 제약
- 영향:
  - 클라이언트는 201·200 본문(새 id 포함)을 받는데 데이터는 롤백돼 있다. 관리자는 저장된 줄 안다
  - 독스트링(`connection.py:3`~6)과 계약의 "연결 실패·시간 초과는 503"이 커밋 단계에서는 성립하지 않는다. `except psycopg.OperationalError` → `_unavailable()`이 응답을 바꾸지 못한다
  - 응답을 받은 직후 다른 연결로 보낸 요청이 아직 커밋되지 않은 데이터를 못 볼 수 있다(읽은 직후 쓰기 경합, 창은 짧음)
  - T06의 쓰기는 단일 문장·READ COMMITTED·지연 제약 없음이라 지금 실패 확률은 낮다. **T07·T08(가격 쓰기, T04에서 격리 수준을 정한 경로)이 이 의존성을 그대로 쓰는 것이 핵심 위험**이다
- 제안:
  - `DB = Annotated[Conn, Depends(get_db, scope="function")]`. 관리자 조회(`modules/admin/repository.py`)는 자체 연결이라 해당 없음
  - 회귀 테스트: 커밋 단계 실패를 흉내 낸다(예: `conn.commit`·`transaction` 종료를 monkeypatch해서 `OperationalError` 발생). 그때 응답이 503 `DATABASE_UNAVAILABLE`이고 행이 없는지 확인한다
  - 계약 `docs/api/contract.md`에 "응답은 커밋 뒤에 보낸다"를 한 줄 추가

### S2-2 · PR #13 · 조작한 커서나 NUL 문자 입력이 400·422가 아니라 500이 된다 (공개 경로 포함)

- 위치:
  - `apps/api/app/core/cursor.py:50`~61(`str`는 길이만, `int`는 범위 검사 없음)
  - `apps/api/app/modules/category/repository.py:26`(`%(after_order)s::integer`)
  - `apps/api/app/core/fields.py:35`~46(`clean_name`·`clean_address`가 제어 문자를 거르지 않음)
  - `apps/api/app/db/connection.py:51`(`OperationalError`만 처리. `DataError`는 그대로 500)
- 재현(실제 DB에서 실행, 모두 `500 INTERNAL_ERROR`):
  1. **공개, 인증 없음**: `GET /api/v1/stores?cursor=<encode_cursor("stores", ["a\u0000b", <uuid>])>`
  2. 관리자: `GET /api/v1/admin/categories?cursor=<["admin-categories", 2**40 또는 2**70, "a", <uuid>]>` → `::integer` 범위 초과
  3. 관리자: `POST /admin/stores {"name":"a\u0000b"}`, `POST /admin/regions {"name":"x\u0000y"}`, `POST /admin/stores {"address":"a\u0000"}`
- 영향:
  - 계약 4절("깨진 cursor는 400")과 3절("등록 안 된 위반을 4xx로 숨기지 않는다"의 취지: 예상한 입력 오류는 4xx) 위반
  - 누구나 공개 경로에서 500을 반복해 낼 수 있어 오류 알림·지표를 오염시킨다. 응답·로그에 내부 정보가 새지는 않는다(공통 500, 예외 클래스만 기록)
  - 웹(#14)은 NUL이 든 이름을 그대로 보내 API 500을 받고 "지금은 저장할 수 없어요"(연결 문제 문구)를 보여 준다
- 제안:
  - `decode_cursor`: `str`에 `\x00`이 있으면 거부. `int`는 목록이 쓰는 범위(`categories`는 0~9999, 일반적으로는 int32)를 벗어나면 400
  - `clean_name`·`clean_address`: `\x00`과 공백이 아닌 제어 문자(Cc)를 422로 거부. 웹 `checkName`·`checkAddress`도 같은 규칙
  - 테스트: 위 재현 3종

### S3-1 · PR #13 · 마트 이름 키가 너비·보이지 않는 문자 차이를 같은 이름으로 보지 않는다

- 위치: `supabase/migrations/20261211120000_t06_catalog_rules.sql:12`~23
- 재현(실제 DB, 같은 지역): `"OO마트"` 201 → `"oo마트"` 409(의도대로) → `"OO마트​"`(폭 없는 공백) **201** → `"ＯＯ마트"`(전각 영문) **201**
- 영향: 사용자 결정(같은 지역 이름 중복 금지)을 우회하는 중복 마트가 생길 수 있다. 붙여넣기 입력에서 흔하다. 소비자 화면에는 같은 이름 마트가 둘로 보인다
- 제안: (a) API·웹 입력 단계에서 형식 문자(Cf: U+200B~U+200D, U+FEFF 등)를 거부하거나 제거 (b) 키를 NFKC로 바꾸는 것도 검토(전각 → 반각). 키 함수를 바꾸면 인덱스를 다시 만들어야 하므로 실데이터(T30) 전에 정하는 것이 싸다. 사용자 결정 범위(무엇을 "같은 이름"으로 볼지)라 claude-main 판단

### S3-2 · PR #13 · IMMUTABLE 키 함수가 DB 기본 콜레이션(ICU)에 의존한다 — 업그레이드·환경 차이 때 인덱스 점검 필요

- 위치: 같은 migration `:20`~22(`lower()`·`regexp_replace '\s'`가 기본 콜레이션을 쓴다), `docs/db/schema.md:160`
- 내용:
  - 로컬은 ICU `en_US`다. `lower()`·`normalize()`는 PostgreSQL이 IMMUTABLE로 선언한 함수라 식 인덱스 자체는 정상이다(PG 관례)
  - 다만 ICU 버전이 바뀌면(PG 메이저 업그레이드, Supabase 이미지 변경) 대소문자·공백 분류가 달라질 수 있다. 그러면 기존 인덱스 키와 새 계산이 어긋나 중복 판정이 흔들린다
  - 운영 DB가 libc `C.UTF-8` 등 다른 로케일이면 `\s`가 U+3000·NBSP를 공백으로 보지 않을 수 있다. 다만 API가 먼저 Python `\s`로 정리하므로 API 경로 영향은 작다
- 제안: schema.md에 "콜레이션 버전 경고(`pg_database.datcollversion` 불일치)가 나면 `REINDEX INDEX app.stores_region_name_key`"를 운영 메모로 추가. 운영 DB 콜레이션은 배포 점검 목록에서 확인

### S3-3 · PR #13 · 비활성 지역의 마트를 활성으로 바꿀 수 있다 — T08 가격 입력 차단이 "마트 활성"만 보면 구멍이 생긴다

- 위치: `apps/api/app/modules/store/service.py:61`~71(지역 상태를 확인하지 않음)
- 재현(실제 DB): 마트 비활성 → 지역 비활성 → `PATCH /admin/stores/{id} {"active": true}` → 200, `active=true`. 공개 상세는 404, 지역 필터 목록은 0건(공개 노출은 의도대로 막힘)
- 경합 재현: 지역 비활성화와 마트 생성을 동시에 10회 → 7회는 생성 201·비활성화 200(생성이 먼저 커밋), 3회는 생성 422. 비활성화가 커밋된 뒤 생성이 성공한 경우는 없다. FOR SHARE가 의도대로 동작한다
- 영향: 결과적으로 `stores.active = true`인데 지역은 비활성인 상태가 정상적으로 생긴다. 사용자 결정 "비활성 마트는 새 가격 입력 불가"를 T08이 `stores.active`만으로 구현하면, 비활성 지역 마트에 가격이 들어간다
- 제안: 두 가지 중 하나를 정한다. (a) T08 입력·공개 판정은 항상 `s.active and r.active`(지금 공개 조회와 같은 규칙)로 하고 T08 요청서에 명시 (b) 마트 재활성화 때 지역 활성을 요구(422 `inactive_region`). (a)가 간단하다. 지금 동작이 의도라면 schema.md 7절에 "실효 활성 = 마트 활성 ∧ 지역 활성"으로 적는다

### S3-4 · PR #14 · 주소 정규화가 API와 다르다 — 이름만 고쳐도 주소가 바뀌어 전송될 수 있다

- 위치: `apps/web/src/lib/admin/catalog.ts` `checkAddress`(`normalizeText`로 내부 연속 공백도 1칸), `validateUpdate`(정규화한 주소 ≠ 저장 주소면 patch에 넣음). API는 주소를 `strip()`만 한다(`fields.py:42`~46)
- 재현 조건: 웹 밖(API 직접, 이후 일괄 입력 등)에서 `"A  B"`처럼 연속 공백이 든 주소로 만든 마트를 웹에서 열어 이름만 고치고 저장. `address`도 `"A B"`로 함께 바뀐다
- 영향: 작다(데이터 의미는 같다). 다만 "바뀐 필드만 보낸다"는 설계와 어긋난다
- 제안: 웹 주소 정리를 API와 같게(`trim`만) 하거나, API 주소도 연속 공백을 정리하도록 계약을 맞춘다

### S3-5 · PR #13 · 문서·테스트 보강 (참고)

- `integrity.RULES`와 실제 제약 이름이 어긋나면 500이 된다(의도된 설계). 지금은 16개 모두 일치함을 확인했다. 이후 migration이 제약 이름을 바꿀 때 드러나도록 테스트 하나를 권한다: `pg_constraint`·고유 인덱스 이름 집합 ⊇ `RULES.keys()`
- seed: `supabase/seed.sql`은 `db reset`에서만 실행되고(`db push`는 기본으로 seed를 넣지 않음), `on conflict do nothing`으로 멱등이다. 테스트는 seed에 기대지 않는다(전체 통과 뒤 DB가 seed만인 것도 확인). 운영 반영 절차(T10)에 "`--include-seed` 쓰지 않음"을 한 줄 적으면 충분하다

## 중점 항목별 확인 결과 (요청 1~6)

| # | 항목 | 결과 |
|---|---|---|
| 1 | 참조 무결성 | 공개 `/stores`·`/stores/{id}`·`region` 필터·커서 모두 `s.active and r.active`. 공개 지역·카테고리 목록은 `active`만. 커서를 조작해도 필터는 서버가 다시 적용하므로 비활성 행이 드러나지 않는다(키셋 위치만 바뀜). 불변 열은 스키마·열 권한·트리거로 막힘. 키 함수 `search_path=''`, EXECUTE는 `app_api`만. 남은 점은 S3-1·S3-2·S3-3 |
| 2 | 동시성 | 같은 이름 동시 생성은 고유 인덱스로 하나만 성공(기존 테스트). 지역 비활성화 대 마트 생성은 FOR SHARE로 직렬화(재현 10회, 비활성화 커밋 뒤 생성 성공 0건). 이름 변경 경합도 같은 고유 인덱스로 막힘 |
| 3 | 오류 매핑 | 제약 이름 16개 일치, 409·422 분기와 `loc ["body", 필드]` 정확. 커서의 종류(`k`) 불일치는 400. 다만 커서 값 내용·NUL 입력이 500(S2-2) |
| 4 | 트랜잭션 | 요청당 연결 1·트랜잭션 1, `statement_timeout` 5초, 연결 실패 503. 커밋 시점은 S2-1 |
| 5 | 웹 | 서버 액션이 자원 이름·UUID·커서·필터·PATCH 허용 필드를 다시 검증한다. 토큰은 서버 안에서만(`upstreamAccessToken`으로 관리자 경로만). 커서는 URL에 없고 서버 액션 인자로만 다니며 형식 검사 후 API가 최종 판단. 확인 UI는 열릴 때 포커스 이동·닫힐 때 원래 버튼으로 복귀, 상태 알림 `role=status`·`alert`. 남은 점은 S3-4, S2-2(웹 문구) |
| 6 | seed | S3-5 |

## 반영 보류 여부와 넘길 곳 (8.3)

| 지적 | 반영 보류 사유인가 | 처리 제안 |
|---|---|---|
| S2-1 커밋이 응답 뒤 | 아니다(T06 쓰기는 커밋 실패 확률 낮음). **T07·T08 전에는 반드시** | 이 PR에서 `scope="function"` + 커밋 실패 테스트 |
| S2-2 커서·NUL 500 | 아니다(정보 노출 없음) | 이 PR에서(작은 변경) |
| S3-1 이름 키 범위 | 아니다 | claude-main 판단, T30 전 |
| S3-2 콜레이션 의존 | 아니다 | 문서·배포 점검 |
| S3-3 실효 활성 | 아니다 | T08 요청서에 규칙 명시 또는 재활성화 검사 |
| S3-4 주소 정규화 | 아니다 | 후속 |
| S3-5 문서·테스트 | 아니다 | 후속·T10 |

## 미확인

- 서버 기동·브라우저 통합(claude-1 결과 인용)
- 실제 uvicorn에서 응답 직후 요청이 커밋 전 상태를 읽는 창의 크기(S2-1은 최소 앱으로 실행 순서만 확인)
- 운영 DB 콜레이션·ICU 버전


---

## 재리뷰 1회차 (2026-12-11, API `0e7a7c8` · 웹 `8cfc041`)

**판정: 통과.** 반영 보류 사유가 없다. 1차 지적 7건의 해제 조건이 모두 충족됐다. 새 결함은 S3 참고 2건뿐이다.

### 검증

| 항목 | 결과 |
|---|---|
| API 전체(실제 DB·Auth, claude-2 `0e7a7c8`) | **823 통과** |
| 웹 `vitest run`(claude-1 `8cfc041`) | **198 통과** |
| 재현 4건(임시 테스트, 기존 `api` 픽스처) | 아래 표 |
| 적용된 키 함수 | DB의 `pg_get_functiondef`가 새 정의(NFKC → `\s+` 접기 → `btrim` → `lower`, `collate pg_catalog.pg_c_utf8`)와 같음. PG 17.12, `pg_c_utf8` provider `b`(builtin) |
| 정리 | regions 1·stores 0·categories 8(seed만), auth.users 0, 테스트 역할 0. 커밋 실패 주입용 함수·트리거 0. `ddooby_api_me`는 건드리지 않음. 두 worktree 깨끗 |

### 1차 지적 해제 확인

| 1차 지적 | 해제 | 근거 |
|---|---|---|
| S2-1 커밋이 응답 뒤 | **해제** | `connection.py:63` `Depends(get_db, scope="function")`. 테스트가 지연 제약 트리거로 커밋 실패를 주입해 503·행 0건을 확인하고, 쿼리 실패도 확인한다(`test_failure_at_commit_or_query_is_503_and_nothing_saved`). 201을 받은 시점에 커밋돼 있음도 확인한다(`test_success_response_means_committed`). 계약에 "응답은 커밋 뒤" 명시 |
| S2-2 커서·NUL 500 | **해제** | 커서가 `{"k","id"}`로 바뀌어 정수·문자열 키가 없어졌다. 재현 결과 아래 8종 모두 **400**: 구형식(`v`), 없는 id, NUL id, 여분 키, 정수 id, 다른 표의 id(지역 id를 마트 커서로), 중괄호 UUID, JSON 아님. 이름 NUL·U+200B·짝 없는 서로게이트는 **422** `loc ["body","name"]` |
| S3-1 이름 키 범위 | **해제** | 재현: `ＯＯ마트` 201 뒤 `OO마트` **409**. U+200B는 입력 단계에서 422. DB 키 단독으로도 변형을 잡는 테스트가 있다(`test_db_name_key_catches_variants_outside_api`) |
| S3-2 콜레이션 의존 | **해제** | 키 계산을 `pg_c_utf8`(PostgreSQL 내장 유니코드 표)로 고정해 DB 기본 ICU·OS와 무관해졌다. 남은 의존은 PG 메이저 버전뿐이고 schema.md에 절차가 있다. 운영 PG17 여부는 배포 점검(claude-main 지정) |
| S3-3 실효 활성 | **해제(문서 경로)** | schema.md·계약에 규칙 기록 확인. T08 요청서 반영은 claude-main 몫 |
| S3-4 웹 주소 정규화 | **해제** | 웹 `trimText`(앞뒤만), 테스트에 "이름만 고치면 안쪽 연속 공백 주소를 보내지 않는다" 추가 |
| S3-5 RULES 검사 | **해제** | `test_integrity_rules_name_real_constraints` |
| (1차 codex 쪽 null loc) | 확인 | `PATCH regions {"active": null}` → 422 `loc ["body","active"]` |

### 수정으로 새로 생긴 점

#### RR1-1 (S3) · PR #13 · 커서 행의 이름이 바뀌면 **공개** 목록도 그 뒤 행들을 건너뛴다

- 위치: `apps/api/app/modules/store/service.py:16`~23(`_after`가 커서 id로 **현재** 이름을 다시 읽음), `docs/api/contract.md` 4절("관리 화면에서 허용")
- 재현(실제 DB, 같은 지역에 마트 6개 `가`~`바`, limit 2):
  1. 첫 쪽을 받는다(`가`·`나`)
  2. 관리자가 `나`를 `하`로 바꾼다
  3. 다음 쪽을 요청하면 `하` 뒤부터 시작해 바로 끝난다
  - 결과: 순회가 `['가','나']`로 끝나고 `다`~`바` **4개가 빠졌다**
- 영향: 계약은 이 동작을 "관리 화면에서 허용"으로 적었지만, 같은 커서 방식이 공개 `/stores`에도 쓰인다. 확률은 낮다(마트 이름 변경은 드물고 순회 중이어야 함). 대신 생기면 소비자 목록이 조용히 짧아진다. 데이터 손상은 없고 새로 고치면 회복된다
- 제안(택1, claude-main 판단): (a) 계약 4절 문구를 "공개 목록도 같다"로 고치고 수용 (b) 공개 커서만 정렬 키를 함께 담는다(공개 마트 이름은 공개 정보이고 100자 상한이라 길이 문제는 다시 계산 필요) (c) 커서 행의 현재 키가 발급 때와 다르면 400으로 처음부터 다시 받게 한다(발급 키의 해시를 커서에 넣음). 지금 반영을 막을 사유는 아니다

#### RR1-2 (S3) · PR #13 · 공개 커서가 "이 UUID의 마트가 있는가"를 알려 준다 (참고)

- 재현: 공개 `/stores`에 다른 지역 마트 id나 비활성 지역 마트 id로 만든 커서 → 200(위치로만 쓰고 행은 드러나지 않음). 없는 id → 400
- 영향: UUID를 미리 알아야 하므로 사실상 없음. 비활성 행의 내용은 드러나지 않는다. 기록만 한다

### 그 밖에 확인한 것

- `scope="function"`의 영향: 앱에 `StreamingResponse`·`BackgroundTasks`·다른 `yield` 의존성이 없다. 응답 모델은 엔드포인트 안에서 이미 읽은 행으로 만들어지므로 연결을 닫은 뒤 직렬화돼도 문제없다. 관리자 판정(`require_admin`)은 자체 연결이라 무관하다. 커밋 뒤 응답 직렬화가 실패하면 500인데 데이터는 저장된 상태가 된다. 구조상 피할 수 없고, 행을 그대로 모델로 바꾸는 현재 코드에서는 일어날 경로가 없다
- 커서 행이 비활성화된 경우: 위치로만 쓰이므로 이어서 정상 진행한다(재현: `다`·`라`)
- migration 파일을 같은 이름으로 수정한 점: T06이 아직 main에 없고, 공유 DB는 claude-2가 재적용해 새 정의와 일치한다. 병합 뒤에는 수정하지 않는다는 기존 규칙만 지키면 된다
- 웹: `reloadAction`이 `count`를 정수·0 이상으로 검사하고 최대 1,000개(100개씩 10번)로 제한한다. 필터·지역 id·자원 이름도 다시 검사한다. 공백 집합을 Python `\s`와 맞췄고, `\p{Cc}\p{Cf}\p{Cs}`(u 플래그)로 거른다. 짝 맞은 4바이트 문자는 허용한다(테스트)

### 반영 보류 여부

없음. RR1-1·RR1-2는 S3 참고다. 재리뷰 2회차는 필요 없다고 본다.


---

## 재리뷰 2회차 (마지막, 2026-12-11, API `bd566fe` · 웹 `e6a2a2c`·`0082c1e`)

**판정: 지적 있음 — 반영 보류 아님.**

- 재리뷰 1회차 지적(RR1-1, RR1-2)은 해제됐다
- 커서를 정렬 키 방식으로 되돌리면서 1차 S2-2와 같은 종류의 결함이 한 경로로 다시 생겼다(RR2-1, S2). 공개 경로에서 인증 없이 500이 나지만 정보 노출·데이터 영향은 없다. 그래서 반영 보류 사유(8.3)에는 해당하지 않는다
- 수정은 한 줄이다. 마지막 회차라 다시 리뷰하지 않고, 아래 해제 조건을 claude-main이 테스트 실행으로 확인하는 것으로 충분하다고 본다

### 검증

| 항목 | 결과 |
|---|---|
| API 전체(실제 DB·Auth, claude-2 `bd566fe`) | **838 통과** |
| 웹 `vitest run`(claude-1 `e6a2a2c`) | **204 통과** |
| 재현 2건(임시 테스트, 기존 `api` 픽스처) | 아래 |
| 정리 | regions 1·stores 0·categories 8(seed만), auth.users 0, 테스트 역할 0. `ddooby_api_me`는 건드리지 않음. 두 worktree 깨끗 |

### 재리뷰 1회차 지적 해제

| 지적 | 해제 | 근거 |
|---|---|---|
| RR1-1 순회 중 이름 변경 시 누락 | **해제** | 커서가 발급 시점 정렬 키를 담는다. 재현(마트 6개, limit 2, 첫 쪽 뒤 `나`→`하`): 순회 결과가 `가 나 다 라 마 바 하`로 누락 없음(바뀐 행은 새 위치에서 한 번 더 보이는 것이 표준 keyset 동작) |
| RR1-2 id 존재 노출 | **해제** | 커서로 DB를 조회하지 않는다. 없는 id 커서는 200 |

### 이번 수정으로 생긴 점

#### RR2-1 (S2) · PR #13 · 커서 문자열 키에 짝 없는 서로게이트가 있으면 500 (공개 경로, 인증 없음)

- 위치: `apps/api/app/core/cursor.py` `_check`(`expected == "str"`일 때 길이와 `\x00`만 본다)
- 재현(실제 DB):
  - `GET /api/v1/stores?cursor=<base64url('{"k":"stores","v":["\ud800","<uuid>"]}')>` → **500 INTERNAL_ERROR**
  - 관리자 `GET /admin/categories`에 `{"k":"admin-categories","v":[1,"\udfff","<uuid>"]}` → **500**
  - JSON의 `\ud800` 이스케이프가 Python에서 짝 없는 서로게이트 문자열이 되고, psycopg가 이를 UTF-8로 보낼 수 없어 실패한다. 입력 필드는 Cs를 422로 막지만(1회차 해제 항목) 커서 경로에는 같은 검사가 없다
- 영향: 1차 S2-2와 같다. 누구나 공개 경로에서 500을 반복해 낼 수 있다. 응답·로그로 내부 정보는 새지 않는다
- **해제 조건**(병합 전):
  1. `_check`의 `str` 분기에서 서로게이트(U+D800~U+DFFF)가 있으면 400. 예: `"\x00" not in value and not any("\ud800" <= ch <= "\udfff" for ch in value)`. 또는 `value.encode("utf-8")`의 `UnicodeEncodeError`를 400으로 바꾼다
  2. 조작 커서 테스트에 위 2종(공개 `stores`, 관리자 `admin-categories`)을 추가해 400을 확인한다
  3. 확인 방법: claude-main이 API 테스트를 실행해 통과하면 해제. 별도 재리뷰는 필요 없다

#### 그 밖에 확인한 것 (지적 아님)

- 다른 조작 커서: 1,025자 → 400, `sort_order` 실수(`1.0`)·범위 밖(`100000`) → 400, 없는 id → 200(위치만 씀)
- 문자열 키의 제어 문자(`\u0007`) → 200. DB가 받는 문자이고 위치로만 쓰여 문제없다
- 중복 키 JSON(`{"k":..,"k":..}`)은 마지막 값을 쓰는데, 종류가 같으면 200이다. 결과가 같으므로 문제없다
- 웹: `CURSOR_MAX` 1024가 계약과 같다. `focusAfterReload`는 대상이 남았으면 그대로 두고, 없으면 같은 자리 다음 행 → 이전 행 → 마지막 행 → 등록 버튼 순으로 포커스한다. 빈 목록도 처리한다(테스트 6건). 필터 밖으로 빠진 경우와 정렬로 밀려난 경우의 문구를 구분한다
- 계약 5.1의 503 문구(거부와 응답 유실 구분)는 1차 S2-1 설계와 맞다

### 반영 보류 여부

없음. RR2-1은 S2이며 병합 전 수정을 권한다. 해제 조건은 위와 같다.
