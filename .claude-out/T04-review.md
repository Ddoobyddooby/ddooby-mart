통과 (재리뷰 2, `4ac5847`. 반영 보류 사유 없음. 남은 S3 참고 3건은 T08·T17 넘김 — 맨 아래 "재리뷰 2" 절)

# T04 독립 리뷰 · PR #10 (듀얼 검증 중 claude-review 몫)

> 아래 "판정"~"미확인"은 1차 리뷰(`07e97cd`) 기록이다. 최신 판정은 문서 끝 "재리뷰 1"을 본다.

- 대상: 브랜치 `feat/T04-db-schema` 커밋 `07e97cd`, 기준 main `8ceb545`. `supabase/migrations/20261211090000_t04_domain_schema.sql`, `apps/api/app/db/schema.py`, `apps/api/tests/db/**`, `docs/db/schema.md`, `docs/DEVELOPMENT.md`, `.env.example`, SPEC 6절·`docs/api/contract.md` 1.1 변경
- 방식: 듀얼(WORKFLOW 8.8, DB 변경). codex-main 결과(`.codex-out/T04-review.md`)는 읽지 않았다
- 작성: claude-review · 2026-12-11

## 판정

**반영 보류 아님.** S0·S1은 없다. S2 3건, S3 6건이다.

- 사용자 결정(금액 0 < x ≤ 99,999,999, 정상가 ≥ 판매가, 철회 = 최종)과 claude-main 결정(전용 스키마 `app`, `app_api`, NaN 거부, 복합 FK 3종, GTIN-14 + 체크섬)이 migration·상수·테스트에 맞게 들어갔다
- 권한 구성이 견고하다. anon·authenticated·service_role·PUBLIC은 스키마 USAGE부터 없고, 실행 역할은 실제 로그인으로 검증했다. 트리거 함수는 `search_path = ''`이고 SECURITY DEFINER가 아니다
- 다만 S2 3건은 모두 "가격 이력의 의미를 실행 역할이 사후에 바꿀 수 있다"는 같은 종류의 빈틈이다. T06~T08이 이 스키마 위에 API를 만들기 전에, 아직 어디에도 반영되지 않은 지금 migration을 고치는 것이 가장 싸다

## 검증한 것

| 항목 | 결과 |
|---|---|
| DB 테스트 독립 실행: `TEST_DATABASE_URL=…54322 uv run pytest tests/db` (claude-2 worktree, 캐시·바이트코드 쓰기 끔) | 392 통과 · 3 건너뜀(Data API). Data API 변수를 넣고 따로 돌린 `-k data_api` 4 통과 |
| 실행 뒤 흔적 | `app.price_records` 0행, `app.regions` 0행, `ddooby_api_test_*` 역할 0개, `t04-%` auth 사용자 0명. worktree `git status` 깨끗 |
| 아래 S2·S3 재현 | 모두 공유 DB에서 **롤백한 트랜잭션** 안에서만 했다. `app_api`를 받은 임시 NOLOGIN 역할로 `SET ROLE`해서 실행 역할 권한으로 확인. 롤백 뒤 행 0·임시 역할 0 확인 |
| 미실행 | `db:reset` 반복·스키마 덤프 비교·`db diff`는 금지 범위라 다시 하지 않았다(claude-2·claude-main 결과를 인용만 한다) |

## 지적 사항

### S2-1 · 실행 역할이 참조 대상 행을 바꿔 가격 이력의 의미를 사후에 바꿀 수 있다 (BR-001·BR-008)

- 위치: migration `:518`~521(`grant select, insert, update on … app.products, app.store_products, app.promotions`), `:251`~270, `:295`~320. `docs/db/schema.md:112`
- 재현(롤백 트랜잭션, 실행 역할 권한):
  1. 마트 S·상품 X의 `store_products` 행에 PROMOTION 가격 1건을 넣는다
  2. `update app.store_products set product_id = <상품 Y> where id = <그 행>` → **성공**. 그 가격 이력 전체가 상품 Y의 이력으로 바뀌었다(조회 결과 `remapped|Y`)
  3. `update app.promotions set valid_until = '2026-12-31 00:00+09'` → **성공**. 이미 붙은 행사 가격의 유효 기간이 사후에 늘어났다. `source_id`도 같은 권한으로 바꿀 수 있다(BR-013 출처 변경)
  4. `update app.products set quantity = 1000` → 성공(규격 변경. 가격 행은 자기 수량을 가지므로 영향은 2·3보다 작다)
