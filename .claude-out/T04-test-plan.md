# T04 사전 테스트 전략 · DB 스키마·무결성·역할

- 역할: 사전 테스트 전략(test-plan). **QA 대행**: codex-main이 OpenAI 보안 필터로 응답이 차단되어 claude-review가 대신 작성한다(2026-12-11 사용자 결정, claude-main 요청 `msg_2dda3eddc944`)
- 작성: claude-review · 2026-12-11
- 기준: 요청서는 `1e412be`를 기준으로 했다. 로컬 main은 그 뒤 문서 커밋만 더해진 `8ceb545`다. `supabase/migrations`는 아직 없다
- 근거: SPEC 4·6·8절(BR-001~018), PLAN 3.1·3.3·5·6절, `docs/DEVELOPMENT.md` 3·5절, `docs/api/contract.md` 1.1절, `supabase/config.jsonc`, `apps/api/tests/`
- 결과 경로: 요청서가 지정한 `.codex-out/T04-test-plan.md`. WORKFLOW 8.8은 claude-review 결과를 `.claude-out/`에 두라고 하지만 요청서 지정을 따랐다

## 0. 공유 로컬 DB 읽기 조회 결과 (2026-12-11, 읽기 전용 세션)

컨테이너 `supabase_db_ddooby-mart`에 `default_transaction_read_only=on`으로 접속해 조회했다. 쓰기·reset은 하지 않았다.

| 관찰 | 값 | 전략에 주는 영향 |
|---|---|---|
| 서버 버전 | PostgreSQL 17.12, 세션 TimeZone `UTC` | 시간대 테스트는 세션 TimeZone에 기대지 않는다 |
| `postgres` 역할이 `public`에 만든 객체의 기본 권한 | 테이블: `anon`·`authenticated`·`service_role`에 **`arwdDxtm`(SELECT·INSERT·UPDATE·DELETE·TRUNCATE·REFERENCES·TRIGGER·MAINTAIN)**. 함수: EXECUTE. 시퀀스: `rwU` | 마이그레이션이 `public`에 표를 만들면 **anon도 자동으로 전체 권한**을 받는다. RLS는 TRUNCATE·REFERENCES·TRIGGER를 막지 못한다 → 위험 R1 |
| `config.jsonc` `api.schemas` | `["public", "graphql_public"]`, `auto_expose_new_tables` 주석 처리(기본 true) | `public`의 새 표는 Data API(PostgREST)에 바로 노출된다 |
| `postgres` 역할 속성 | superuser 아님, **BYPASSRLS**, CREATEROLE. `anon`·`authenticated`·`service_role`의 멤버 | API가 `postgres`로 접속하면 RLS가 전혀 동작하지 않는다 → R2. 테스트에서 `SET ROLE anon`으로 실제 역할 권한을 볼 수 있다 |
| `service_role` | BYPASSRLS | 서버 전용 키. 도메인 API 실행 역할로 쓰지 않는다 |
| `NUMERIC` 동작 | `'NaN'::numeric > 0` → **true**, `'Infinity'::numeric > 0` → true. `NUMERIC(12,3)`은 Infinity는 거부하지만 **NaN은 저장한다** | `CHECK (quantity > 0)`만으로는 NaN을 못 막는다 → R7 |
| 설치 확장 | plpgsql, uuid-ossp, pgcrypto, pg_stat_statements, supabase_vault | `gen_random_uuid()`는 내장. pgTAP은 설치돼 있지 않다 |

## 1. 무결성 위험 (심각도 순)과 막는 장치

심각도는 WORKFLOW 8.6을 따른다. "제약"은 DB가 거부해야 하는 것, "테스트"는 2절의 케이스 번호다.

