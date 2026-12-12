통과

# T07 독립 리뷰 · 2026-12-12

**반영 보류.** PR #16에서 GS1 회사 내부용 바코드가 전역 상품 식별자로 저장되고 소비자 조회에도 노출된다. 띄어쓰기 유무만 다른 바코드 없는 상품도 두 건으로 저장된다. PR #15에서는 서로 다른 카테고리의 상품군이 등록과 확인 화면에서 같은 이름으로 표시된다.

- 공통 기준 `f351dd4ed6fc4f8d84b50ed472d333f51998c545`
- PR #16 API·DB `9786e3318a3f83b791ecebdf1f263bbcc1ba14d0` · `feat/T07-api-products` · `ddooby-mart-claude-2`
- PR #15 웹 `6500bdb644a6d3c1ca57a3d62f53a2cbfaa978cb` · `feat/T07-web-products` · `ddooby-mart-claude-1`

## 지적

### S1-1 · PR #16 · 매장 내부용 RCN-12가 소비자 상품 조회에 노출

Python과 DB가 같은 접두 판정을 공유하지만, GS1 General Specifications 26.0 §2.1.11.3 Figure 2-1에 있는 UPC Prefix 0의 회사 내부용 LAC/RZSC 일부를 분류하지 않는다. 시험 범위를 인수인계의 열거 접두에서 사용자 결정이 참조한 GS1 매장 내 유통 범위까지 넓혀 확인했다. [Python barcode.py:35](../../ddooby-mart-claude-2/apps/api/app/core/barcode.py#L35) · [DB migration:57](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L57) · [GS1 26.0 §2.1.11.3, p.115](https://ref.gs1.org/standards/genspecs/#page=115)

재현은 GS1 표준 Figure 2-1의 12자리 확장 예시 `001000000052`, `007999000097`를 사용했다. 두 건 모두 체크 숫자 검증이 참이고 DB의 `gtin_is_restricted`는 거짓이다. 소비자 조회가 등록 전 404를 반환했고, 관리자 바코드 추가가 각각 201을 반환한 뒤 같은 조회가 추가한 상품으로 200을 반환했다. 대조군 `000000123457`, `402000000002`, `201200000009`는 등록·조회 모두 422를 반환했다. 회사별 재사용이 허용되는 코드라 다른 매장 상품의 스캔이 이미 연결된 상품으로 해석될 수 있다.

제안은 GS1의 내부 번호 형식을 표준 예시와 함께 명시하고 API·DB·이관 전 검사에 같은 판정을 반영하는 것이다. 12자리 원문과 앞을 0으로 채운 같은 번호의 등록·소비자 조회가 모두 422 `restricted_barcode`인지, DB INSERT도 거부하는지 확인한다. 정상 UPC의 허용 경계도 함께 검증한다.

### S1-2 · PR #16 · 띄어쓰기 유무로 바코드 없는 같은 상품이 분리

요청서의 사용자 결정은 띄어쓰기 차이를 같은 상품으로 취급한다. 상품 식별 인덱스는 T06 마트 이름 키를 사용한다. 이 키는 연속 공백을 한 칸으로 접고 내부 공백 한 칸을 유지한다. 구현 문서는 이 동작을 `띄어쓰기 연속`으로 좁혀 적었다. [상품 식별 인덱스:147](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L147) · [T06 이름 키:10](../../ddooby-mart-claude-2/supabase/migrations/20261211120000_t06_catalog_rules.sql#L10) · [API 계약:286](../../ddooby-mart-claude-2/docs/api/contract.md#L286)

재현은 같은 상품군·브랜드·규격 `120 g × 5`에 원산지·속성·바코드 없이 `QA 신라면`과 `QA 신 라면`을 차례로 등록하는 것이다. 두 POST가 모두 201을 반환했다. 대조군 `ＱＡ   신라면`과 전각·소문자 브랜드, `0.120 kg × 5` 조합은 409였다. 별도 상품 ID가 생겨 마트와 가격 기록을 따로 연결할 수 있다.

제안은 원 결정에 맞춰 상품 식별 키의 내부 공백 유무를 정규화하고, 등록·이름 변경·이동·이관 충돌을 함께 검증하는 것이다. 공백 한 칸을 상품 구별에 쓰려는 의도라면 `신라면`과 `신 라면`을 예로 사용해 사용자 결정 문구를 먼저 확정한다.

### S2-1 · PR #15 · 상품군 선택과 확인 화면에서 이름이 같은 카테고리를 구분할 수 없음

등록 폼은 카테고리 이름으로 선택지를 묶고, 옵션에 상품군 이름만 표시한다. 확인 화면도 카테고리 이름과 상품군 이름으로만 표시한다. DB는 카테고리 코드가 달라도 같은 카테고리 이름을 허용하고, 상품군 이름 고유성은 카테고리 내부에 적용한다. [product-create-form.tsx:174](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-create-form.tsx#L174) · [선택지:225](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-create-form.tsx#L225) · [확인 화면:468](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-create-form.tsx#L468)

재현은 같은 표시명·기준 단위를 가진 서로 다른 카테고리에 같은 이름의 상품군을 하나씩 두고 상품 등록 화면을 여는 것이다. Chromium 390px에서 동일한 선택지가 한 그룹에 두 번 나타났다. 두 번째 항목으로 확인·등록하자 의도한 UUID와 규격이 DB에 정확히 저장됐지만, 확인 화면에는 어느 카테고리인지 구별할 정보가 없었다. 오선택 후에는 상품의 카테고리 이동 제한 때문에 기존 상품에서 수정할 수 없다.

제안은 카테고리 ID를 기준으로 선택지를 묶고, 표시명이 겹칠 때 카테고리 코드를 옵션과 확인 화면에서 보여 주는 것이다. 같은 이름·기준 단위 조합에서 키보드로도 두 선택지를 구별할 수 있는지 확인한다.

### S2-2 · PR #16 · 바코드 삭제 경합에서 연결 대상 없는 409가 반환

바코드 INSERT에서 중복이 나면 세이브포인트를 되돌린 뒤 새 SELECT로 연결 상품을 찾는다. 그 사이 기존 연결이 삭제되면 `product_id`가 없는 409가 나가고, 메시지는 이미 다른 상품에 등록됐다고 안내한다. 계약은 바코드 409에 연결 상품 ID를 포함한다. [service.py:153](../../ddooby-mart-claude-2/apps/api/app/modules/product/service.py#L153) · [repository.py:173](../../ddooby-mart-claude-2/apps/api/app/modules/product/repository.py#L173) · [API 계약:291](../../ddooby-mart-claude-2/docs/api/contract.md#L291)

격리 DB에서 A에 연결하고 B의 추가 요청이 실제 UNIQUE 위반을 받은 직후의 조회 지점에 동기화를 넣었다. 별도 DELETE 요청을 204로 끝낸 뒤 조회를 재개하자 B의 요청은 `product_id` 없이 409, 공개 조회는 404였다. 이후 C에 다시 붙이기는 201이고 공개 조회는 C를 가리켰다. 고유성은 유지됐다.

제안은 충돌 행이 사라졌을 때 제한된 재시도나 별도 재시도 응답을 정의하는 것이다. 연결 대상으로 안내하는 409는 실제로 찾은 상품 ID와 함께 반환한다.

## 추가 관찰 및 확인 필요

- 상품에 유효 GTIN을 붙인 뒤 같은 식별 키에 제조사만 다른 상품을 생성하면 409였다. 현재 인덱스는 바코드 보유 여부를 구별하지 않으며, 바코드는 상품 생성 후에만 연결한다. 다른 GTIN을 가진 실물도 같은 식별 키로 접는 것이 제품 의도인지 확인 필요. 별개 상품을 허용한다면 상품과 첫 바코드를 함께 등록하는 경로 및 마지막 바코드 삭제 시 중복 규칙도 정의해야 한다. [상품 생성 스키마:47](../../ddooby-mart-claude-2/apps/api/app/modules/product/schemas.py#L47) · [인덱스:152](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L152)
- 별칭 추가 시 현재 이름과 같은 키는 422지만, 이름을 기존 별칭으로 PATCH하면 200이며 두 값이 함께 남는다. T22 검색에서 이름·별칭이 중복될 때 상품 ID 단위로 처리할지, 이름 변경 시 별칭을 정리할지 확인 필요. [service.py:120](../../ddooby-mart-claude-2/apps/api/app/modules/product/service.py#L120) · [별칭 생성:177](../../ddooby-mart-claude-2/apps/api/app/modules/product/service.py#L177)
- 이관의 단위 호환 트리거는 INSERT 전용이다. 별도 이관 DB에서 기존 `mL` 상품·`g` 카테고리를 넣고 T07을 적용하니 migration은 성공하고 문서의 사전 검사에는 1행이 나왔다. 같은 조건의 신규 상품은 DB가 `23000 products_unit_compatible`로 거부했다. 운영 대상 DB의 사전 검사 결과는 확인 필요. [DB migration:225](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L225) · [이관 전 확인:123](../../ddooby-mart-claude-2/docs/db/schema.md#L123)

## 직접 실행한 검증

| 범위 | 결과 |
|---|---|
| PR #16 API | 별도 로컬 Supabase 프로젝트, PostgreSQL 17.12에서 T04→T06→T07 적용. 실제 로컬 Auth·Data API를 포함한 `pnpm api:check`의 Ruff·Pyright 통과, pytest **1,086 통과 · 0 건너뜀** |
| PR #15 웹 | 지정 커밋에서 만든 임시 복사본으로 `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` 종료 0. Vitest **256 통과** |
| 상품 변경·공개·이관 | 기존 스위트에서 같은 정규화 키·단위 환산·불변 열·카테고리 이동·속성·공개 비활성·migration upgrade 검증. 별도 실행에서 200자 이름으로 발급된 1,156자 커서를 그대로 이어 받아 다음 상품을 확인. 스위트의 최대 1,714자 커서와 목록 종류 불일치 거부 검증도 통과 |
| 마트별 상품 경합 | 지역 또는 상품군의 비활성화 트랜잭션이 먼저 행을 잠근 상태에서 연결 POST를 실행. `pg_blocking_pids`로 대기를 확인한 뒤 비활성화를 커밋하자 각각 422 `store_id`·`product_id`. 정상 연결 201 뒤 부모 비활성 시 공개 상세 404와 관리자 `effective_active=false` 확인 |
| 관리자 브라우저 | 격리 Auth로 Chromium 390px 실제 로그인. 상품 등록 확인에서 `0.120kg × 5`와 같은 API 저장 규격을 확인했고, 확인 제목과 등록 완료 제목의 포커스를 검사. 호환되지 않는 단위는 API 422 후 해당 단위 필드로 포커스가 이동하고 `aria-invalid=true`. 시나리오에서 브라우저의 FastAPI 직접 요청 0건, 성공 DOM·오류 RSC/DOM에 해당 브라우저 세션 access token이 없음을 확인 |
| diff 검사 | API `git diff --check` 종료 0. 웹은 `store-products.tsx:460` EOF 공백 줄 1건으로 종료 2 |

검증은 두 지정 커밋과 격리 환경에서 수행했다. 격리 Supabase 컨테이너·볼륨·네트워크를 정리했고, 기존 공유 DB 컨테이너가 같은 ID로 계속 실행 중임을 확인했다. 실제 매장 스캐너·운영 Supabase·배포 상태는 확인 필요. 상대 리뷰어의 결과는 열람하지 않았다.

**보류 해제 조건**은 S1-1의 GS1 예시·정상 대조군 재검증과 S1-2의 사용자 결정에 맞춘 식별 규칙 확정 및 재검증이다. PR #15·#16의 수정 커밋과 함께 S2 재현도 다시 확인한다.

## 재리뷰 1

**지적 있음 · 반영 보류 유지.** RCN-12와 바코드 409 경합 지적은 해제했다. 공백 하나로 같은 상품이 분리되는 경우가 한글 자모 입력에 남았다. 카테고리 이름이 자동 표시명과 겹치면 상품군도 여전히 구별할 수 없다.

- PR #16 API·DB `9786e33 → 956dd3e21754883844e9f567dcd733370607976a`
- PR #15 웹 `6500bdb → 8a2fe99 → 9133bbf311d7ea80274fc9a16d1a78876ed3f59c`. `8a2fe99..9133bbf`에서 `apps/web` 변경 없음.

### 기존 지적별 판정

- **S1-1 해제 · PR #16.** GS1 예시 `001000000052`, `007999000097`를 각각 12·13·14자리로 보내 관리자 등록과 소비자 조회 12건이 모두 422 `restricted_barcode`임을 확인했다. DB 직접 쓰기의 체크 제약과 정상 UPC 대조군(아래 `000999`, 위 `008000` 포함)은 전체 테스트에서 통과했다. 별도 실행에서 12자리 `000000~009999` 접두 10,000개를 체크 숫자까지 채워 Python·DB 판정이 전부 일치함을 확인했다. [barcode.py:35](../../ddooby-mart-claude-2/apps/api/app/core/barcode.py#L35) · [DB migration:85](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L85) · [GS1 26.0 §2.1.11.3](https://ref.gs1.org/standards/genspecs/#page=115)
- **S1-2 유지 · PR #16.** 기존 `QA 신라면` / `QA 신 라면`과 전각·대소문자 변형은 409로 고쳐졌다. 그러나 이름만 `신라면`과 `ᄉ ᅵᆫ라면`으로 다르게 만들어 같은 상품군·브랜드·규격에 등록하면 두 POST가 모두 201을 반환한다. 이름의 차이는 U+0020 공백 하나다. 첫 번째의 키는 합성형 `신라면`, 두 번째의 키는 분해형 `신라면`이다. 두 표기로 각각 `q` 검색하면 반대쪽 상품이 빠지고, T06부터 이 두 행을 가진 격리 DB에 T07을 적용해도 서로 다른 두 키가 남았다. [DB migration:55](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L55) · [상품 인덱스:182](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L182) · [검색 repository.py:46](../../ddooby-mart-claude-2/apps/api/app/modules/product/repository.py#L46)
  - NFKC가 공백 때문에 자모를 합치지 못하고, 공백 제거 후 재정규화가 없어서 키가 갈린다. 공백을 제거한 결과를 다시 정규화한 뒤 비교하도록 키를 수정하고, 상품·상품군·별칭 고유 인덱스, 검색 및 이관 전 검사에 같은 키를 적용해 재검증한다. 합성형과 분해형 사이의 공백 비교도 회귀 테스트에 넣는다.
- **S2-1 유지 · PR #15.** 원래의 동일 이름 카테고리 두 개는 `이름 (code)`로 구별됐다. 다만 카테고리 A·B의 이름을 각각 `라면`으로 두고 A의 코드를 `ramen-a`, C의 실제 이름을 `라면 (ramen-a)`로 만들면 A의 자동 표시명과 C의 실제 이름이 같다. 동일 기준 단위와 동일 상품군 이름을 사용한 Chromium 390px 실험에서 A·C의 선택지 문구, optgroup 라벨, 등록 확인 문구가 모두 같았다. C를 선택한 등록은 C의 UUID로 저장됐다. [catalog.ts:134](../../ddooby-mart-claude-1/apps/web/src/lib/admin/catalog.ts#L134) · [선택지 product-create-form.tsx:230](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-create-form.tsx#L230) · [확인 화면:462](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-create-form.tsx#L462)
  - 선택지와 등록 확인에 카테고리 코드를 일관되게 표시해 저장된 이름이 생성 표시명과 겹쳐도 구별할 수 있게 한다. 동일 이름 두 개와 생성 표시명을 실제 이름으로 쓰는 세 번째 카테고리를 함께 검증한다.
- **S2-2 해제 · PR #16.** 한 번 사라지는 충돌은 재시도로 201이 되는 시나리오가 전체 테스트에서 통과했다. 별도 테스트에서는 실제 UNIQUE 위반 후 조회를 일시 정지하고 별도 트랜잭션에서 충돌 행을 삭제했다. 다른 상품으로 번갈아 연결해 세 번 모두 충돌 행이 사라지게 하자 `409 conflict_retry`만 반환되고 공개 조회는 404였다. 같은 요청을 다시 보내면 201이고 공개 조회도 요청한 상품을 가리켰다. 웹의 재시도 안내와 링크 미표시는 Vitest에서 통과했다. [service.py:156](../../ddooby-mart-claude-2/apps/api/app/modules/product/service.py#L156) · [웹 products.ts:602](../../ddooby-mart-claude-1/apps/web/src/lib/admin/products.ts#L602)

### 신규 S2-R1 · PR #15 · 웹 별칭 판정이 API에서 허용하는 입력을 거부

Chromium에서 이름이 `ΟΣ`인 상품에 `ο ς` 별칭을 추가하면 웹은 상품 이름과 같은 별칭이라고 차단한다. 같은 본문을 관리자 API에 보내면 201로 저장된다. 공백을 지운 JS 키는 둘 다 `ος`이지만, PostgreSQL 17 `pg_c_utf8`의 단순 소문자 변환은 각각 `οσ`, `ος`다. 기존 웹 키는 이 입력의 내부 공백을 유지해 둘을 동일하다고 판정하지 않았다. [웹 compactKey:124](../../ddooby-mart-claude-1/apps/web/src/lib/admin/catalog.ts#L124) · [별칭 폼:238](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-identifiers.tsx#L238) · [API 이름 비교:147](../../ddooby-mart-claude-2/apps/api/app/modules/product/repository.py#L147) · [PostgreSQL 17 collation 문서](https://www.postgresql.org/docs/17/collation.html)

웹과 서버 액션에서 길이·형식을 검증하고, 이름과 같은 별칭인지의 판정은 DB 키를 쓰는 API 응답에 따르도록 한다. Unicode 대소문자 비교 자체를 바꿀 경우 고유 인덱스와 기존 데이터의 영향도 함께 확인한다.

### 직접 검증 및 보류 해제 조건

- 격리 Supabase PostgreSQL 17.12에서 `pnpm api:check` **1,120 통과 · 0 건너뜀**, Ruff·Pyright 통과. 웹 임시 복사본에서 lint·typecheck·test·build가 모두 종료 0, Vitest **261 통과**. 양쪽 수정 범위의 `git diff --check` 종료 0.
- DB 비교 함수의 `IMMUTABLE`·`STRICT`·`PARALLEL SAFE`와 세 고유 인덱스의 함수 사용을 확인했다. Python `\s` 공백 29개와 그 이웃을 포함한 69개 코드 포인트를 대조한 결과 공백 분류가 일치했다.
- T06에 `mL` 상품·`g` 카테고리를 남긴 이관 실험에서 수정된 migration은 `23514 products_unit_compatible`로 실패했다. 제품 행이 그대로이고 T07 함수 생성도 롤백됐다.
- Chromium 390px 실제 Auth 로그인 및 등록 화면을 검증했다. 확인 제목과 저장 후 상품 제목에 포커스가 이동했고, 확인 화면의 `0.120kg × 5`와 같은 규격이 선택한 상품군에 저장됐다.
- 격리 컨테이너·볼륨·네트워크를 정리했다. 테스트 시작 시의 공유 DB 컨테이너가 같은 ID로 실행 중임을 확인했다. 운영 데이터와 실제 스캐너는 확인 필요. 상대 리뷰 결과 열람 없이 검증했다.

**보류 해제 조건**은 S1-2의 한글 합성형·분해형 공백 변형이 등록·검색·이관에서 동일한 키로 처리되는지 확인하는 것이다. 다음 재리뷰에는 동일 표시명 충돌과 웹/API 별칭 판정도 다시 확인한다.

## 재리뷰 2

**지적 있음 · 반영 보류 유지.** 재리뷰 1에서 남은 세 지적은 해제했다. 이번 수정에서 안내한 이관 전 검사 절차를 따르면 검사 결과가 전부 0행이어도 T07 migration이 실패하는 새 지적이 남았다.

- PR #16 API·DB `956dd3e → 7f220bc74cd35ffc07bb60ae637bc59a3dde1643`
- PR #15 웹 `9133bbf → 88481da0044673ed465af1bce98f13fb61dcdb11`

### 기존 지적별 판정

- **S1-2 해제 · PR #16.** 같은 상품군·규격에서 `신라면`을 처음 등록하면 201이다. 자모 사이에 ASCII 공백 또는 전각 공백을 넣은 이름과 완성형 `신라면`은 모두 409를 반환하고, 네 표기로 검색하면 같은 상품 ID 한 건을 찾는다. 별도 PostgreSQL 17.12 검사에서 한글 완성형 음절 11,172개를 각 음절의 분해형 자모 사이에 공백을 넣은 문자열과 대조해 키 11,172쌍이 모두 같고 NFKC 정규형임을 확인했다. 라틴 결합 악센트·일본어 탁점도 확인했고, T06 마트 이름은 자모 사이의 공백 차이를 그대로 구분했다. 재리뷰 1의 두 상품을 T06 DB에 넣고 T07을 적용하자 `23505 products_identity_key`로 중단되고, 원래 두 행이 보존됐다. [DB migration:60](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L60) · [Unicode UAX #15 §1.4](https://www.unicode.org/reports/tr15/#Concatenation)
- **S2-1 해제 · PR #15.** 이름이 같은 카테고리 두 개와 첫 번째 카테고리의 자동 표시명을 실제 이름으로 가진 세 번째 카테고리에 같은 이름의 상품군을 넣었다. Chromium 390px에서 옵션 문구·optgroup 라벨·등록 확인값 3개가 각각 구별됐다. 세 번째 옵션을 저장하자 해당 상품군 ID와 확인 화면의 규격 `0.120 kg × 5`가 저장됐다. 상품 목록의 상품군 필터와 상품군 화면의 카테고리 필터에서도 세 항목을 구별했다. [catalog.ts:128](../../ddooby-mart-claude-1/apps/web/src/lib/admin/catalog.ts#L128) · [등록 옵션:230](../../ddooby-mart-claude-1/apps/web/src/components/admin/products/product-create-form.tsx#L230)
- **S2-R1 해제 · PR #15.** 이름 `ΟΣ`의 상품에 `ο ς` 별칭을 웹에서 추가해 API 저장과 화면 반영을 확인했다. 한글 상품명과 같은 키를 갖는 공백 낀 별칭은 API가 422 `same_as_name`을 반환했다. 웹이 해당 문구를 표시하고 별칭 필드로 포커스를 돌리며 `aria-invalid=true`를 설정했다. [별칭 액션:126](../../ddooby-mart-claude-1/apps/web/src/app/admin/product-actions.ts#L126) · [별칭 오류 매핑:625](../../ddooby-mart-claude-1/apps/web/src/lib/admin/products.ts#L625)

### 신규 S2-R2 · PR #16 · 이관 전 검사 안내대로 함수를 만들면 migration이 실패

이관 문서 4번은 T07 적용 전에 migration의 `app.product_text_key(text)` 함수 정의를 먼저 만들어 검사하라고 안내한다. 이번 수정에서 기존 대체식 안내가 빠졌고, 검사 후 함수 생성이 롤백되도록 하는 절차도 없다. migration은 같은 이름과 시그니처로 `CREATE FUNCTION`을 실행한다. [스키마 문서:129](../../ddooby-mart-claude-2/docs/db/schema.md#L129) · [DB migration:60](../../ddooby-mart-claude-2/supabase/migrations/20261212090000_t07_product_rules.sql#L60) · [PostgreSQL 17 CREATE FUNCTION](https://www.postgresql.org/docs/17/sql-createfunction.html)

새 격리 T06 DB에서 psql 기본과 같은 자동 커밋으로 migration의 해당 함수 정의를 실행하고, 문서의 검사 SQL 다섯 개를 그대로 실행했다. 결과는 `[0, 0, 0, 0, 0]`이었고, 바로 이어서 원본 T07 migration을 실행하자 `42723`과 함께 같은 인수 타입의 `product_text_key`가 이미 있다고 실패했다. 검사 함수 설치와 다섯 검사를 하나의 트랜잭션에서 실행하고 롤백한 뒤에는, 같은 DB에 같은 T07 migration이 성공했고 식별 고유 인덱스도 생성됐다.

**보류 해제 조건.** 이관 전 검사에서 만든 함수가 남지 않도록 문서에 `BEGIN … ROLLBACK`을 포함한 실행 절차를 제공하거나, 세션 임시 함수를 사용하도록 전체 검사 SQL을 맞춘다. 같은 절의 “3)은 migration이 막지 않으므로” 설명도 기존 행 위반 시 `23514 products_unit_compatible`로 중단되는 현재 동작과 맞춘다. 격리 T06 DB에서 배포자가 실행할 문서 절차로 검사 5개가 0행이고 검사 함수가 남지 않으며, 이어서 원본 migration이 성공하는지 확인한다.

### 직접 검증

- 격리 Supabase PostgreSQL 17.12에서 실제 로컬 Auth·Data API를 포함한 `pnpm api:check`를 실행했다. Ruff·Pyright 통과 및 **1,134 통과 · 0 건너뜀**.
- 웹 지정 커밋의 임시 복사본에서 lint·typecheck·test·build가 종료 0이고 Vitest **261 통과**. 두 수정 범위의 `git diff --check`도 종료 0.
- 테스트용 컨테이너·볼륨·네트워크를 정리하고 공유 DB 컨테이너가 검사 전과 같은 ID로 실행 중인 것을 확인했다. 운영 DB와 실제 스캐너는 확인 필요. 상대 리뷰 결과는 열람하지 않았다.

## 재리뷰 3

**통과 · S2-R2 반영 보류 해제.** PR #16 `7f220bc → c39a00ee043868cc77a49cd6757fce3d1bedf41d`에서 재리뷰 2의 이관 절차 해제 조건과 이번 수정분을 확인했다. 2026-12-12 사용자 결정에 따라 이 확인을 재리뷰 3회차로 기록한다. [PR #17](https://github.com/Ddoobyddooby/ddooby-mart/pull/17)

- 문서의 단일 블록은 `BEGIN`으로 시작해 `pg_temp.product_text_key`를 만들고 1)~5) 검사를 한 뒤 `ROLLBACK`으로 끝난다. 임시 스키마 이름을 맞춰 비교했을 때 함수 정의가 제품 migration과 일치했다. 기존 행 단위 불일치 시 `23514 products_unit_compatible`로 중단된다는 설명도 반영됐다. [schema.md:91](../../ddooby-mart-claude-2/docs/db/schema.md#L91)
- PostgreSQL 17.12의 격리 T06 DB에 정상 상품과 텍스트 정리 대상 상품을 하나씩 넣었다. 문서에서 꺼낸 SQL을 `psql -f`로 그대로 실행하니 다섯 결과가 `[0, 0, 0, 0, 0]`이고 롤백 직후 `pg_proc`의 `product_text_key`가 0개였다. 같은 세션에서 원본 T07 migration이 성공했고 상품 2행과 식별 고유 인덱스를 확인했다.
- `tests/db/test_t07_migration_upgrade.py` **26 통과**. 위반 5종별 검사도 포함됐다. `git diff --check` 통과. migration의 Git blob은 두 커밋에서 동일한 `258fce880b9e091a8547ff400547c26d8883db18`이다.

변경된 이관 안내와 테스트를 대조했다. 새 테스트는 문서의 블록을 직접 읽어 실행하고, 정상 이관과 5종 위반에 대한 탐지를 검증한다. 검토 범위에서 새 회귀는 확인되지 않았다. 격리 환경을 정리했고 공유 DB는 같은 컨테이너에서 실행 중이다. 운영 DB 적용은 확인 필요.