- 영향: `price_records`는 트리거로 불변인데, 그 행이 가리키는 `store_products.product_id`와 `promotions`의 기간·출처는 실행 역할이 자유롭게 바꾼다. 마트별 상품을 다른 상품으로 다시 매핑하는 실수 한 번이면 두 상품의 비교·통계가 동시에 틀어지고(BR-001), 원래 기록이 무엇이었는지도 남지 않는다(BR-008). `price_records` 쪽 복합 FK는 `store_id`만 지키고 `product_id`는 지키지 않는다
- 제안:
  - `store_products`: 표 단위 UPDATE 대신 열 단위 `grant update (store_label, active)`. 매핑을 바꿔야 하면 새 `store_products` 행을 만든다
  - `promotions`: 가격이 붙은 뒤 `store_id`·`source_id`·`valid_from`·`valid_until` 변경을 막는다(열 단위 grant로 `title`·`description`·`active`만 열거나, 참조된 행이면 거부하는 트리거). 기간 정정이 필요하면 새 행사로 등록하는 정책을 문서화한다
  - `products`: 최소한 `group_id`·`product_type`은 열 단위로 막는 것을 검토(규격 수정 허용 여부는 T07에서 정하더라도 T04 문서에 명시)
  - 테스트: 실행 역할로 위 UPDATE가 `42501`(또는 트리거 제약 이름)로 거부되는지

### S2-2 · `published_at`이 NULL 허용인데 수정 불가라, NULL로 들어간 가격은 영원히 공개할 수 없고 멱등성 키도 소모된다 (BR-005·BR-018)

- 위치: migration `:343`(`published_at timestamptz`, 기본값·NOT NULL 없음), `:432`~437(철회 열 외 모든 열 불변), `:524`~525. `docs/db/schema.md:82`
- 재현(롤백 트랜잭션, 실행 역할): `published_at`을 생략하고 가격을 넣으면 NULL로 저장된다. 이어서 `update … set published_at = now()` → `permission denied for table price_records`(열 권한 없음). 소유자로 해도 트리거 `price_records_immutable`이 막는다
- 영향:
  - 공개 흐름이 "공개 시점에 INSERT"인지 "INSERT 후 공개"인지 정해지지 않았는데, 스키마는 두 번째를 원천적으로 막으면서도 NULL을 허용한다. T08 직접 입력 코드가 `published_at`을 빠뜨리면 그 행은 비공개로 영원히 남고, 같은 `idempotency_key`로 재시도해도 `23505`라 올바른 행을 다시 만들 수 없다(재시도 경로가 막힘)
  - 미공개 행을 가리는 일은 전적으로 조회 쪽 `published_at is not null` 필터에 달려 있다(BR-005). 필터를 하나 빠뜨리면 비공개 행이 통계에 섞인다
  - `published_at`에 미래·과거 임의 시각도 넣을 수 있다
- 제안(둘 중 하나를 T04에서 정한다):
  - A. T04~T16 동안 가격 행은 공개 시점에만 만든다 → `published_at timestamptz not null default now()`(필요하면 `published_at >= created_at` 같은 범위 CHECK). T17이 검수 흐름을 붙일 때 새 migration으로 완화
  - B. "NULL → 값" 한 번 전이만 허용 → 트리거 비교 대상에서 `published_at`을 빼고 `old.published_at is null` 조건을 두며, 열 권한 `update (published_at)` 추가
  - 어느 쪽이든 테스트와 `schema.md` 4절·7절(T09 "미공개 제외")에 명시

### S2-3 · 시각·행위자 기록 열을 실행 역할이 임의 값으로 쓸 수 있다 (BR-008 감사 이력)

- 위치: migration `:347`(`created_at` 기본값만), `:348`(`revoked_at`), `:525`(철회 열 UPDATE 권한), `:439`~444(철회 검사에 시각 범위 없음)
- 재현(롤백 트랜잭션, 실행 역할): `created_at = '2000-01-01'`로 INSERT 성공. 이어서 `revoked_at = '1999-01-01'`(생성보다 이전)로 철회 성공 → `revoked_at|1999-01-01 00:00:00+00|2000-01-01 00:00:00+00`
- 영향: 정정·철회 이력의 "언제"가 서버 시각이 아니라 호출자가 보낸 값이 된다. `audit_logs`가 T19로 미뤄진 상태라 T08~T18 사이에는 이 열들이 유일한 감사 기록이다. `created_by`·`revoked_by`도 임의의 활성/비활성 관리자 id를 넣을 수 있는데, 이는 API가 JWT의 관리자로 채우는 책임(T05·T08)이라 DB에서는 기록만 한다
- 제안: `created_at`은 INSERT 열 권한에서 빼거나 BEFORE INSERT 트리거에서 `new.created_at := now()`로 덮는다(기존 `price_records_guard_insert`에 한 줄). `revoked_at`도 UPDATE 트리거에서 `now()`로 덮거나 `revoked_at >= created_at` CHECK. 다른 표의 `created_at`도 같은 방식 검토(`updated_at`은 이미 트리거로 덮는다). 테스트: 실행 역할이 보낸 과거 값이 무시되거나 거부되는지

### S3-1 · 함수 기본 권한 회수가 동작하지 않는데 문서·주석·테스트는 막혀 있다고 본다