| # | 심각도 | 위험 | 막는 DB 장치 | 테스트 |
|---|---|---|---|---|
| R1 | S0 | `public` 기본 권한 때문에 anon·authenticated가 가격·관리자 표를 Data API로 읽고 쓰거나, RLS를 우회하는 TRUNCATE를 갖는다 | 도메인 표를 **Data API에 노출하지 않는 전용 스키마**(예: `app`)에 두는 안을 권장(5절). `public`에 둔다면 첫 migration에서 `ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public REVOKE ALL ...`과 표별 `REVOKE ALL ... FROM anon, authenticated, PUBLIC`, `ENABLE ROW LEVEL SECURITY`. 함수는 `REVOKE EXECUTE ... FROM PUBLIC, anon, authenticated` | P1~P6 |
| R2 | S0 | API 실행 역할이 `postgres`·`service_role`처럼 BYPASSRLS이거나 표 소유자여서 RLS·최소 권한이 무의미해진다 | 실행 역할은 LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE, NOCREATEDB, 표 소유자 아님, 스키마 CREATE 없음. RLS를 쓰면 실행 역할 전용 정책 | P7~P10 |
| R3 | S1 | 출처 없는 가격 저장(BR-013) | `price_records.source_id NOT NULL` + FK(`price_sources`). 직접 입력도 출처 행 필수 | C10, C11 |
| R4 | S1 | 정정·철회가 원본을 덮어쓰거나 지운다(BR-008) | 실행 역할에 `price_records` DELETE·TRUNCATE 미부여, UPDATE는 철회 열만 열 단위 부여 또는 불변 열 변경 거부 트리거. `revoked_at` 한 번 설정 후 되돌리기 금지 | H1~H9 |
| R5 | S1 | 정정 체인이 갈라지거나(한 원본에 정정 2건), 다른 상품으로 이어지거나, 자기 자신·순환을 가리킨다 | `supersedes_id` 자기 FK + `UNIQUE (supersedes_id)`(NULL 제외) + `CHECK (supersedes_id <> id)` + 복합 FK `(supersedes_id, store_product_id) → price_records(id, store_product_id)`. `supersedes_id`는 UPDATE 불가 | H4~H8, X2 |
| R6 | S1 | 같은 수집·요청이 재시도로 가격을 중복 생성(BR-009·018) | `idempotency_key` UNIQUE(NOT NULL 여부는 5절). 동시 삽입에서도 1건만 성공 | C14, X1 |
| R7 | S1 | 가격·수량이 0·음수·NaN·초과값으로 저장(BR-006, F-04) | 가격 `integer`/`bigint` + `CHECK (sale_price > 0)` + 상한 CHECK. 수량 `NUMERIC(p,s)` + `CHECK (quantity > 0 AND quantity <> 'NaN')`. `pack_count > 0` | C1~C8 |
| R8 | S1 | 가격의 마트와 행사의 마트가 다르다(다른 마트 행사가 이 가격에 붙음) | `price_records.store_id`를 중복 보관하고 복합 FK `(store_product_id, store_id) → store_products(id, store_id)`, `(promotion_id, store_id) → promotions(id, store_id)`. 또는 트리거 | C12, C13 |
| R9 | S1 | 바코드 정규화 불일치로 같은 상품이 두 번 등록(UPC-A `012345678905`와 EAN-13 `0012345678905`), 앞자리 0 유실 | `text` 저장 + 정규화 형식 CHECK(숫자만, 허용 길이) + 정규화 값 UNIQUE. 정규화 규칙(GTIN-14로 0 채움 등)은 T04에서 확정 | B1~B8 |
| R10 | S1 | 기간 역전·같은 시각, 시간대 없는 시각 저장으로 KST 종료 경계가 흔들림(BR-004) | `timestamptz`만 사용, `CHECK (valid_from < valid_until)`(둘 다 있을 때), 시작 포함·종료 제외 의미를 컬럼 주석·테스트로 고정 | D1~D7 |
| R11 | S2 | 참조된 마트·상품 삭제로 가격 이력 유실 또는 연쇄 삭제 | 모든 FK `ON DELETE RESTRICT`(CASCADE 금지). 삭제 대신 `active=false` | F1~F4 |
| R12 | S2 | 같은 마트에 같은 표준 상품이 두 번 매핑 | `UNIQUE (store_id, product_id)` | U1 |
| R13 | S2 | 허용 밖 가격 타입·단위·상품 유형 저장 | `price_type` 7종 CHECK(또는 참조 표), `product_type IN ('STANDARD','FRESH')`, 단위 CHECK | E1~E4 |
| R14 | S2 | JSONB 속성·조건에 배열·문자열이 들어가 이후 계산에서 오류 | `CHECK (jsonb_typeof(conditions) = 'object')`, attributes 동일 | E5 |
| R15 | S2 | 관리자 매핑 중복·비활성 관리자 잔존 | `admin_users.user_id` UNIQUE, FK `auth.users(id)`, `active` NOT NULL | A1~A3 |
| R16 | S2 | 제약 위반이 API에서 500으로 새고, 테스트가 엉뚱한 제약 위반으로 통과 | 모든 제약에 **명시적 이름**(예: `price_records_sale_price_positive`). 테스트는 SQLSTATE와 `diag.constraint_name`까지 확인 | 전체 |
| R17 | S2 | migration이 빈 DB에서 재적용되지 않거나 역할 생성이 두 번째 reset에서 실패 | `CREATE ROLE`은 존재 확인 블록으로 감싸고, reset 2회 연속 및 스키마 덤프 비교 | M1~M6 |
| R18 | S3 | `created_at` 누락, 시각 기본값이 클라이언트 값에 의존 | `created_at timestamptz NOT NULL DEFAULT now()` | E6 |

