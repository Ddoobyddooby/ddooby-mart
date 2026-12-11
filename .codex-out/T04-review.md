통과

# T04 DB 스키마 독립 리뷰

- 판정 **반영 보류**. S1 3건, S2 2건. 예외 승인 확인 없음.
- 대상 PR #10, `feat/T04-db-schema`의 `07e97cdcb9aea12d266a4f61c22a14790f50582b`, 기준 `8ceb5459d39e4bfacd68c3e0cfe38a92e3342512`. `ddooby-mart-claude-2`의 HEAD와 기준 diff를 확인했다.
- 기준 SPEC 4·6·8절, PLAN 3.1·3.3·5절, WORKFLOW 8.3·8.6·8.8절, `.claude-out/T04-test-plan.md` 7절. 아래 재현은 독립 실행으로 확인했다.

## 지적

### S1 · 정정 두 건을 한 문장으로 저장하면 가격 이력이 순환한다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:387`, `:465` · `docs/db/schema.md:92` · `apps/api/tests/db/test_price_history.py:47`.
- 재현 조건 동일 마트별 상품에 일괄 정정 두 건을 넣고, 각 행이 다른 행을 정정 대상으로 참조하게 했다. 격리 PostgreSQL 17.5에서 `app_api` 역할로 INSERT가 성공했다. 서로를 참조하는 행은 **2개**, 후속 정정이 없는 최신 행은 **0개**였다.
- 원인 INSERT 트리거가 아직 보이지 않는 정정 대상을 FK에 맡긴다. FK 검사 시점에는 두 행이 모두 존재하며, 단일 후속 기록 제약과 자기 참조 금지도 만족한다. 두 기록 모두 이미 정정된 기록이 되어 최신 정정본 철회 규칙을 적용할 수 없다. BR-008 이력과 T09 최신 가격 선정이 함께 깨진다.
- 제안 INSERT 시 정정 대상이 이미 존재하도록 강제하고, 부재와 상품 불일치의 오류 매핑을 유지한다. 같은 문장에서 서로를 참조하는 두 행, 존재하는 원본을 정상 정정하는 행, 다른 상품·없는 대상 제약을 각각 확인한다.

### S1 · 마트별 상품 매핑 수정이 기존 가격 이력의 상품을 바꾼다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:264`, `:353`, `:518`.
- 재현 조건 A마트의 상품 A 매핑에 가격을 저장한 뒤, 격리 DB의 `app_api`로 그 매핑을 같은 마트의 미매핑 상품 B에 연결했다. UPDATE 1건이 성공했고 기존 가격 ID를 매핑과 조인하면 상품 A 대신 상품 B가 조회됐다.
- 원인 가격 FK가 마트와 매핑 ID를 고정하고 매핑의 `product_id`는 참조하지 않는다. `app_api`의 테이블 수준 UPDATE로 가격 행을 수정하지 않고 해당 매핑의 전체 가격 이력과 정정 체인의 비교 대상을 바꿀 수 있다. BR-001·008 및 F-06·08에 영향이 있다.
- 제안 실행 역할의 매핑 UPDATE를 표시명·활성 상태 등 변경 가능한 열로 한정하고 상품 식별자 불변성을 적용한다. 다른 상품은 새 매핑을 만들고 기존 매핑을 비활성화한다. 가격이 연결된 매핑 변경 거부와 표시명·활성 상태 갱신 성공을 검증한다.

### S1 · 다른 마트의 영수증을 가격과 행사의 출처로 붙일 수 있다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:274`, `:309`, `:357` · `apps/api/tests/db/test_price_values.py:159`.
- 재현 조건 B마트에 귀속된 `RECEIPT` 출처를 A마트 가격과 A마트 행사에 각각 사용했다. 격리 DB의 `app_api`로 모두 INSERT가 성공했고 두 조인에서 가격·행사 마트와 출처 마트가 달랐다.
- 원인 출처의 존재만 확인한다. 출처가 특정 마트에 귀속돼도 다른 마트에서 사용할 수 있어 BR-013의 출처 표시와 F-03의 마트별 비교 근거가 잘못 연결된다. 기존 가격 테스트는 출처 누락과 존재하지 않는 출처만 다룬다.
- 제안 마트가 지정된 출처는 같은 마트에서만 참조하게 한다. `store_id IS NULL`을 공유 출처로 유지할 경우 별도 허용 규칙으로 명시한다. 가격 INSERT와 행사 INSERT·UPDATE에서 동일 마트 성공, 다른 마트 거부, 허용된 공유 출처를 검증한다.