- 위치: migration `:527`~534, `docs/db/schema.md:122`, `tests/db/test_privileges.py:150`~158
- 재현(롤백 트랜잭션): `pg_default_acl`에 `app` 스키마 항목이 0건이다. `create function app.t04_review_probe() …` 직후 `proacl`은 NULL(내장 기본값 = PUBLIC EXECUTE)이고 `has_function_privilege('anon', 'app.t04_review_probe()', 'EXECUTE')` = **true**
- 원인: PostgreSQL은 스키마 단위 `ALTER DEFAULT PRIVILEGES … REVOKE`로 전역 기본값(함수 EXECUTE to PUBLIC)을 거둘 수 없다. 표·시퀀스는 원래 전역 기본값이 소유자 전용이라 해당 없다
- 영향: 지금은 anon에 `app` USAGE가 없어 호출할 수 없으므로 실제 노출은 없다. 그러나 이후 migration이 `app`에 SECURITY DEFINER 함수를 만들고 USAGE가 어떤 경로로든 열리면 그대로 실행 가능하다. 테스트 `test_default_privileges_do_not_grant_public_roles`는 `pg_default_acl`만 봐서 이를 잡지 못한다
- 제안: 주석·문서를 사실대로 고친다("새 함수는 migration마다 `revoke execute … from public`"). 전역으로 막으려면 `alter default privileges for role postgres revoke execute on functions from public`(스키마 지정 없이)도 선택지지만 다른 스키마에 영향을 주므로 claude-main 판단. 테스트는 기존 `test_no_privileges_for_public_roles_in_catalog`처럼 실제 함수의 `acldefault`까지 보는 방식이 이미 있으니, "새 함수 추가 시 이 테스트가 잡는다"는 점을 문서에 적으면 충분하다

### S3-2 · 동시성 테스트가 잠금의 필요성을 증명하지 못한다 (거짓 통과 가능성)

- 위치: `tests/db/test_concurrency.py:81`~103, 165~200, migration `:465`~476
- 내용: X4는 두 트랜잭션이 실제로 겹쳤는지 확인하지 않고, 마지막 단언 `winners <= {"revoke", "correct"}`는 항상 참이다. 겹치지 않고 순서대로 실행돼도 테스트는 통과한다. 그런데 `price_records_guard_insert`의 `FOR UPDATE`는 꼭 필요하다(없으면 정정 INSERT의 FK 검사는 `FOR KEY SHARE`만 잡고, 철회 UPDATE는 비키 열이라 `FOR NO KEY UPDATE`라서 서로 막지 않는다 → 철회된 원본에 정정이 붙는 상태가 가능). 누군가 이 잠금을 지워도 X4가 실패한다는 보장이 없다
- 제안: 순서를 고정한 결정적 테스트를 하나 더한다. 연결 1이 정정 INSERT 후 커밋하지 않고 대기 → 연결 2의 철회를 스레드로 시작 → `pg_stat_activity`에서 연결 2가 `wait_event_type = 'Lock'`인지 확인 → 연결 1 커밋 → 연결 2가 `price_records_revoke_not_superseded`로 실패. 반대 순서도 같은 방식. X1·X2도 같은 보강을 하면 좋지만 UNIQUE 인덱스는 잠금 없이도 결정적이므로 X4가 우선

### S3-3 · MULTIBUY·정상가의 "수량" 의미가 열 주석만으로는 두 가지로 읽힌다

- 위치: migration `:409`~412, `docs/db/schema.md:75`~77
- 내용: `sale_price`는 "buy_count개를 살 때 내는 금액", `regular_price`는 "같은 수량을 정상가로 살 때 금액", `quantity`는 "이 가격이 적용되는 수량"이다. 1+1(1,000원)에서 정상가의 "같은 수량"이 산 수량(1개 → 1,000원)인지 받는 수량(2개 → 2,000원)인지, `quantity`가 낱개 내용량인지 묶음 전체인지 정해져 있지 않다. 정상가 ≥ 판매가 CHECK가 이미 걸려 있어서 해석에 따라 입력이 거부되거나 할인율 0이 된다
- 제안: T04 문서에 한 줄로 고정한다. 예: "`quantity`·`pack_count`는 낱개 1개의 내용량, 받는 총량 = `quantity × pack_count × (buy_count + free_count)`(MULTIBUY 외에는 ×1), `regular_price`는 받는 총량을 정상가로 살 때 금액". 계산은 T09지만 입력 규칙은 T08 전에 정해져야 한다

### S3-4 · 정정 체인의 최신본이 철회됐을 때의 해석을 T09에 넘기는 기록이 없다