## 2. 필수 테스트 케이스

### 작성 원칙

- **기준 행 + 한 가지만 바꾸기.** 실패 케이스는 모두 통과하는 기준 행을 만든 뒤 한 필드만 바꾼다. 기대 결과는 "IntegrityError 발생"이 아니라 **SQLSTATE + 제약 이름**이다(`23514` CHECK, `23505` UNIQUE, `23503` FK, `23502` NOT NULL, `42501` 권한, `22003` 범위 초과). 그래야 다른 열의 NOT NULL 위반 같은 우연한 실패로 테스트가 통과하지 않는다
- **성공 케이스를 같은 경계 바로 안쪽에 둔다.** 0 거부 테스트 옆에 1 허용 테스트를 둔다
- **실행 역할로 검증한다.** 데이터 무결성 케이스는 migration 역할(`postgres`)과 API 실행 역할 양쪽에서 같은 결과여야 한다. 권한 케이스는 해당 역할로 접속하거나 `SET LOCAL ROLE`로 전환해서 본다

### 2.1 금액·수량 (R7, R13)

| ID | 입력 | 기대 |
|---|---|---|
| C1 | `sale_price = 0` | 거부 `23514` `*_sale_price_positive` |
| C2 | `sale_price = -1` | 거부 같은 제약 |
| C3 | `sale_price = 1`, 상한값 | 허용 |
| C4 | 상한 + 1 | 거부 상한 CHECK. 상한 CHECK가 없고 `integer`라면 2,147,483,648 → `22003`. **API(`Won`, 40자리 허용)와 DB 범위가 다르므로 T08이 422로 매핑해야 한다**(T08로 넘김) |
| C5 | `regular_price` NULL | 허용(정상가 미확인 = 할인율 없음, SPEC 6절) |
| C6 | `regular_price = 0` 또는 음수 | 거부 |
| C7 | `quantity = 0`, `-0.001`, `'NaN'` | 모두 거부. **NaN을 꼭 넣는다**(0절 관찰) |
| C8 | `quantity = 0.001`(scale 최소), `pack_count = 0` | 앞은 허용, 뒤는 거부 |
| C9 | 소수 가격 `1290.5`(numeric 값) | integer 열은 오류 없이 **1291로 반올림 저장**한다(0절 공유 DB에서 롤백한 임시 표로 확인). 따라서 DB는 소수를 막지 못한다. 막으려면 열을 `numeric` + `CHECK (sale_price = trunc(sale_price))`로 두거나, integer를 유지하고 API(`Won`, 이미 소수 거부)만 신뢰한다는 전제를 기록한다. 테스트는 택한 쪽을 검증한다 |

### 2.2 출처·참조 (R3, R8)

| ID | 입력 | 기대 |
|---|---|---|
| C10 | `source_id` NULL | 거부 `23502` |
| C11 | 존재하지 않는 `source_id` | 거부 `23503` |
| C12 | 마트 A의 `store_product`에 마트 B의 `promotion_id` | 거부 `23503` 복합 FK(또는 트리거 오류 코드) |
| C13 | `promotion_id` NULL인 REGULAR 가격 | 허용(MATCH SIMPLE로 FK 생략 확인) |
| C14 | 같은 `idempotency_key` 두 번 순차 삽입 | 두 번째 거부 `23505` |
| C15 | 대소문자·공백만 다른 키(`"abc"`/`"ABC "`) | 정규화 정책을 정한 뒤 그대로 테스트(정하지 않으면 "다른 키"로 허용됨을 명시) |

### 2.3 기간 (R10)

| ID | 입력 | 기대 |
|---|---|---|
| D1 | `valid_from = valid_until` | 거부 |
| D2 | `valid_from > valid_until` | 거부 |
| D3 | `valid_until = valid_from + 1µs` | 허용 |
| D4 | 둘 다 NULL(기간 불명 행사), 하나만 NULL | 허용 여부를 설계에서 정하고 테스트. SPEC 6절: 기간 불명 행사는 현재 행사에서 제외되므로 저장 자체는 허용이 자연스럽다 |
| D5 | "13일까지" 입력이 `14일 00:00+09:00`으로 저장되는지 | 저장값은 T08 입력 변환 책임. T04는 `timestamptz` 열이 `'2026-12-14 00:00+09'`을 같은 순간으로 보존하는지만 본다 |
| D6 | 세션 `TimeZone`을 `UTC`·`Asia/Seoul`로 바꿔 같은 값을 저장·조회 | 순간(epoch)이 같다. `timestamp without time zone` 열이 하나도 없음을 카탈로그로 확인 |
| D7 | 경계 질의 `valid_from <= t AND t < valid_until`에 `t = 13일 23:59:59.999999 KST`와 `14일 00:00 KST` | 앞은 포함, 뒤는 제외. 상태 파생 로직은 T08·T09지만 DB 인덱스·질의 형태는 여기서 고정 |