### S2 · REPEATABLE READ에서 정정된 원본도 철회가 커밋된다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:439`, `:465` · `docs/db/schema.md:98` · `apps/api/tests/db/test_concurrency.py:165`.
- 재현 조건 두 `app_api` 트랜잭션 중 철회 세션이 먼저 원본을 읽고, 다른 세션이 정정을 커밋한 뒤 철회를 실행했다. 격리 DB에서 `READ COMMITTED`는 철회가 `23000/price_records_revoke_not_superseded`, `SERIALIZABLE`은 `40001`로 종료됐다. `REPEATABLE READ`는 둘 다 커밋했고 원본의 `(철회됨, 후속 정정 존재)`가 `(true, true)`였다.
- 원인 정정 세션의 행 잠금은 원본에 새 행 버전을 기록하지 않는다. 철회 세션이 유지한 스냅샷은 후속 정정 행을 보지 못한다. 공유 로컬의 기본 격리는 `READ COMMITTED`이며 X4는 기본 격리 수준을 쓴다. [PostgreSQL 17 트랜잭션 격리](https://www.postgresql.org/docs/17/transaction-iso.html)
- 제안 지원 격리 수준을 T08 트랜잭션 계약으로 문서화하고 실제 연결에서 보장한다. DB 규칙을 격리 수준과 무관하게 보장하려면 정정과 철회가 같은 상태를 갱신하도록 설계한다. 철회 세션의 스냅샷을 먼저 확정한 경우의 커밋 결과를 회귀 테스트에 포함한다.

### S2 · 후속 함수의 기본 권한을 P6 테스트가 놓친다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:509`, `:527` · `apps/api/tests/db/test_privileges.py:150`.
- 재현 조건 격리 DB의 롤백 트랜잭션에서 `postgres`로 후속 `app` 함수를 생성했다. P6가 검사하는 ACL 행은 0건이었지만 `has_function_privilege('anon', ..., 'EXECUTE')`는 `true`였다. 현재 `anon`의 `app` 스키마 USAGE는 `false`다. T04의 기존 함수는 생성 후 PUBLIC 권한을 명시적으로 회수한다.
- 원인 새 함수는 기본 PUBLIC EXECUTE를 받으며 스키마 범위 REVOKE로 전역 기본 권한을 제거할 수 없다. 현재 테스트는 `anon`·`authenticated` 직접 GRANT만 조회한다. [PostgreSQL 17 기본 권한](https://www.postgresql.org/docs/17/sql-alterdefaultprivileges.html)
- 제안 후속 `app` 함수를 만드는 migration에 PUBLIC EXECUTE 회수와 필요한 역할의 명시적 GRANT를 포함한다. 테스트에서 실제 새 객체의 유효 권한을 `anon`·`authenticated`·`service_role` 대상으로 검증한다.

## 직접 검증

- **API와 DB 테스트** · 지정 worktree에서 `pnpm api:check` 종료 0. Ruff lint·format 통과, Pyright 오류 0, pytest **555 passed in 41.22s**. DB 테스트는 별도 루프백 컨테이너의 PostgreSQL 17.5와 최소 Auth·Storage 스키마를 사용했다. P8~P10은 별도 실행 역할로 실제 접속했다. P4 세 건은 실행 중인 로컬 Supabase Data API에서 기본 GET 404, `app` 프로필 GET·빈 JSON 객체 POST 406을 확인했다. X1~X4 각 20회 반복이 포함됐다.
- **마이그레이션** · 기준 커밋에 선행 도메인 migration이 없으며 T04 파일 1개다. 지정 커밋에서 추출한 SQL을 격리 DB에 트랜잭션으로 적용했다. 격리 DB의 도메인 스키마만 비운 뒤 기존 `app_api`를 남기고 한 번 더 적용했다. 두 번 모두 종료 0, 역할 OID 동일, 덤프 SHA-256 `f46c908d7de04a755ea846865ff456540dbed7d08c49de7598f3609dc94131ac`. 공유 PostgreSQL 17.12의 적용 이력은 `20261211090000`이며 공유·격리 `app` 스키마 덤프의 버전 헤더·덤프 제한 키·빈 줄을 정규화한 SHA-256은 둘 다 `35122665ada3499863f4899623dd81eebbaee287c28a6268582ea28a9ca8e984`.
- **권한·함수** · 공유 DB 카탈로그에서 도메인 테이블 12개 모두 RLS 활성, `app_api` 소유 테이블 0개, `anon`·`authenticated`·`service_role`의 스키마 USAGE 및 테이블 권한 0개. `app_api`는 NOBYPASSRLS이며 상위 역할 멤버십 0개. 함수 5개 모두 호출자 권한과 빈 `search_path`를 사용한다. API 실행 연결은 문서의 전용 로그인 역할을 사용해야 한다. Supabase 운영의 `postgres`도 제한된 역할이므로 권한·노출 설정은 Preview에서 확인해야 한다. [Supabase 역할과 제한](https://supabase.com/docs/guides/database/postgres/roles-superuser) · [커스텀 스키마 노출 설정](https://supabase.com/docs/guides/api/using-custom-schemas)
- **금액·수량·기간·바코드** · 1원과 99,999,999원 경계, 정상가 미확인 NULL, 정상가 ≥ 판매가, NaN 거부, 양수 수량·묶음 개수, 기간 순서, GTIN-14 체크섬과 UPC-A/EAN-13 정규화 중복을 확인했다. 정상가 양수는 기존 두 CHECK의 결합으로 보장된다. 제약 테스트는 관련 케이스에서 SQLSTATE와 제약 이름을 함께 확인한다.
- **구현 판단** · MULTIBUY에만 구매·증정 양수 열을 두고 실결제액의 뜻을 문서화했다. 단위 코드와 DB/API 상수가 일치한다. 멱등성 키의 복수 세션 중복 거부는 X1에서 확인했고, 재시도 시 동일 키를 만드는 계약은 T08·T17 범위다. 숫자형 입력을 정수 DB 열에 직접 넣으면 반올림될 수 있어 T08은 `Won`과 상한 검사를 쓰기 전에 적용해야 한다. `published_at`의 ADD 시점 결정과 불변성은 현재 문서에 일치하며, 검수 승인과 공개의 원자성은 T17 범위다. `.env.example`의 전용 역할·비밀번호 자리표시자는 DEVELOPMENT의 로컬 설정 절차와 일치한다.
- **테스트 격리** · 일반 DB 픽스처는 롤백하고, 실제 로그인 역할·관리자 픽스처와 X1~X4는 격리 DB에 커밋 후 정리한다. 프로세스 강제 종료 시 `finally` 정리가 보장되지 않으므로 해당 검증은 전용 테스트 DB에서 실행하는 것이 사전 전략의 격리 조건에 맞는다.

## 확인 필요 및 보류 해제 조건

- 공유 DB reset 연속 2회 종료 0, 스키마 덤프 동일, `db diff` 변경 없음은 claude-2·claude-main 보고다. 직접 수행한 반복 적용은 위의 격리 PostgreSQL 검증이다. 운영 Supabase·풀러 로그인·Windows·CLI의 migration 파일 트랜잭션 단위는 확인 필요.
- S1 세 건을 수정하고, 해당 회귀 케이스와 전체 DB 검증을 수정 커밋에서 다시 실행한 다음 독립 재리뷰를 받는다. S2의 격리 수준 계약 및 기본 권한 처리도 재리뷰에서 확인한다.

## 재리뷰 1

- 판정 **지적 있음 · 반영 보류**. 기존 S1 출처 무결성의 동시 쓰기 경로가 남아 있으며, 새 S2 시간 역전이 확인됐다.
- 대상 PR #10, `feat/T04-db-schema`의 `07e97cd..f0a45407e721965333c5c6aeadd658d18ab026ef`. 구현 `b44d8ad`, 문서 `f0a4540`. 지정한 `ddooby-mart-claude-2` worktree로 검증했다.

### 기존 지적 재검증

| 지적 | 결과 | 근거 |
|---|---|---|
| 일괄 정정 순환 | 해소 | 서로를 참조하는 두 행은 `23503/price_records_supersedes_fkey`로 거부됐다. 기존 원본을 정정하는 경우와 같은 SQL의 앞 행을 정정하는 순차 체인은 통과했다. 행이 먼저 존재해야 한다는 조건으로 순환을 차단하면서 같은 트랜잭션의 일괄 처리도 가능하다. |
| 마트별 상품 매핑 변경 | 해소 | `app_api`의 상품·마트 변경은 `42501`, 소유자의 변경은 `23000/store_products_immutable_columns`로 거부됐다. 표시명·활성 상태 변경은 성공했다. 행사 마트·출처·기간을 고정하고 제목·설명·활성 상태 수정을 허용하는 정책도 테스트와 일치했다. 기간·출처 정정은 새 행사 등록 후 기존 행사 비활성화로 처리한다. |
| 다른 마트 출처 연결 | 일부 해소 | 이미 커밋된 다른 마트 출처를 가격·행사에 붙이는 원래 재현은 `23000/*_source_store_match`로 거부됐다. 공유 출처와 동일 마트 출처는 통과했다. 동시 등록과 소유자 갱신 경로는 아래 S1에 남긴다. |
| REPEATABLE READ 정정·철회 동시 성공 | 해소 | 세 격리 수준 × 두 승자 순서 × 잠금 대기·기존 스냅샷 12건을 실행했다. READ COMMITTED는 기존 `23000` 제약 이름, REPEATABLE READ·SERIALIZABLE은 `40001`로 두 번째 작업이 종료됐다. 최종 행과 정정 연결도 테스트가 확인했다. |
| 후속 함수 PUBLIC EXECUTE | 해소 | 격리 DB의 롤백 트랜잭션에서 새 함수를 만들었다. `app`의 함수 EXECUTE는 `anon`·`authenticated`·`service_role` 모두 false였다. `public`의 함수는 세 역할 모두 true, `app_api`는 false였다. 공유 DB의 카탈로그에도 `public`·`storage`에 세 역할의 스키마별 기본 GRANT가 있다. 전역 기본 권한 변경은 이후 생성 함수에 적용되므로, 후속 함수 호출자가 PUBLIC 기본값에 의존하지 않도록 명시적 GRANT가 필요하다. [PostgreSQL 17 기본 권한](https://www.postgresql.org/docs/17/sql-alterdefaultprivileges.html) |

### S1 · 출처 등록과 가격·행사 쓰기가 겹치면 마트 일치 검사를 건너뛴다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:524`, `:619` · `docs/db/schema.md:67` · `apps/api/tests/db/test_reference_integrity.py:132`.
- 재현 조건 격리 DB의 READ COMMITTED에서 B마트 출처를 다른 트랜잭션에 등록하고 커밋을 지연했다. A마트의 가격 정정이 원본 행 잠금을 기다리는 동안 B마트 영수증 출처를 커밋한 뒤 잠금을 해제했다. `app_api`로 정정이 성공했고 커밋 후 마트 불일치가 확인됐다. A마트 행사도 같은 방식으로 기존 마트 FK의 잠금 대기 중 B마트 전단지 출처가 커밋되면 잘못된 출처가 저장됐다.
- 원인 두 INSERT 트리거가 조회 결과 없음과 공유 출처의 `store_id IS NULL`을 동일하게 취급한다. 먼저 실행된 출처 검사에는 행이 보이지 않고, 뒤의 FK 검사에는 커밋된 행이 보인다. FK는 ID의 존재만 검사한다. 별도 롤백 검증에서 소유자가 이미 쓰인 출처의 `store_id`를 변경해도 가격과 행사 양쪽에 불일치가 생겼다.
- 제안 출처가 조회되지 않으면 각각의 출처 FK 오류로 종료하고, 조회에 성공한 행에서만 공유 출처와 마트 일치를 판정한다. 출처의 마트 귀속을 DB에서 불변으로 두거나 참조된 출처의 변경을 제한한다. 기존 NOT NULL·FK 오류 매핑과 정상 공유 출처 경로를 유지하면서 두 동시성 재현과 소유자 변경을 회귀 테스트한다.

### S2 · 정정·철회 시간이 원본의 공개 시간보다 앞설 수 있다

- 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:353`, `:469`, `:480`, `:513`, `:561` · `apps/api/tests/db/test_price_history.py:228`.
- 재현 조건 READ COMMITTED에서 먼저 시작한 트랜잭션 A가 쿼리한 뒤, B가 가격 두 건을 등록하고 커밋했다. A가 두 가격을 확인한 후 하나를 정정하고 다른 하나를 철회해 커밋했다. 원본의 `created_at`·`published_at`은 `08:58:26.704286 UTC`, 정정본의 생성·공개 시각과 원본의 `superseded_at`, 별도 기록의 `revoked_at`은 모두 `08:58:26.606682 UTC`였다. 원본이 공개되기 약 98ms 전에 정정·철회된 상태가 저장됐다.
- 원인 `now()`는 서버의 트랜잭션 시작 시각이다. READ COMMITTED는 새 문장에서 이후 커밋된 원본을 읽을 수 있으므로, 서버 시간 강제만으로 이력의 시간 순서가 성립하지 않는다. 기존 시각 테스트는 입력 시각 조작과 동일 트랜잭션 내 동작을 확인한다. [PostgreSQL 17 현재 시각 함수](https://www.postgresql.org/docs/17/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT)
- 제안 DB가 원본 확인과 잠금 이후 전이 시각을 정하고, 정정본과 원본 정정 표시에 같은 사건 시각을 사용한다. 같은 트랜잭션의 일괄 정정은 허용하면서, 정정·철회가 대상의 생성·공개 시각보다 이른 경우를 방지하는 회귀 테스트를 추가한다.

### 추가 확인과 보류 해제 조건

- `superseded_at` UPDATE 권한을 받은 `app_api`로 정정 없이 설정, 정정 표시 제거, 정정 표시를 다른 시간으로 변경을 각각 시도했다. 모두 `23000/price_records_superseded_requires_correction`으로 거부됐고 행 삽입을 통한 정정 표시는 정상 기록됐다.
- 지정 worktree에서 **`pnpm api:check` 종료 0, 615 passed in 51.17s**. Ruff lint·format과 Pyright도 통과했다. PostgreSQL 17.5 격리 컨테이너에 지정 커밋 SQL을 적용했고, HTTP 테스트 세 건은 기존 로컬 Supabase Data API를 사용했다. 격리·공유 DB의 정규화 `app` 덤프 SHA-256은 모두 `2647d29b7d76227262c234f2791cbf6e25bcff0dc08657f136e2a4a34720aaa0`이었다.
- 수정 대상 SQL SHA-256은 `b2ca4e3b992a4ebaeb818ecdadfa16304a1041825815aa85272f8164c6caac4a`. 공유 DB reset 2회·`db diff`는 전달받은 검증이다. 운영 기본 권한·풀러는 확인 필요.
- 보류 해제는 가격·행사의 출처 일치 회귀를 수정한 커밋에서 다시 검증한 뒤 판단한다. 시간 역전 수정 여부도 다음 재리뷰에서 확인한다.

## 재리뷰 2

- 판정 **통과 · codex-main 반영 보류 해제**. 직전 S1과 S2가 모두 해소됐다. 아래 운영 조건은 지원되는 T04 실행 역할의 경로와 분리해 기록한다. 듀얼 검증의 최종 반영 판단에는 상대 리뷰 결과가 필요하다.
- 대상 PR #10, `feat/T04-db-schema`의 `f0a4540..4ac5847f79d19f322045ff90d1441b33474b50b4`. `ddooby-mart-claude-2` worktree의 HEAD와 diff를 확인했다.

### 직전 지적 재검증

| 지적 | 판정 | 직접 검증 |
|---|---|---|
| S1 · 미커밋 출처가 FK 검사 전에 커밋되는 경합 | 해소 | READ COMMITTED에서 출처 등록을 미커밋 상태로 두고 가격 정정과 행사 INSERT를 각각 실행했다. 가격 정정은 `23503/price_records_source_id_fkey`, 행사는 `23503/promotions_source_id_fkey`로 출처 커밋 전에 종료됐다. 소유자의 `store_id`·`source_type` UPDATE는 `23000/price_sources_immutable_columns`, 실행 역할의 UPDATE는 `42501`로 거부됐다. 정상 공유 출처와 동일 마트 출처도 기존 테스트에서 통과했다. 위치 `supabase/migrations/20261211090000_t04_domain_schema.sql:524`, `:625`, `:639`. |
| S2 · 정정·철회가 원본보다 이른 시각으로 기록 | 해소 | 먼저 시작한 READ COMMITTED 트랜잭션이 뒤에 등록·커밋된 가격 두 건을 정정·철회했다. UTC 기준 원본 공개 `09:10:10.774303` → 정정본 공개 및 원본 정정 표시 `09:10:10.842644`, 철회 대상 공개 `09:10:10.792086` → 철회 `09:10:10.864294`였다. 정정 원본 잠금 후 시각을 정하고, AFTER 트리거가 같은 값을 원본에 보존한다. 위치 같은 SQL `:410`, `:493`, `:560`, `:573`. |

실행 역할은 `created_at`·`published_at`·`superseded_at`·`revoked_at`의 INSERT 권한이 없다. 소유자가 넘긴 생성·공개 시각과 철회 요청 시각은 트리거가 덮어쓴다. `revoked_at` UPDATE는 철회 진입점이며 `superseded_at` UPDATE는 호출자 권한 트리거가 사용한다. 이전 재리뷰의 세 격리 수준 정정·철회 경합과 순환·이력 불변성 테스트도 통과했다.

### 반영 보류에 해당하지 않는 운영 조건

- **S2 · 소유자 작업에서 출처 UUID 재사용**. 위치 같은 SQL `:524`, `:625`, `:639` 및 `docs/db/schema.md:69`. 격리 DB에서 DB 소유자가 참조가 아직 없는 A마트 출처를 삭제하고 같은 UUID를 B마트 출처에 등록했다. 그 사이 A마트 정정·행사 쓰기가 이전 출처를 읽고 다른 행의 잠금을 기다리도록 했고, 교체를 커밋한 뒤 두 쓰기에서 마트 불일치가 저장됐다. FK RESTRICT는 이미 연결된 참조의 삭제를 제한한다. `app_api`는 출처 UPDATE와 DELETE 권한이 없으며 T04의 지원된 출처 등록·사용 경로에서 동일 UUID 교체를 수행할 수 없다. T08의 출처 처리와 운영 데이터 이관에서 UUID 재사용을 피하고, 온라인으로 같은 UUID의 출처를 교체해야 하는 요구가 생기면 그 작업을 열기 전에 DB에서 출처 행의 동일성을 보장한다. [PostgreSQL 17 행 잠금](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS)
- **S3 · 시스템 시계 역행 시 쓰기 거부**. 위치 같은 SQL `:410`, `:493`, `:560`. 서버 시계가 원본 공개 시각 이전으로 돌아가면 두 CHECK 중 해당 제약이 `23514`로 철회나 정정을 롤백한다. 이력의 시간 역전은 커밋되지 않는다. 시스템 시계 변경은 실행하지 않았고 CHECK 식과 카탈로그로 판단했다. T08에서 이 오류를 일반 사용자 입력 오류와 구분해 처리할 수 있다.
- **S3 · 시각 설명 정합성**. SQL `:443`–`:444` 주석의 `now()`는 현재 동작과 다르다. `docs/db/schema.md:111`의 원본 커밋 표현은 다른 트랜잭션의 원본을 읽는 경우에 해당하며 같은 트랜잭션의 순차 정정도 허용된다. 행별 서버 시각은 표시·감사용이므로 T09·F-11에서 커밋 순서나 증분 동기화 위치로 쓰면 안 된다. T05의 후속 Auth hook 등은 실제 호출 역할에 함수 EXECUTE를 부여하는 계약을 이어받는다. [PostgreSQL 17 현재 시각 함수](https://www.postgresql.org/docs/17/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT)

### 실행 근거와 확인 필요

- `pnpm api:check` 종료 0. Ruff lint·format, Pyright 오류 0, pytest **626 passed in 53.98s**. 지정 커밋 SQL을 적용한 별도 PostgreSQL 17.5 컨테이너에서 DB 테스트를 실행했다. 로컬 Supabase Data API의 HTTP 테스트 3건도 포함했다.
- 공유 PostgreSQL 17.12와 격리 DB의 정규화 `app` 스키마 덤프 SHA-256은 모두 `ec67eb44f68a3dc5229f53eeff27c81232cb0fb0403f1085e23a731025128298`이다. 검토 migration 파일 SHA-256은 `1ab792d71833c8b14a1aef9292d53466e72c66771fd830858168029ae385aca4`이다.
- 공유 DB reset 2회·diff, 경합 10회 반복 및 변이 실험은 claude-2·claude-main 보고다. 운영 Supabase 권한과 연결 풀러는 확인 필요.