- 위치: `docs/db/schema.md:95`, 136, SPEC 6절 변경
- 내용: "이미 정정된 원본은 철회 불가, 최신 정정본을 철회" 판단은 불변 이력·사용자 결정(철회 = 최종)과 일관되고 타당하다. 다만 그 결과 P1(정정됨, 철회 안 됨) ← P2(철회됨) 체인이 남는다. T09가 "철회 안 된 행 = 유효"로만 거르면 P1이 다시 현재 가격으로 살아난다
- 제안: `schema.md` 7절 T09 행에 "정정된(다른 행이 `supersedes_id`로 가리키는) 행은 철회 여부와 관계없이 현재 가격이 아니다. 체인 최신본이 철회되면 체인 전체가 철회된 것이다(이전 버전으로 돌아가지 않는다)"를 적는다

### S3-5 · 같은 마트 일치 규칙이 출처와 행사 기간에는 적용되지 않는다

- 위치: migration `:274`~290(`price_sources.store_id` NULL 허용), `:295`~320, `:325`~397
- 내용: (a) 마트 B로 기록된 `price_sources`를 마트 A의 가격·행사에 붙일 수 있다. (b) PROMOTION 가격 행의 `valid_from`·`valid_until`이 연결된 행사의 기간 밖이어도 된다. 어느 쪽 기간이 기준인지(행사 vs 가격 행) 정해지지 않았다
- 제안: (a)는 출처가 마트 전용이면 복합 FK 또는 문서로 "출처 `store_id`는 참고값"이라 명시. (b)는 T08·T09에서 기준을 정하고 `schema.md` 7절에 넘김 항목으로 추가

### S3-6 · 매장 내 바코드(GS1 제한 유통 번호)가 전역 UNIQUE 바코드로 들어갈 수 있다

- 위치: migration `:221`~236
- 내용: 마트가 자체로 붙이는 매장 내 코드(EAN-13 첫 자리 2, 정규화 후 `02…`, 중량·가격 포함형 등)는 마트마다 같은 번호가 다른 상품을 가리킬 수 있다. 지금 스키마는 이를 일반 GTIN처럼 전역 UNIQUE로 받으므로, 한 마트의 코드가 다른 마트 스캔에서 엉뚱한 상품으로 매칭될 수 있다(BR-001, 특히 FRESH)
- 제안: T04에서 막을 필요는 없다. T07 넘김 항목에 "제한 유통 번호(GTIN-13 prefix 2, UPC number system 2·4) 처리 — 거부하거나 마트별 코드로 분리"를 추가

## 요청서 6번 세부 판단에 대한 의견

| 항목 | 의견 |
|---|---|
| MULTIBUY 열 설계(`buy_count`·`free_count` + 짝 CHECK) | 적절. 다른 타입에서 둘 다 NULL 강제도 좋다. 의미 정의만 S3-3 보완 |
| 단위 코드(g·kg·mL·L·ea·bunch·net·pack, 기준 단위 g·mL·ea) | 적절. 라면 "봉"은 `ea`로 표현됨을 `schema.md` 단위 설명에 한 단어 추가하면 혼동이 줄어든다 |
| `idempotency_key` 형식 `^[A-Za-z0-9._:-]{8,128}$`, 대소문자 구분 | 적절. 테스트가 공백·전각·길이 경계를 본다 |
| 정상가 양수 CHECK 생략 | 타당. `regular_price >= sale_price`와 `sale_price > 0`이 NULL이 아닌 정상가의 양수를 보장하고, 테스트가 0·-1을 그 제약 이름으로 확인한다 |
| `published_at` 불변 | 불변 자체는 좋지만 NULL 허용과 함께라서 S2-2 |
| `.env.example` 자리표시자 | 방향 적절(`postgres` 접속 금지 안내). 다만 이제 로컬 역할을 만들기 전에는 `/health/ready`가 503이 되므로, DEVELOPMENT 2절 "처음 받았을 때" 순서에도 역할 생성 단계를 한 줄 넣는 것을 권한다 |

## 잘된 점 (회귀 방지용 기록)

- 모든 실패 케이스가 기준 행에서 한 필드만 바꾸고 **SQLSTATE + 제약 이름**으로 단언한다(`helpers.violates`). 트리거 오류에도 `CONSTRAINT` 이름을 붙여 같은 방식으로 단언한다
- 무결성 케이스를 migration 역할과 실제 로그인한 실행 역할 양쪽에서 돌린다(`db` 픽스처 매개변수화)
- 카탈로그 테스트가 자동 이름 제약, CASCADE FK, FK 선행 인덱스, `timestamp without time zone`, 상수↔CHECK 일치를 잡는다
- 역할 생성 블록이 재실행에 안전하고, 기존 역할에 위험 속성이 있으면 migration을 실패시킨다
- `collection_item_id`를 지금 만들지 않고, `created_by`·`revoked_by`·`revoke_reason`을 T04에 넣었다(사전 전략 5절 반영)

## 해제 조건

반영 보류가 아니므로 해제 조건은 없다. S2 3건은 병합 전 이 PR에서 고치기를 권고한다(아직 어떤 환경에도 반영되지 않은 migration이라 파일 수정이 가장 싸다). 병합 후 고치면 새 migration이 필요하다. S2·S3 수정 확인은 WORKFLOW 8.8대로 claude-main이 diff로 한다.