### 2.4 바코드 (R9)

| ID | 입력 | 기대 |
|---|---|---|
| B1 | `"0012345678905"` 저장 후 조회 | 문자열 그대로, 앞자리 0 보존 |
| B2 | 숫자가 아닌 문자 `"12345-678"`, 공백, 전각 숫자 `"８８０…"` | 거부(정규화 값 CHECK) |
| B3 | 허용 길이 밖(7자리, 15자리) | 거부 |
| B4 | 같은 정규화 값 두 번(다른 상품) | 거부 `23505` |
| B5 | UPC-A 12자리와 같은 상품의 EAN-13(앞에 0) | 정규화 규칙이 둘을 같은 값으로 만드는지. **둘 다 들어가면 실패로 본다** |
| B6 | 한 상품에 바코드 여러 개 | 허용 |
| B7 | 체크섬 오류 바코드 | DB에서 막을지(함수 CHECK) API에서 막을지 결정 후 해당 계층에서 테스트. 결정 전이면 미확인으로 남긴다 |
| B8 | EAN-8 `"96385074"` | 허용 길이라면 저장, 정규화 결과 고정 |

### 2.5 정정·철회 체인 (R4, R5, BR-008)

| ID | 시나리오 | 기대 |
|---|---|---|
| H1 | 원본 P1 → 정정 P2(`supersedes_id=P1`) | P1의 가격·관측일 등 원래 값이 그대로 남는다 |
| H2 | 실행 역할로 P1의 `sale_price`·`observed_at`·`store_product_id` UPDATE | 거부(`42501` 열 권한 또는 트리거 예외) |
| H3 | 실행 역할로 P1 DELETE, TRUNCATE | 거부 `42501` |
| H4 | P1을 두 번 정정(P2, P3 모두 `supersedes_id=P1`) | 두 번째 거부 `23505` |
| H5 | `supersedes_id = id`(자기 자신) | 거부 |
| H6 | 다른 `store_product`의 가격을 정정 대상으로 지정 | 거부(복합 FK) |
| H7 | 존재하지 않는 원본 | 거부 `23503` |
| H8 | 이미 만든 P2의 `supersedes_id`를 다른 값으로 UPDATE(순환 시도) | 거부. UPDATE가 막히면 FK + 삽입 순서만으로 순환이 생길 수 없음을 근거로 기록 |
| H9 | P1 철회(`revoked_at` 설정) 후 다시 NULL로 | 거부. 철회 사유·철회자 열이 있으면 NOT NULL 짝 제약(`revoked_at`이 있으면 사유도 필수) |
| H10 | 철회된 가격을 정정 대상으로 지정 | 허용/거부 정책 결정 필요(5절). 결정 전 테스트는 보류하고 미확인 표시 |

### 2.6 FK·unique·enum (R11~R15, R18)

| ID | 시나리오 | 기대 |
|---|---|---|
| F1 | 가격이 있는 `store_product` 삭제 | 거부 `23503`(RESTRICT) |
| F2 | 상품이 있는 `product_group`, 마트가 있는 `region` 삭제 | 거부 |
| F3 | 카탈로그 조회로 모든 FK의 `confdeltype`이 `r`(RESTRICT) 또는 `a`(NO ACTION)인지 | CASCADE·SET NULL 0건 |
| F4 | 모든 FK 열에 인덱스가 있는지(카탈로그) | 없으면 경고(삭제 검사·조인 성능) |
| U1 | 같은 `(store_id, product_id)` 두 번 | 거부 `23505` |
| E1~E4 | `price_type='SALE'`, 소문자 `'regular'`, `product_type='OTHER'`, 미허용 단위 `'근'` | 거부. 7종 각각 1행 삽입은 허용 |
| E5 | `conditions = '[]'`, `'"x"'`, `'null'`(JSON null) | 거부. `'{}'` 허용 |
| E6 | `created_at` 생략 | 기본값 채워짐, NULL 명시 시 거부 |
| A1 | 같은 `user_id` 관리자 두 번 | 거부 |
| A2 | `auth.users`에 없는 `user_id` | 거부(FK를 두는 경우) |
| A3 | `auth.users` 행 삭제 시 `admin_users` 동작 | RESTRICT 또는 의도한 동작을 명시하고 테스트. 공유 DB의 `auth.users`에 쓰는 테스트는 롤백 트랜잭션 안에서만 한다 |