## 미확인

- `db:reset` 반복 적용·스키마 덤프 비교·`db diff`: 금지 범위라 직접 하지 않았다(claude-2·claude-main 결과 인용)
- 운영(cloud) Supabase의 기본 권한·`postgres` 속성, 풀러 로그인 역할 형식(문서 8절과 같음)
- 대규모 데이터에서 `price_records_guard_update`의 `exists` 검사·`FOR UPDATE` 비용(현재 `supersedes_id` UNIQUE 인덱스로 충분할 것으로 추정, 측정 안 함)

## 재리뷰 1

- 대상: `07e97cd` → `f0a4540` (`b44d8ad` fix, `f0a4540` docs). 2026-12-11 · claude-review. codex-main 결과는 읽지 않았다
- 판정: **통과.** 1차 S2 3건과 S3 6건은 모두 해소되었거나 정해진 태스크로 넘겨졌다. 수정으로 생긴 S0~S2 회귀는 없다. 아래 S3 참고 4건은 반영을 막지 않는 후속 기록이다

### 검증

| 항목 | 결과 |
|---|---|
| DB 테스트 전체(Data API 변수 포함): `TEST_DATABASE_URL=… TEST_SUPABASE_URL=… TEST_SUPABASE_PUBLISHABLE_KEY=… uv run pytest tests/db` (claude-2 worktree, 캐시·바이트코드 쓰기 끔) | **455 통과**, 건너뜀 0 |
| 실행 뒤 흔적 | `app.price_records`·`app.regions` 0행, 테스트·탐침 역할 0개, 테스트 auth 사용자 0명, worktree `git status` 깨끗 |
| 1차 재현 조건 재실행 | 1차와 같은 방법(롤백 트랜잭션, `app_api`를 받은 임시 역할로 `SET ROLE`). 결과는 아래 표 |
| 전역 기본 권한 부작용 탐침 | 롤백 트랜잭션에서 `public` 함수 생성, `pg_trgm`·`unaccent` 확장 생성 후 역할별 EXECUTE 확인 |
| 미실행 | `db:reset` 반복·덤프 비교·`db diff`(금지 범위. claude-2·claude-main 결과 인용) |

### 1차 지적 해소 확인

| 1차 지적 | 재현 조건 그대로 다시 실행한 결과 | 판단 |
|---|---|---|
| S2-1 참조 대상 변경 | `store_products.product_id` UPDATE → `permission denied`. `promotions.valid_until`·`source_id` UPDATE → `permission denied`. 소유자도 트리거 `*_immutable_columns`로 거부(테스트 `test_owner_cannot_*`). `store_label`·`active`, `title` 수정은 성공 | 해소. `products`의 `group_id`·규격은 T07 넘김으로 문서화(`schema.md` 7절) — 수용 |
| S2-2 `published_at` NULL | 명시적 NULL → `published_at must be the server time now()` 거부. 생략하면 `now()`로 채워짐 | 해소 |
| S2-3 시각 위조 | `created_at = '2000-01-01'` INSERT 거부(`price_records_created_at_server_time`). `revoked_at = '1999-01-01'` 철회 거부(`…_revoked_at_server_time`) | 해소 |
| S3-1 함수 기본 권한 | 전역 `pg_default_acl`이 `{postgres=X/postgres}`로 바뀌었다. 새 함수에 PUBLIC EXECUTE가 없음을 테스트가 invoker·definer 둘 다 확인 | 해소(부작용은 아래 S3-R1) |
| S3-2 X4 거짓 통과 | 결정적 테스트 추가: `pg_stat_activity`에서 뒤 트랜잭션의 `wait_event_type = 'Lock'`을 확인한 뒤 앞을 커밋. 세 격리 수준 × 두 순서. 무작위 X4도 `(True, True)` 상태를 직접 금지 | 해소. `FOR UPDATE` 제거 시 실패한다는 claude-2 실험 기록도 근거로 충분 |
| S3-3 MULTIBUY 수량 | 정상가 = 산 수량(`buy_count`) 기준, 총수령량 = `quantity × pack_count × (buy_count + free_count)`로 고정 | 해소. 정상가 ≥ 판매가 CHECK와도 모순 없음(1+1에서 `regular = sale` 허용) |
| S3-4 체인 최신본 철회 | `schema.md` 7절 T09 행에 "정정된 기록은 현재 가격이 아니고 원본이 되살아나지 않는다" 추가. `superseded_at`으로 조회도 쉬워졌다 | 해소 |
| S3-5 출처·행사 마트 | 출처 마트 강제(`price_sources_store_required`, `*_source_store_match`) 구현. 가격-행사 기간 불일치는 T08 넘김 | 해소 |
| S3-6 매장 내 바코드 | T07 넘김에 기록 | 해소 |

### claude-2 대안 선택의 타당성

1. **정정 대상 "먼저 존재"(커밋 여부 무관)** — 타당하다. 순환이 생기려면 두 행이 서로를 먼저 존재한 대상으로 가져야 하는데, BEFORE 트리거가 삽입 시점에 대상을 찾으므로 정정 그래프가 삽입 순서를 따른다. 한 문장 안의 상호 정정은 앞 행에서 거부되고(테스트 `test_single_statement_mutual_corrections_rejected`), 같은 트랜잭션 안의 정정은 정상 흐름이라 허용하는 것이 맞다. "커밋된 행만"은 트랜잭션 안에서 판정할 방법도 없다
2. **행사 기간·출처·마트 "항상 불변"** — 타당하다. "가격 연결 뒤에만 불변"은 연결 직전·직후 경합을 다시 다뤄야 한다. 잃는 것은 아래 S3-R2의 운영 흐름 하나뿐이다
3. **`superseded_at` 열과 `app_api` UPDATE 권한** — 안전하다. 직접 설정은 정정 행이 없으면 `price_records_superseded_requires_correction`, 이미 표시된 행이면 같은 제약으로 거부된다(NULL로 되돌리기 포함, 재현 확인). 철회 검사를 `exists` 대신 같은 행의 열로 바꾼 덕분에 REPEATABLE READ·SERIALIZABLE에서도 쓰기 충돌(40001)이 보장된다. 1차 설계보다 낫다

### S3 참고 (비차단, 후속 태스크 기록용)

**S3-R1 · 전역 함수 기본 권한 변경은 `app` 밖에도 적용된다 (T05 넘김 권장)**
- 위치: migration `:42`~47, `docs/db/schema.md` 6절
- 탐침 결과: `postgres`가 `public`에 만든 함수는 Supabase 스키마 단위 기본 권한 덕분에 anon·authenticated·service_role은 여전히 실행할 수 있다. 그러나 `supabase_auth_admin`·`authenticator`·`supabase_storage_admin`은 이제 실행할 수 없다(이전에는 PUBLIC으로 가능). `pg_trgm`·`unaccent` 같은 확장 함수는 `supabase_admin` 소유라 영향이 없다(T07 검색에 지장 없음)
- 영향: T05에서 Supabase Auth hook(예: custom access token hook으로 관리자 claim 추가)을 `public` 함수로 만들면 `supabase_auth_admin`에 EXECUTE를 명시해야 동작한다. Supabase 공식 안내도 명시 grant를 요구하므로 큰 위험은 아니지만, "실패 원인이 이 전역 설정"임을 알기 어렵다
- 제안: `schema.md` 6절 또는 T05 넘김에 "`public` 함수를 Supabase 내부 역할(`supabase_auth_admin` 등)이 호출하면 EXECUTE를 명시한다" 한 줄 추가

**S3-R2 · 기간 불명 행사를 나중에 확정하는 흐름이 문서에 없다**
- 위치: `docs/db/schema.md` 3절 `promotions` 행, SPEC 6절 "기간 불명 행사는 … 유효 기간 확인 전 현재 행사에서 제외"
- 내용: 기간이 NULL인 행사는 나중에 기간을 넣을 수 없다(항상 불변). 새 행사를 만들어야 하고, 이미 붙은 가격은 `promotion_id`를 바꿀 수 없으니 각 가격을 새 행사로 **정정**(supersedes)해야 한다. 문서는 "새 행사를 만들고 기존 행사를 비활성화"까지만 적고 가격 정정 단계는 없다
- 제안: T08 넘김에 "행사 기간 확정 = 새 행사 + 연결된 가격 각각 정정 + 기존 행사 비활성화, 한 트랜잭션" 추가. 비활성 행사에 붙은 가격을 T09가 어떻게 볼지도 함께

**S3-R3 · 서버 시각은 트랜잭션 시작 시각이라 `published_at`을 증분 동기화 기준으로 쓰면 행을 놓칠 수 있다**
- 위치: migration `price_records_guard_insert`(`created_at`·`published_at`), 주석 "서버 now()만"
- 내용: `now()`는 트랜잭션 시작 시각이다. 먼저 시작해 늦게 커밋한 트랜잭션의 행은 이미 커밋된 다른 행보다 이른 `published_at`을 갖는다. 시각 강제 자체는 맞지만, 오프라인 캐시(F-11)·증분 조회가 "`published_at` > 마지막 동기화 시각"을 커서로 쓰면 늦게 커밋된 행을 영구히 건너뛴다
- 제안: T09·F-11 넘김에 "`published_at`은 표시·감사용이며 증분 동기화 커서로 쓰지 않는다(필요하면 여유 구간을 겹치게 조회하거나 별도 순번을 둔다)" 기록