### 2.7 동시성 (가능 범위)

연결 2개를 열고 `threading.Barrier`로 동시에 커밋을 시도한다. 롤백 픽스처로는 검증할 수 없으므로 커밋 + 정리 방식을 쓴다(4절).

| ID | 시나리오 | 기대 |
|---|---|---|
| X1 | 같은 `idempotency_key`로 동시 INSERT 2건 | 정확히 1건 커밋, 다른 하나 `23505`. 20회 반복해 매번 같은 결과 |
| X2 | 같은 원본을 동시에 정정 2건 | 정확히 1건 성공(`UNIQUE (supersedes_id)`) |
| X3 | 같은 `(store_id, product_id)` 동시 매핑 2건 | 1건 성공 |
| X4 | 철회와 정정이 동시에 같은 원본에 | 정책(H10)에 맞는 결과만 남는지. 정책이 정해지지 않으면 미확인 |

"검수 승인과 공개의 원자성", "같은 리뷰를 두 관리자가 동시에 공개"는 collections·review 표가 생기는 T17에서 본다(6절).

### 2.8 역할별 권한 (R1, R2)

실제 역할로 접속해서 확인한다. `postgres`로 접속한 결과는 권한 검증으로 인정하지 않는다.

| ID | 역할 | 확인 | 기대 |
|---|---|---|---|
| P1 | anon | 도메인 표 전부 SELECT·INSERT·UPDATE·DELETE·TRUNCATE (`SET LOCAL ROLE anon` 후 실행) | 모두 `42501` 또는 행 0건+쓰기 거부. **TRUNCATE는 반드시 `42501`**(RLS로는 못 막음) |
| P2 | authenticated | P1과 같음 | 같음 |
| P3 | anon·authenticated | 카탈로그 `has_table_privilege` / `has_column_privilege` / `has_sequence_privilege` / `has_function_privilege` 전수 | 도메인 객체에 권한 0 |
| P4 | anon | Data API HTTP `GET /rest/v1/<표>`, `POST`(publishable key) | 전용 스키마면 404 계열, `public`이면 401/403 또는 빈 결과 + 쓰기 거부. 실행 중인 로컬 API(54321)로 확인 |
| P5 | 전체 | 도메인 표마다 `relrowsecurity = true`(RLS 사용 안을 택한 경우) | 전부 true |
| P6 | 전체 | migration 뒤 새로 만든 표·함수에 기본 권한이 다시 붙지 않는지(카탈로그 `pg_default_acl`) | 도메인 스키마에 anon·authenticated 기본 권한 없음 |
| P7 | API 실행 역할 | `pg_roles` 속성 | NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE, NOCREATEDB, 표 소유자 아님 |
| P8 | API 실행 역할 | 실제 로그인 후 필요한 DML(조회, 가격 INSERT, 철회 열 UPDATE) | 성공 |
| P9 | API 실행 역할 | CREATE TABLE, DROP, ALTER, TRUNCATE, `price_records` DELETE, `admin_users` 쓰기(쓰기 필요 여부는 T05 결정) | 거부 `42501` |
| P10 | API 실행 역할 | `auth`·`storage` 스키마 접근 | 필요한 최소(관리자 확인용 읽기 등)만, 나머지 거부 |
| P11 | migration 역할 | 위 모든 객체 생성 | 성공. 운영 Supabase에서도 같은 역할(`postgres`)로 적용됨을 PLAN에 기록 |

## 3. migration 검증

### 3.1 빈 DB 반복 적용

| ID | 절차 | 기대 |
|---|---|---|
| M1 | `pnpm db:reset` (claude-2만, 실행 전 claude-main에 알림 — DEVELOPMENT 5절) | 종료 0 |
| M2 | 곧바로 `pnpm db:reset` 한 번 더 | 종료 0. 역할 생성 블록이 "이미 있음"으로 실패하지 않는다. **`db reset`이 클러스터 전역 객체(역할)를 지우는지 유지하는지는 미확인** — 두 경우 모두 통과해야 한다 |
| M3 | 각 reset 직후 `pg_dump --schema-only --no-owner`(또는 `supabase db dump --local`)로 도메인 스키마를 떠서 비교 | 두 덤프가 같다 |
| M4 | `supabase db diff --local`(migration 대비 실제 DB 차이) | 차이 없음 |
| M5 | migration 파일 순서: 파일명 타임스탬프가 main의 최신 migration보다 뒤인지 | 병합 직전 확인. 다른 브랜치가 먼저 병합되면 타임스탬프를 다시 매긴다 |
| M6 | migration 적용 후 pytest DB 테스트 전체 | 통과. reset 없이 두 번 연속 실행해도 통과(테스트가 데이터를 남기지 않음) |