**S3-R4 · 이미 정정 표시된 행의 `superseded_at` 변경 시 오류 문구가 사실과 다르다**
- 위치: migration `price_records_guard_update`의 `superseded_requires_correction` 분기
- 재현: 정정된 원본에 `update … set superseded_at = null` → `has no correction to mark`. 실제로는 정정이 있고 이미 표시된 상태다
- 영향: 제약 이름은 맞으므로 API 매핑에는 영향이 없다. 운영 로그를 읽을 때 혼동된다
- 제안: 분기를 나누거나 문구를 "superseded_at can only be set once by a correction"으로

### 해제 조건

없음(반영 보류 아님). S3-R1~R4는 이 PR에서 문서 한두 줄로 처리하거나 해당 태스크 넘김 항목으로 옮겨도 된다. 수정 여부와 확인은 claude-main 판단(WORKFLOW 8.8).

### 미확인 (재리뷰 1)

- `db:reset` 반복·스키마 덤프·`db diff`(금지 범위, 인용만)
- 운영(cloud)에서 전역 `ALTER DEFAULT PRIVILEGES`가 같은 효과인지, 운영 DB의 다른 `postgres` 소유 함수에 주는 영향(로컬은 위 탐침으로 확인)

## 재리뷰 2

- 대상: `f0a4540` → `4ac5847`. 2026-12-11 · claude-review. codex-main 결과는 읽지 않았다
- 판정: **통과. 반영 보류 사유(WORKFLOW 8.5·8.6)에 해당하는 지적은 없다.** 재리뷰 1의 S3-R1~R4는 해소되었거나 문서에 넘겨졌다. 이번 수정(출처 경합, 서버 시각 덮어쓰기)은 회귀 없이 동작한다. 아래 S3 참고 3건은 모두 T08·T17에 넘겨도 되는 항목이다

### 검증

| 항목 | 결과 |
|---|---|
| DB 테스트 전체(Data API 포함) | **466 통과**, 건너뜀 0 |
| 경합 테스트 `test_concurrency.py` 3회 반복 | 18 통과 × 3 |
| 실행 뒤 흔적 | `price_records`·`price_sources`·`regions` 0행, 테스트·탐침 역할 0, 테스트 auth 사용자 0, worktree 깨끗 |
| 재현(롤백 트랜잭션, `app_api`를 받은 임시 역할로 `SET ROLE`) | 아래 표 |
| 미실행 | `db:reset` 반복·덤프 비교·`db diff`(금지 범위. claude-2·claude-main 결과 인용). OS 시계 역행은 재현할 수 없어 코드로만 판단 |

### 직전 지적·1차 지적 재확인 (같은 재현 조건)

| 지적 | 결과 |
|---|---|
| 1차 S2-1 참조 대상 변경 | `store_products.product_id`, `promotions.valid_until` UPDATE → `permission denied`. 새로 `price_sources.store_id` UPDATE도 `permission denied`(소유자는 `price_sources_immutable_columns` 트리거) |
| 1차 S2-2 `published_at` NULL | 실행 역할이 `published_at`을 넣으면 이제 열 권한에서 `permission denied`. 생략하면 서버 시각 |
| 1차 S2-3 시각 위조 | 실행 역할의 `created_at` 지정 → `permission denied`. 소유자가 `2000-01-01`을 넣어도 덮어써짐(`created_at > 2026-01-01`, `published_at = created_at`). 철회 시 `revoked_at = '1999-01-01'`을 보내도 서버 시각으로 덮어써지고 `revoked_at >= published_at` |
| 재리뷰 1 R4 오류 문구 | 정정된 원본의 `superseded_at = null` → "superseded_at … is already set and cannot change"(제약 이름 동일). 해소 |
| 재리뷰 1 R1·R2·R3 | `schema.md` 7절에 T05(Auth hook EXECUTE 명시), T08(기간 확정 흐름), T09·F-11(동기화 커서 금지)로 넘김. "시각의 의미" 절에 커밋 시각이 아님을 명시. 해소 |
| 정정 시각 관계 | 정정본 `published_at` > 원본 `published_at`, 원본 `superseded_at` = 정정본 `published_at` 확인 |

### 이번 수정의 타당성

1. **출처 경합(안 보이면 23503, 보인 출처는 마트·유형 불변, 삭제 RESTRICT)** — 빈틈이 없다. 트리거 안 조회는 READ COMMITTED에서 문장마다 새 스냅샷이라, 다른 마트 출처가 커밋돼 보이면 마트 검사에 걸리고, 아직 안 보이면 FK 오류로 끝난다. 보인 뒤에는 그 출처의 `store_id`·`source_type`을 누구도 바꿀 수 없고 지울 수도 없으므로 판정이 나중에 뒤집히지 않는다. 행 잠금(`FOR KEY SHARE`)이 출처 UPDATE 권한을 요구한다는 판단도 맞다. 경합 재현 테스트 2건이 결정적이다
2. **시각 덮어쓰기 + INSERT 열 권한 제외** — 이중 방어로 적절하다. 실행 역할은 열 권한에서 먼저 막히고, 소유자 경로도 트리거가 덮어쓴다. 잠금 뒤 `clock_timestamp()`라 "먼저 시작한 트랜잭션이 늦게 커밋된 원본을 정정" 경우에도 순서가 뒤집히지 않는다
3. **트리거 순서** — 현재 `price_records`의 사용자 트리거는 BEFORE INSERT 1개(`guard_insert`), BEFORE UPDATE 1개(`guard_update`), AFTER INSERT 1개(`mark_superseded`)뿐이라 같은 시점에 여러 트리거가 겹치는 순서 문제가 없다. AFTER 트리거가 원본에 넣는 값은 `guard_update`가 정정본의 `published_at`으로 다시 정하므로 값이 하나로 모인다. 후속 migration이 같은 시점 트리거를 더하면 이름 알파벳 순으로 실행되므로, 시각을 덮어쓰는 `guard_*`보다 뒤에 실행되는 트리거가 시각 열을 바꾸지 않게 해야 한다(아래 S3-Q3)

### S3 참고 (비차단)

**S3-Q1 · 시계 역행 시 철회·정정이 CHECK로 거부된다 — 반영 보류 아님, T08 넘김**
- 위치: migration `price_records_revoked_after_published`, `price_records_superseded_after_published`, `guard_update`의 `clock_timestamp()`
- 판단: OS 시계가 뒤로 점프하면(NTP step 등) 그 사이의 철회·정정이 23514로 실패한다. **잘못된 데이터가 저장되지 않고 거부되는 쪽(fail-closed)**이며, 시계가 따라잡으면 같은 요청이 성공한다. 데이터 손상·무결성 문제가 아니라 드문 가용성 문제라 S3이다. 운영 DB 서버는 보통 slew 방식으로 시간을 맞춰 발생 빈도도 낮다
- 제안: (a) T08이 이 두 제약 이름을 "잠시 후 재시도" 응답(409 또는 503)으로 매핑하고 사용자 입력 오류(422)로 보이지 않게 한다. (b) 거부 자체를 없애고 싶으면 `revoked_at := greatest(clock_timestamp(), old.published_at)`, 정정본은 `greatest(clock_timestamp(), 원본.published_at)`처럼 같은 사슬 안에서만 단조 증가로 보정하는 방법이 있다. 어느 쪽이든 지금 반영을 막을 이유는 아니다

**S3-Q2 · 한 트랜잭션 안 여러 행의 공개 시각이 서로 다르다 — T17 넘김**
- 내용: 행마다 `clock_timestamp()`라 일괄 공개한 가격들의 `published_at`이 마이크로초 단위로 다르다. 커밋은 함께 되므로 현재 조회에는 영향이 없다. 다만 "기준 시각 t에 공개돼 있던 가격"을 `published_at <= t`로 재구성하면, t가 그 사이에 걸릴 때 한 묶음의 일부만 보인다. 계산 결과는 결정적이라 BR-015 위반은 아니다
- 제안: T17(일괄 공개)에서 묶음 단위 공개 시각이 필요하면 수집 단위(collection) 쪽에 공개 시각을 두고, `price_records.published_at`은 행 단위 사건 시각으로 남긴다는 점을 그때 정한다

**S3-Q3 · 후속 트리거의 실행 순서 주의 — 문서 한 줄 권장**
- 내용: PostgreSQL은 같은 시점의 행 트리거를 이름 순으로 실행한다. 나중에 `price_records`에 BEFORE 트리거를 더할 때 이름이 `price_records_guard_insert`보다 뒤면 서버 시각이 정해진 뒤 실행된다
- 제안: `schema.md` 4절 또는 migration 주석에 "시각·불변 검사 트리거는 같은 시점 트리거 중 마지막에 실행돼야 한다(이름 순서)" 한 줄. 지금 코드는 문제없다

### 반영 보류 여부 정리 (요청 3번)

| 항목 | 반영 보류 사유인가 (8.5·8.6) | 넘길 곳 |
|---|---|---|
| 1차·재리뷰 1 지적 전체 | 해소됨 | — |
| S3-Q1 시계 역행 시 거부 | 아니다(fail-closed, 데이터 손상 없음, 드문 가용성 문제) | T08(오류 매핑) |
| S3-Q2 행마다 다른 공개 시각 | 아니다(현재 조회 영향 없음) | T17 |
| S3-Q3 트리거 이름 순서 | 아니다(현재 문제없음) | 문서 한 줄, 이 PR 또는 후속 |

### 미확인 (재리뷰 2)

- `db:reset` 반복·스키마 덤프·`db diff`(금지 범위, 인용만)
- OS 시계 역행 상황의 실제 동작(재현 불가, 코드로만 판단)
- 운영(cloud)에서의 동작 전반(이전과 같음)