### 3.2 롤백·재적용 방침 (제안)

- **전진 전용.** down migration을 만들지 않는다. 잘못은 새 migration으로 고친다. 병합 전·어디에도 적용 전인 migration 파일만 수정할 수 있다
- 로컬 롤백은 `db:reset`이 대신한다
- 역할 비밀번호는 migration에 넣지 않는다. migration은 권한 묶음 역할(NOLOGIN)만 만들고, 로그인 역할과 비밀번호는 환경별로 따로 만든다. 로컬용 처리 방식(예: Supabase CLI의 역할 초기화 파일 지원 여부)은 **미확인** — T04 구현 시 CLI 3.6.0에서 확인한다

### 3.3 운영 반영 시 호환성 주의 (T04에서 기록만, 실제 운영 반영은 사용자 승인 절차)

- 데이터가 있는 표에 제약을 더할 때는 `NOT VALID`로 추가 후 `VALIDATE CONSTRAINT`(잠금 최소화). T04 첫 migration은 빈 표라 해당 없음. 나중에 `collection_item_id` FK를 추가할 때 이 방식이 필요하다
- `CREATE INDEX CONCURRENTLY`는 트랜잭션 안에서 실행할 수 없다. Supabase migration 파일이 트랜잭션으로 실행되는지 확인 후 운영 인덱스 추가 방식을 정한다(**미확인**)
- 열 이름 변경·삭제는 확장→이전→축소 순서. API가 먼저 배포되고 migration이 뒤에 오는 순서(PLAN 6절은 migration 먼저)와 충돌하지 않게 한다
- 운영 Supabase(cloud)도 `public` 기본 권한·`auto_expose_new_tables` 기본이 로컬과 같다. 로컬에서 막은 권한이 운영에서도 막히는지 Preview에서 P1~P4를 다시 돌린다(T10/배포 단계)
- enum 타입을 쓰면 값 추가는 `ALTER TYPE ... ADD VALUE`(같은 트랜잭션에서 새 값 사용 불가). 가격 타입은 `text + CHECK` 또는 참조 표가 변경에 유리하다

## 4. 테스트 위치·도구와 공유 DB 격리

### 4.1 추천: pytest 단일 도구 (`apps/api/tests/db/`)

| 기준 | pytest + psycopg | pgTAP (`supabase test db`) |
|---|---|---|
| 기존 규칙 | `TEST_DATABASE_URL` 있으면 반드시 실행·접속 실패 시 실패 — 이미 있음 | 새로 도입. pgTAP 확장 설치 필요(현재 미설치) |
| 동시성(X1~X4) | 연결 2개 + Barrier로 가능 | 단일 세션이라 사실상 불가 |
| 실제 역할 로그인(P8~P10), Data API HTTP(P4) | 가능 | 로그인·HTTP 불가, `SET ROLE`만 |
| 카탈로그 단언(P3, P5, F3) | SQL로 가능, 다소 장황 | `table_privs_are`, `policies_are` 등으로 간결 |
| CI(T10) | 이미 Python 잡이 생길 예정 | 별도 단계 추가 |

**권장: pytest로 통일한다.** pgTAP의 장점(카탈로그 단언)은 pytest에서 헬퍼 몇 개로 대신할 수 있고, 동시성·실제 로그인은 pytest만 가능하다. 도구를 둘로 나누면 T10 CI와 실행 규칙이 늘어난다. 나중에 스키마 단언이 많아지면 pgTAP을 추가 검토한다.

- 스키마 테스트는 기존 `TEST_DATABASE_URL` 규칙을 따른다: 값이 없으면 건너뛰고, 있으면 반드시 실행, 접속 실패는 실패
- 실행 역할 접속용 URL은 별도 변수(예: `TEST_API_DATABASE_URL`)로 받는다. 이 값이 없을 때 P7~P10을 건너뛰면 **권한 검증이 조용히 빠진다** — `TEST_DATABASE_URL`이 있으면 실행 역할 URL도 필수로 하거나, 테스트가 migration 역할로 로그인 역할을 만들어 쓰는 방식 중 하나를 택한다
- 테스트는 `db:reset`을 직접 호출하지 않는다(공유 DB 규칙)

### 4.2 공유 DB에서 서로 오염시키지 않는 방법

1. **기본: 테스트마다 트랜잭션 + 롤백.** 픽스처가 연결을 열고 BEGIN, 테스트 끝에 ROLLBACK. 실패를 기대하는 케이스는 `SAVEPOINT`로 감싸 한 테스트 안에서 여러 위반을 확인한다. 권한 테스트는 `SET LOCAL ROLE`로 트랜잭션 안에서만 역할을 바꾼다
2. **커밋이 필요한 테스트(X1~X4, 실제 로그인 P8):** 실행마다 고유 접두사(uuid)를 붙인 마트·상품을 새로 만들고, `finally`에서 migration 역할로 그 접두사 행만 지운다. 이를 위해 불변성은 **실행 역할 권한(DELETE 미부여)으로 막고, 트리거는 UPDATE만 막도록** 설계하면 정리가 간단하다. 트리거가 DELETE까지 막는다면 테스트 전용 정리 경로가 필요하다
3. 테스트는 시드 데이터(`seed.sql`)에 기대지 않고 필요한 행을 스스로 만든다. 다른 탭이 만든 행이 있어도 결과가 같도록 "전체 행 수" 같은 단언을 쓰지 않는다
4. T06~T08에서 DB를 만지는 탭이 늘면 worktree별 테스트 DB 분리를 다시 판단한다(요청서 기록대로). 그때 후보: 같은 클러스터에 테스트 전용 데이터베이스 생성. 단 `auth` 스키마 FK(`admin_users → auth.users`)가 있으면 별도 데이터베이스에서는 auth 스키마가 없어 그대로 적용되지 않는다는 점을 함께 검토한다

## 5. 설계 범위에 대한 의견

판단이 필요한 항목은 claude-main이 정하고, 제품 의미가 걸린 것(★)은 사용자 확인이 필요하다.

1. **도메인 표의 스키마 위치 (권장: 전용 스키마).** 0절의 기본 권한 때문에 `public`에 두면 표를 만들 때마다 REVOKE를 빠뜨릴 위험이 생긴다. Data API에 노출하지 않는 `app` 같은 스키마에 두고, 그 스키마의 USAGE를 실행 역할에만 주면 anon·authenticated는 표 이름조차 볼 수 없다. PLAN 2절 "도메인 데이터는 FastAPI 경유"와도 맞다. RLS는 방어선 하나로 추가로 켜 두되(정책은 실행 역할 전용), 주 방어는 스키마 권한이다. `public`을 유지한다면 R1의 REVOKE·기본 권한 변경을 첫 migration에 넣고 P1~P6을 필수로 한다
2. **`collection_item_id`는 지금 넣지 않는 쪽을 권장.** FK 없는 nullable 열을 미리 두면 T11~T17 전까지 아무 값이나 들어갈 수 있고, FK를 나중에 붙일 때 고아 값 정리가 필요하다. 열 추가는 비용이 거의 없으므로 collection_items 표를 만드는 migration에서 FK와 함께 추가한다. 꼭 지금 둬야 하면 `CHECK (collection_item_id IS NULL)`로 막아 두고 그 migration에서 제약을 바꾼다
3. **정정·철회 행위자와 사유는 T04에 넣어야 한다.** `audit_logs`는 T19로 미뤘지만 T08의 정정·철회가 그 전에 생긴다. `price_records`에 `created_by`, `revoked_by`(FK `admin_users`), `revoke_reason`이 없으면 T08~T18 사이 이력은 "누가 왜"를 잃는다(BR-008). 짝 제약: `revoked_at`이 있으면 `revoked_by`·`revoke_reason`도 NOT NULL
4. **마트 일치 복합 FK(R8).** 논리 ERD에서 `price_records`는 `store_product`와 `promotion`을 따로 참조해 마트 불일치를 막을 수단이 없다. `store_id` 중복 보관 + 복합 FK를 제안한다
5. **멱등성 키 범위.** 직접 입력 요청의 키와 수집 항목 키를 한 열에서 같이 쓸지 정한다. 권장: `idempotency_key text NOT NULL UNIQUE`, 형식 CHECK(길이·문자 집합). NULL 허용이면 NULL끼리는 중복이 허용되므로 "키 없는 재시도"는 막지 못한다 — NULL 허용 시 그 위험을 기록한다
6. **금액 열 타입과 상한.** `integer`(최대 약 21억 원)로 충분하지만 API `Won`은 40자리를 받는다. DB에 합리적 상한 CHECK(예: 1억 원)를 두고 같은 값을 API 검증에도 쓰는 것을 제안한다. 상한 값은 ★
7. **정상가와 판매가 관계.** `regular_price >= sale_price`를 CHECK로 강제할지 ★. 강제하지 않으면 할인율이 음수로 계산될 수 있으니 T09에서 처리 규칙이 필요하다
8. **가격 타입별 필수 조건.** MULTIBUY(구매·증정 수량), MEMBER/CARD(조건) 등은 `conditions` JSONB로만 두면 DB가 검증할 수 없다. 최소한 MULTIBUY의 수량은 별도 정수 열 + 양수 CHECK, 또는 타입별 JSON 키 존재 CHECK를 둔다. PROMOTION 타입이면 `promotion_id` NOT NULL인지도 정한다
9. **바코드 정규화 규칙(R9).** GTIN-14로 0 채움, 또는 EAN-13 기준 + UPC-A 앞 0 추가 중 하나를 T04에서 확정한다. 원본 문자열은 별도 열로 보존. 체크섬 검증 위치(DB 함수 vs API)도 정한다
10. **철회된 가격의 정정 허용 여부(H10, X4)** ★ 정책 결정 필요
11. **상품 중복 기준(F-08 "중복 거부").** 표준 상품을 무엇으로 같다고 볼지(이름·브랜드·규격·단위 정규화 조합 unique?)는 T07 책임이지만, 표 구조가 T04에서 정해지므로 정규화 키 열을 둘지 여기서 정한다
12. **`price_sources` 범위.** 참가격·KAMIS 공공 값은 `reference_prices`로 분리(BR-010)하므로 `price_sources`의 출처 유형에 공공 API 유형을 넣지 않는다. 출처 유형 CHECK에 이 경계를 반영한다
13. **미뤄도 되는 표에 동의.** collections~reference_prices를 T11~T19로 미루는 것은 위 2·3을 반영하면 문제없다

## 6. T04 밖으로 넘기는 검증

| 넘길 곳 | 검증 |
|---|---|
| T05 | JWT 서명·issuer·audience·만료 검증, 비관리자·비활성 관리자 거부, `admin_users` 조회 경로, 실행 역할이 auth 스키마에서 읽는 범위의 최종 확정 |
| T06 | 지역·마트·카테고리 비활성화가 공개 조회에서 빠지는지, 비활성 대상에 새 가격 입력 거부(DB vs API 계층 결정) |
| T07 | 바코드 체크섬(API 쪽이면), 상품 중복 판정, 별칭 정규화·검색 인덱스 |
| T08 | 제약 위반 → HTTP 409/422 매핑(제약 이름 기준), 금액 상한 422, "13일까지" → `14일 00:00+09:00` 변환, 정정·철회 API 트랜잭션, 출처 없는 직접 입력 거부의 API 응답 |
| T09 | 상태(UPCOMING/ACTIVE/EXPIRED/STALE/REVOKED) 파생, 대표가 1건 선정, 철회·대체된 가격의 통계 제외, 반올림 |
| T10 | CI에서 실제 PostgreSQL로 migration 적용 + DB 테스트, 운영과 같은 기본 권한에서 P1~P4 재실행 |
| T17 | 검수 승인·공개 원자성, 동시 공개 경합, BR-005(미검수 비공개), BR-018 재시도 중복(수집 항목 단위), `collection_item_id` FK 추가(`NOT VALID` → `VALIDATE`) |
| T19 등 | audit_logs, ai_usage_logs, 작업 잠금·재시도 표의 무결성 |

## 7. 완료 판단에 쓸 최소 묶음 (claude-2 구현 확인용)

1. 1절 R1~R10 각각 최소 1개의 실패 케이스와 그 경계의 성공 케이스가 SQLSTATE·제약 이름으로 검증됨
2. P1~P3, P7~P9가 **실제 역할**로 실행됨(P4 HTTP는 로컬 Supabase 실행 중일 때)
3. X1·X2가 20회 반복에서 매번 1건만 성공
4. M1·M2·M3 결과(종료 코드, 덤프 비교)가 기록됨
5. 실행하지 못한 항목은 미확인으로 TASKS·보고에 남김

## 8. 이 문서의 미확인

- `supabase db reset`이 역할 같은 클러스터 전역 객체를 유지하는지
- Supabase CLI 3.6.0의 로컬 역할 초기화 파일 지원 여부, migration 파일의 트랜잭션 실행 여부
- 운영(cloud) 프로젝트의 실제 기본 권한(로컬과 같다고 가정)
- C9 반올림은 psql에서 numeric 리터럴로만 확인했다. psycopg가 `Decimal`을 보낼 때도 같은지는 구현 테스트에서 확인한다

참고: 0절·C9 확인 중 공유 DB에 쓴 것은 세션 임시 표 1개를 만든 뒤 롤백한 것이 전부다. 영구 객체·데이터 변경은 없다.
