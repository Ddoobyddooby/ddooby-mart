# API 계약 초안 (T03)

> 상태: 2026-12-10 T03 초안 · 작성 claude-2 · 근거 [PLAN 3.2절](../PLAN.md) · 구현 `apps/api/app/core/`
> 이 문서는 **모든 엔드포인트에 공통인 규칙**만 다룬다. 엔드포인트별 요청·응답은 OpenAPI(`/openapi.json`)가 기준이다.
> 7절 표에서 "T10"으로 남긴 항목은 T10(2026-12-13)에서 정리했다: OpenAPI drift 검사·생성 TS 타입·변경 승인 절차(7.1절)는 처리, timeout은 R01, 나머지 관리자 POST idempotency는 T17로 넘겼다(claude-main 결정. 공개는 5.13.3에서 처리).

## 1. 기본

| 항목 | 규칙 | 상태 |
|---|---|---|
| 버전 | 도메인 API는 `/api/v1` 아래. 상태 확인은 버전 밖 `/health/*` | T03 확정 |
| 형식 | 요청·응답 본문은 JSON(`application/json; charset=utf-8`). 예외: 수집 이미지는 브라우저가 Storage에 직접 올리고, 이미지 바이트 조회는 이미지 응답이다(5.5절, T11) | T03 확정 |
| 필드 이름 | `snake_case`. TS 타입은 OpenAPI에서 생성(T10)하므로 클라이언트에서 다시 바꾸지 않는다 | T03 제안 |
| 시각 | ISO 8601, 시간대 포함(예: `2026-12-10T09:00:00+09:00`). 날짜만 필요하면 `YYYY-MM-DD` | T03 제안 |
| 금액·단가·비율 | JSON에서는 **숫자만 담은 문자열**. 저장·계산은 KRW 정수/Decimal 그대로. 형식은 1.1절 | **확정(2026-12-10 사용자)**, 소수 자릿수는 1.1절(T09 확정) |
| 요청 ID | 모든 응답에 `X-Request-ID` 헤더. 요청에 안전한 형식(`[A-Za-z0-9._-]{1,64}`)의 같은 헤더가 있으면 이어 쓰고, 없거나 형식이 다르면 서버가 만든다 | T03 확정 |
| 문서 | `/openapi.json`, `/docs`(Swagger UI). ReDoc은 끈다. 운영에서 `/docs` 공개 여부는 배포 때 정한다 | 운영 노출은 미정 |

### 1.1 금액·단가·비율 문자열 (확정 2026-12-10 사용자, 근거 SPEC 6절 · PLAN 3.2절, PR #4)

| 값 | 형식 | 예 | 구현 타입 |
|---|---|---|---|
| 원 단위 금액(가격, 차액) | `^-?[0-9]+$` | `"1290"`, `"-500"`, `"0"` | `app.core.money.Won` |
| 단위가격·비율 | `^-?[0-9]+(\.[0-9]+)?$` | `"12.90"`, `"0.15"`, `"-3.25"` | `app.core.money.DecimalStr` |

- 요청·응답 모두 JSON **문자열**이다. OpenAPI에는 `type: string` + `pattern` + `maxLength: 40`으로 나온다.
- **금지**(요청이면 422 `VALIDATION_ERROR`): JSON 숫자(`1290`, `12.9`), bool·null, 지수 표기(`"1E+3"`), `NaN`·`Infinity`, 쉼표(`"1,290"`), 앞뒤·중간 공백과 개행, 앞의 `"+"`, 전각·다른 문자권 숫자(`"１２９０"`), 빈 문자열, `".5"`·`"5."`, 원 단위 금액의 소수(`"12.90"`), 40자 초과.
- 출력은 항상 고정 소수 형식이다. 서버 계산 결과가 `Decimal("1E+3")`이어도 `"1000"`으로 나간다. 음수 0은 `"0"`(자릿수 유지: `"-0.00"` → `"0.00"`). 앞자리 0은 값으로 정규화된다(`"0001290"` → `"1290"`).
- **소수 자릿수(T09 확정, 2026-12-13 claude-main 계약)**: 원 금액·원 단위 차액은 정수(`Won`), 평균 금액·단위가격·단위가격 차는 소수 2자리, 비율(%)·할인율(%)은 소수 1자리(`DecimalStr`). 모두 `ROUND_HALF_UP`(0에서 먼 쪽)이며 **출력 직전에 한 번만** 반올림한다. 순위·대표가·차액·비율은 반올림 전 정확한 값(유리수)으로 계산한다(SPEC). 구현 `app/modules/comparison/output.py`. 입력 타입(`Won`·`DecimalStr`)은 받은 자릿수를 그대로 유지하고 반올림하지 않는다(값을 만드는 쪽이 위 자릿수로 맞춘다).
- 서버 코드에서 값을 만들 때는 유한한 `Decimal`을 넘긴다(JSON 숫자와 구분하려고 `int`·`float`는 받지 않는다. DB 정수는 모델을 만들 때 `Decimal`로 바꾼다).
- `Won`은 서버 `Decimal`의 **수치가 정수면** 받아 정규화한다(`Decimal("1290.00")` → `"1290"`). 실제 소수(`Decimal("1290.5")`)는 반올림하지 않고 거부한다. JSON 문자열 `"1290.00"`은 위 형식대로 거부한다.
- 40자 상한은 서버 `Decimal`에도 **정규화한 출력 문자열 길이**로 적용한다. `Won`은 유한성 → 정수 여부 → 정규화 후 길이 순서로 본다: `Decimal("<40자리>.0")`은 40자라 허용, `Decimal("0E+100")`은 `"0"`으로 허용, `Decimal("1E+40")`(41자리)은 거부.
- 길이는 문자열로 펼치기 전에 지수로 계산한다(`Decimal("1E+100000000")` 같은 값도 즉시 거부). JSON 입력의 40자 제한은 그대로다. DB 정밀도와 다시 맞추는 일은 T04·T09. 가격 기록 금액의 DB 상한은 99,999,999원(T04, 2026-12-11 사용자 결정, 상수 `app/db/schema.py`)이며 가격 입력 API 검증 적용은 T08.

## 2. 오류 응답

성공이 아닌 모든 응답(4xx·5xx)은 아래 모양 하나만 쓴다. 예외 두 가지:
- `/health/ready`의 503(6절)
- CORS preflight(`OPTIONS` + `Access-Control-Request-Method`): CORS 프로토콜 응답이라 미들웨어가 직접 답한다. 허용 출처는 200, 거절 출처는 400 `text/plain`. 이 응답에도 `X-Request-ID`는 붙는다.

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "입력값이 올바르지 않습니다.",
    "details": [
      { "loc": ["query", "limit"], "message": "Input should be greater than or equal to 1", "type": "greater_than_equal" }
    ],
    "request_id": "3f2a9c..."
  }
}
```

| 필드 | 뜻 |
|---|---|
| `code` | 클라이언트가 분기에 쓰는 값. 대문자 스네이크. **공개한 뒤 의미를 바꾸지 않는다** |
| `message` | 사람이 읽는 한국어 설명. 문구는 바뀔 수 있으니 분기에 쓰지 않는다 |
| `details` | 필드 단위 오류. 주로 422. 없으면 `[]`. 항목은 `{loc, message, type}`이고, 바코드 중복 409에서 연결된 상품을 실제로 찾았을 때만 `product_id`(이미 연결된 상품, 관리자 전용)가 더 붙는다(T07 계약 보완 1, 리뷰 1차). T08 가격·행사 오류는 `existing_price_id`·`latest_price_id`·`new_promotion_id`·`price_ids`가 붙을 수 있다(5.3절). T11 수집 오류는 `existing_collection_id`·`existing_image_id`·`image_ids`가 붙을 수 있다(5.5절). T16 일괄 승인 거부에는 `item_id`가 붙는다(5.12절). 다른 오류에는 이 키들이 없다 |
| `request_id` | 응답 헤더 `X-Request-ID`와 같다 |

- **5xx 응답의 `message`는 항상 status별 기본 문구**다. `HTTPException(500, detail=...)`의 detail, `AppError` 5xx의 message·details는 응답에 싣지 않는다(내부 문자열이 섞일 수 있음). `AppError` 5xx의 `code`는 **등록된 공개 코드**(아래 표)일 때만 유지하고, 등록되지 않은 값은 형식이 맞아도 상태별 기본 코드로 바꾼다. 로그에도 등록된 코드만 남긴다(미등록이면 `code_registered=False`와 대체 코드). 4xx `AppError`의 `code`는 형식(`[A-Z][A-Z0-9_]{0,63}`)만 본다.
- 5xx에서 전달하는 헤더는 `Retry-After`뿐이고, 값이 **지연 초(정수, 최대 10자리)** 또는 **IMF-fixdate HTTP 날짜**(`Wed, 21 Oct 2026 07:28:00 GMT`)일 때만 서버가 검증한 값으로 다시 만들어 보낸다. 그 외 값은 버린다.

| 5xx 공개 코드 | status | 뜻 |
|---|---|---|
| `INTERNAL_ERROR` | 500 (기타 5xx 기본) | 서버 내부 오류 |
| `SERVICE_UNAVAILABLE` | 503 기본 | 일시 장애 |
| `DATABASE_UNAVAILABLE` | 503 | DB 장애를 모듈 경계에서 바꾼 것 |
| `STORAGE_UNAVAILABLE` | 503 | Supabase Storage 장애·시간 초과·설정 없음을 모듈 경계에서 바꾼 것 (T11, 5.5절) |
| `REFERENCE_UNAVAILABLE` | 503 | 참고 시세 수집이 꺼져 있거나 그 출처의 설정(키)이 없음. **상태를 바꾸기 전에** 낸다 (T18, 5.11절) |
| `VERIFY_BUSY` | 503 | 이미지 처리(검증·가리기) 차례를 기다리다 시간 초과. `Retry-After: 5` (T11 리뷰 1차 5.5절, T12 5.6절) |

새 5xx 코드는 이 표에 적고 `app.core.errors.register_error_codes()`로 등록한다.
- 예상할 수 있는 의존성 오류(DB·외부 API 장애)는 각 모듈의 경계에서 잡아, 고정 문구의 `AppError`(예: `503 DATABASE_UNAVAILABLE`)로 바꾼다.
- 처리되지 않은 예외는 공통 500으로 답하고, **로그에는 허용 정보만** 남긴다: 요청 ID, 예외 클래스, 메서드, 경로 템플릿(실제 경로 값 아님), 코드 위치(파일:줄 함수). 예외 메시지·args·스택의 값은 남기지 않는다. 예외를 서버(Uvicorn)로 다시 던지지 않으므로 Uvicorn의 스택 로그도 생기지 않는다.
- 미들웨어 순서(바깥 → 안쪽): 요청 ID → CORS → 미처리 예외 → 라우터. 허용 출처의 500에도 CORS 헤더가 붙어 브라우저가 오류 본문을 읽을 수 있다.
- 도메인 오류는 `AppError(status, code, message)`로 던져 더 구체적인 `code`를 쓴다(예: `409 PRICE_ALREADY_REVOKED`). 도메인 코드는 각 모듈 태스크(T06~)에서 추가하고 이 문서 3절 표에 적는다.
- OpenAPI에서는 모든 경로에 422·500을 `ErrorResponse`로 선언한다(FastAPI 기본 `HTTPValidationError` 대체).
- 경로별 도메인 오류(400·404·409)는 `app.core.errors.error_responses()`로 **실제로 그 status가 나는 경로에만** `ErrorResponse`를 선언한다(관리자 경로, Q01-F). 멱등 재시도 200도 201과 같은 본문 모델로 선언한다(가격 입력·정정·행사 기간 확정, 회귀 `tests/db/test_price_api.py`의 `*_responses_match_snapshot`).
  - 대조 회귀 `tests/test_zz_declared_responses.py`: 테스트 세션이 실제로 관찰한 응답(`tests/observed_responses.py`)과 커밋된 `openapi.json`을 비교한다. 관리자 경로에서 관찰한 4xx는 모두 선언돼 있어야 하고(모든 실행), 경로별로 선언한 400·404·409는 한 번 이상 관찰돼야 한다(전체 실행 + DB 테스트일 때만, CI api-db 잡). 대조 테스트는 수집이 모두 끝난 뒤(`--ff`·`--nf` 재정렬 이후) 맨 끝으로 옮기고, 다른 테스트가 모두 끝나지 않았으면 판정하지 않는다. 경로는 ASGI `root_path`를 뗀 앱 기준으로 묶는다. 한계: 테스트가 만든 상황만 보고 공개 경로는 대상이 아니다

## 3. HTTP status 규칙

| status | 기본 `code` | 쓰는 때 |
|---|---|---|
| 200 | — | 조회 성공, 수정(PATCH) 성공, 동작 요청(`POST .../publish` 등) 성공 |
| 201 | — | 새 리소스 생성(POST). 응답 본문에 생성된 리소스를 담는다 |
| 400 | `BAD_REQUEST` | 형식은 맞지만 해석할 수 없는 요청(예: 깨진 `cursor`) |
| 401 | `UNAUTHORIZED` | 토큰 없음·만료·서명 불일치 (5절) |
| 403 | `FORBIDDEN` | 인증은 됐지만 관리자 권한 없음 (5절) |
| 404 | `NOT_FOUND` | 없는 경로·리소스. 비공개·미승인 데이터도 공개 API에서는 404로 숨긴다 |
| 405 | `METHOD_NOT_ALLOWED` | 경로는 있지만 메서드가 다름. `Allow` 헤더 포함 |
| 409 | `CONFLICT` 또는 도메인 코드 | 현재 상태와 충돌(중복 바코드, 이미 철회·공개된 항목) |
| 410 | `GONE` | 보관 기한이 지나 삭제가 **확인된** 수집 이미지 변형(T14b, 5.9절). 객체가 예기치 않게 없으면 404 |
| 413 | `PAYLOAD_TOO_LARGE` | 업로드한 이미지의 크기·픽셀 수 초과 (T11, 5.5절 verify) |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | 업로드한 이미지 형식 불가 (T11, 5.5절 verify) |
| 422 | `VALIDATION_ERROR` | 요청 본문·쿼리·경로 값 검증 실패(타입, 범위, 필수값) |
| 429 | `RATE_LIMITED` | 빈도 제한(5.23절). `Retry-After`(초) 포함 |
| 500 | `INTERNAL_ERROR` | 처리되지 않은 서버 오류 |
| 503 | `SERVICE_UNAVAILABLE` | 의존성(DB·외부 API) 일시 장애. 도메인 코드: `DATABASE_UNAVAILABLE`·`STORAGE_UNAVAILABLE`·`VERIFY_BUSY`(5.5)·`AI_UNAVAILABLE`(AI 꺼짐·설정 부족, 5.7)·`REFERENCE_UNAVAILABLE`(참고 시세 수집 꺼짐·설정 부족, 5.11) |

- 204는 지금은 쓰지 않는다. 삭제 대신 비활성화(PATCH)를 쓰는 SPEC 흐름에 맞춘다. 예외: T07 바코드·별칭 삭제(`DELETE /admin/products/{id}/barcodes/{barcode_id}`·`/aliases/{alias_id}`)는 204(5.2절).
- 400과 422 구분: **스키마로 판단할 수 있으면 422**, 서버가 값을 해석해 봐야 알 수 있으면 400, 데이터 상태 때문이면 409.

## 4. 목록 pagination

커서 방식. 가격 이력처럼 계속 쌓이는 목록에서 중복·누락을 줄이려는 선택이다.

요청: `GET /api/v1/products?limit=20&cursor=<next_cursor>`

| 파라미터 | 규칙 |
|---|---|
| `limit` | 1~100, 기본 20. 범위 밖은 422 |
| `cursor` | 이전 응답의 `next_cursor`. 최대 2048자(T07 계약 보완 2에서 1024 → 2048. 상품 이름 200자. T06 리뷰 2차에서 512 → 1024). 서버가 만든 불투명 값이라 클라이언트가 해석·조립하지 않는다. 길이 초과·해석 실패는 400 |

응답:

```json
{ "items": [ ... ], "next_cursor": "eyJpZCI6..." }
```

- `next_cursor`가 `null`이면 마지막 페이지다.
- `total`은 기본으로 주지 않는다(큰 테이블에서 count 비용). 관리자 목록에 필요하면 그 태스크에서 정한다.
- 정렬은 엔드포인트마다 서버가 고정한다(정렬 키 + `id`로 동점 없음). 클라이언트는 받은 순서대로 표시한다.
- 커서 = base64url(JSON `{"k": <목록 종류>, "v": [발급 시점의 정렬 키…, id]}`), 패딩 없음(T06 리뷰 2차, `app/core/cursor.py`). 표준 keyset이다: 마지막 행의 정렬 키를 발급 시점 값으로 담고 `(정렬 키, id) > (커서 값)`으로 이어 조회한다. 커서가 가리킨 행이 그 뒤 이름이 바뀌거나 없어져도 경계는 그대로다(그 행이 없어도 400이 아니다).
- 목록 종류와 정렬 키: `stores`·`admin-stores`·`admin-regions`·`admin-product-groups`·`admin-products` = `[이름, id]`, `admin-categories` = `[sort_order, 이름, id]`, `admin-store-products-by-store` = `[상품 이름, 마트별 상품 id]`, `admin-store-products-by-product` = `[마트 이름, 마트별 상품 id]`(T07).
- **길이 상한 2048자 근거**(T07, 1024에서 올림): 커서 문자열 = base64url(UTF-8 JSON), 약 4/3배.
  - 정렬 키 문자열의 원문 길이는 DB 정규형 제약이 묶는다: 지역·마트·카테고리·상품군 이름 1~100자(`*_name_canonical`), 상품 이름 1~200자(`products_name_canonical`).
  - JSON(`ensure_ascii=False`)에서 한 글자는 API 규칙을 통과한 문자면 최대 4바이트(4바이트 문자), 이스케이프가 필요한 `"`·`\`는 2바이트다. DB가 받는 가장 넓은 문자는 제어 문자(`\u0001` 이스케이프 6바이트)다.
  - 실측(`encode_cursor`, uuid 포함): 상품 이름 200자 기준 4바이트 문자 1160~1180자, 한글 894~914자, `"` 627~647자. DB 직접 입력 제어 문자 200자는 최대 **1714자**(`admin-store-products-by-store`). 100자 이름 목록(T06)은 4바이트 문자 636자, 제어 문자 903자다. 모두 2048 안이다(`test_cursor_bound_holds_for_every_db_storable_character`, `test_cursor_bound_holds_for_longest_product_names`).
  - 그래도 발급 커서가 상한을 넘으면 다음 쪽이 400이 될 커서를 내주지 않고 500 `INTERNAL_ERROR`와 로그 `cursor_over_limit kind=… length=…`를 남긴다(이름은 로그에 넣지 않는다).
- 서명하지 않는다: 값을 바꿔도 시작 위치만 달라지고 필터·권한(활성만 등)은 서버가 매번 적용한다. 커서로 DB 행을 조회하지 않으므로 id 존재 여부도 드러나지 않는다.
- 400 `BAD_REQUEST`: 2048자 초과, base64·JSON이 아님, 키가 `k`·`v` 외에 있음, 다른 목록의 커서, 값 개수·타입 불일치, 문자열의 NUL·짝 없는 서로게이트(U+D800~DFFF)·300자 초과, `sort_order`가 정수 0~9999 밖(bool·실수·문자열 포함), id가 UUID가 아님.
- **목록이 바뀌는 중의 순회**: 페이지 사이에 행이 추가·수정·비활성화되면 행이 중복되거나, 바뀐 행이 빠질 수 있다. 정렬 키가 바뀐 행은 새 위치에서 다시 나오거나(뒤로 이동) 이번 순회에서 빠진다(앞으로 이동). 바뀌지 않은 행은 빠지지 않는다. 그 사이 앞쪽에 추가된 행은 이번 순회에서 보이지 않는다.
- 구현: `app/core/pagination.py`(`page_params`, `CursorPage[T]`), `app/core/listing.py`(`limit + 1`로 다음 페이지 판단).

## 5. 관리자 인증 (T05, 2026-12-11)

- 로그인: Supabase Auth 이메일+비밀번호(사용자 결정). 공개 가입은 꺼져 있다(`auth.enable_signup = false`). 관리자 계정은 서버 전용 스크립트 `pnpm admin:create`로만 만든다(docs/DEVELOPMENT.md 3절). 2단계 인증(TOTP)이 필수다(T05-F, 5.21절)
- 전달: 웹 서버(Next.js 같은 출처 프록시)가 브라우저 세션의 access token을 `Authorization: Bearer <token>`으로 FastAPI에 넘긴다. 브라우저가 FastAPI를 직접 부르지 않는다
- 관리자 경로(`/api/v1/admin/*`)의 모든 응답(오류 포함)은 `Cache-Control: no-store`

**토큰 검증** (`app/core/security.py`)

| 항목 | 규칙 |
|---|---|
| 서명 키 | `{SUPABASE_URL}/auth/v1/.well-known/jwks.json`. 10분 캐시. 갱신 실패 시 갖고 있던 키를 쓰되 마지막 성공 뒤 15분(= access token 수명)이 지나면 503. 모르는 `kid`는 키 회전으로 보고 다시 받는다(프로세스 전체에서 30초에 한 번까지). 알려진 동작: 임의 `kid` 요청이 재조회를 먼저 쓰면 실제 키 회전 직후의 새 `kid` 토큰이 최대 30초 401이 될 수 있다 |
| 알고리즘 | `ES256`·`RS256`만. `none`·`HS*`는 헤더만 보고 거부. 헤더 `alg`가 JWKS 키의 `alg`와 달라도 거부 |
| claim | 필수 `exp`·`iat`·`sub`(UUID)·`iss`(= `SUPABASE_JWT_ISSUER`)·`aud`(= `SUPABASE_JWT_AUDIENCE`). `nbf`가 있으면 검사. 시계 오차 30초 허용 |
| 관리자 | `sub` = `app.admin_users.user_id`이고 `active = true`. API 실행 역할(app_api)로 읽기만 한다 |
| 2단계 인증 | `aal`이 문자열 `aal2`(T05-F, 5.21절). 관리자 확인 뒤에 본다 |

**상태·코드** — 실패 이유는 응답에 쓰지 않는다. 메시지는 3절 기본 문구, `details`는 빈 배열

| 상황 | status | `code` | 비고 |
|---|---|---|---|
| 헤더 없음, Bearer 아님, 형식 오류, 서명·알고리즘·`iss`·`aud`·만료·`nbf` 실패, 모르는 `kid` | 401 | `UNAUTHORIZED` | `WWW-Authenticate: Bearer`. DB를 조회하지 않는다 |
| 유효한 토큰이지만 `admin_users`에 없음 또는 `active = false` | 403 | `FORBIDDEN` | |
| 활성 관리자지만 토큰의 `aal`이 `aal2`가 아님 | 403 | `MFA_REQUIRED` | 5.21절 |
| JWKS를 한 번도 받지 못함 또는 마지막 성공 뒤 15분 넘게 갱신 실패, 인증 설정(`SUPABASE_URL`·`_JWT_ISSUER`·`_JWT_AUDIENCE`) 없음 | 503 | `SERVICE_UNAVAILABLE` | 토큰 잘못이 아니므로 401로 바꾸지 않는다 |
| 관리자 조회 DB 실패, `DATABASE_URL` 없음 | 503 | `DATABASE_UNAVAILABLE` | |

**`GET /api/v1/admin/me`** — 현재 관리자

```json
{ "user_id": "6f1c…", "display_name": "운영자" }
```

**관리자 경로 규칙**
- 모든 관리자 엔드포인트는 `app/modules/admin/router.py`의 `admin_api`(라우터 단위 `require_admin`)에 붙인다. 엔드포인트 인자만으로 인증하지 않는다. 테스트가 `/api/v1/admin` 아래 모든 경로를 토큰 없이 불러 401을 확인한다(리뷰 S2-1)
- 관리자 GET은 부수 효과가 없어야 한다(쿠키가 `SameSite=Lax`라 다른 사이트의 최상위 이동 GET에도 세션이 실린다). 변경은 POST·PATCH로
- 로그아웃은 refresh token을 끊지만 이미 발급된 access token은 `exp`(최대 15분)까지 API에서 통과한다. **즉시 차단은 `app.admin_users.active = false`**(다음 요청부터 403)

- `display_name`은 `string | null`(DB가 NULL이면 null, 2026-12-11 claude-main 결정). 웹은 null이면 "관리자"로 표시
- 로그: 거부 분류(`auth_rejected reason=…`, `admin_forbidden`, `admin_mfa_required`)와 요청 ID만. 토큰·claim 값·사용자 ID는 남기지 않는다

## 5.1 지역·마트·카테고리 (T06, 2026-12-11 claude-main 최종 계약)

**공개 API** — 인증 없음, 활성만. 캐시 정책은 기본값(T29에서 정리)

| 요청 | 응답 항목 | 정렬·pagination |
|---|---|---|
| `GET /api/v1/regions` | `{id, code, name}` | 이름·id. 전체 반환(`next_cursor` 항상 null) |
| `GET /api/v1/stores?region=<code>&limit&cursor` | `{id, region_code, name, address}` | 이름·id. 커서 |
| `GET /api/v1/stores/{id}` | 위 항목 하나 | 비활성 마트, 비활성 지역의 마트, 없는 id → 404 |
| `GET /api/v1/categories` | `{id, code, name, base_quantity, base_unit, sort_order}` | `sort_order`·이름·id. 전체 반환 |

- 비활성 지역의 마트는 마트가 활성이어도 공개 목록·상세에서 빠진다. 없는 `region` 코드는 빈 목록

**관리자 API** — `admin_api` 묶음(5절 관리자 경로 규칙), 비활성 포함, no-store

| 요청 | 본문 | 비고 |
|---|---|---|
| `GET /admin/regions?active&limit&cursor` | — | 이름·id |
| `POST /admin/regions` | `{code, name}` | 201 |
| `PATCH /admin/regions/{id}` | `{name?, active?}` | `code`는 변경 불가 |
| `GET /admin/stores?active&region_id&limit&cursor` | — | 이름·id |
| `POST /admin/stores` | `{region_id, name, address?}` | 201. 없는·비활성 지역이면 422 `["body","region_id"]` |
| `PATCH /admin/stores/{id}` | `{name?, address?, active?}` | `region_id` 변경 불가. `address: null`이면 지운다 |
| `GET /admin/categories?active&limit&cursor` | — | `sort_order`·이름·id |
| `POST /admin/categories` | `{code, name, base_quantity, base_unit, sort_order?}` | 201. `sort_order` 기본 0 |
| `PATCH /admin/categories/{id}` | `{name?, base_quantity?, sort_order?, active?}` | `code`·`base_unit` 변경 불가 |

- 응답 항목: 공개 필드 + `active`, `created_at`, `updated_at`. 관리자 마트는 `{id, region_id, region_code, name, address, active, created_at, updated_at}`
- 삭제 없음. 비활성화·재활성화는 `PATCH {"active": false|true}`. 수정 200, 없는 id 404
- PATCH: 보내지 않은 필드는 그대로. 본문 `{}`는 현재 값 200. 모르는 필드(`code`·`region_id`·`base_unit` 포함)와 null 불가 필드의 null은 422, 위치는 `["body","<필드>"]`. null을 받는 필드는 마트 `address`뿐(지우기)
- **응답은 커밋 뒤에 보낸다.** 201·200을 받았으면 저장이 끝난 것이다. 이후 쓰기 API(T07·T08)도 같은 DB 의존성(`app/db/connection.py`의 `DB`)을 쓴다
- 503 `DATABASE_UNAVAILABLE`일 때 저장 여부는 두 경우로 나뉜다(T06 리뷰 2차 S3-R1)
  - DB가 문장이나 커밋을 거부한 경우(시간 초과·제약 위반으로 커밋이 실패): 저장되지 않는다
  - 커밋 명령을 보낸 뒤 DB 응답을 받지 못한 경우(연결 끊김·네트워크): DB에서는 커밋됐을 수 있고, API는 이를 구별할 수 없다. 클라이언트는 다시 보내기 전에 목록·상세를 조회해 저장 여부를 확인한다(같은 코드·이름은 중복이면 409로 막힌다)
- `active`는 JSON boolean만(`"false"` 문자열은 422). 쿼리 `?active=`는 `true`·`false`

**입력 규칙**

| 필드 | 규칙 |
|---|---|
| `code` | `^[a-z0-9][a-z0-9-]{0,63}$`, 생성 후 불변 |
| `name` | 저장 전 공백(탭·개행 포함, Python `\s`)을 1칸으로 접고 앞뒤 제거, 정리 후 1~100자. 남은 제어 문자(Cc, NUL 포함)·서식 문자(Cf: U+200B·U+FEFF·U+202E·U+00AD·U+2060 등)·짝 없는 서로게이트는 422 |
| `address` | 앞뒤 공백만 제거(안쪽 연속 공백 유지) 후 1~300자. 안쪽 탭·개행을 포함한 Cc·Cf·서로게이트는 422. 빈 문자열 422(지우려면 null), POST에서 생략하면 null |
| `base_quantity` | 문자열 `^[0-9]{1,9}(\.[0-9]{1,3})?$`, 0 아님. 응답은 뒤쪽 0을 뺀 표기("100.500" → "100.5") |
| `base_unit` | `g`·`mL`·`ea`, 생성 후 불변 |
| `sort_order` | 정수 0~9999(문자열·bool 422) |

**오류** — 제약 이름 → HTTP 매핑은 `app/db/integrity.py` 한 곳(T07이 상품 항목을 더했다. T08이 가격 항목을 더한다). 등록되지 않은 제약 위반은 500으로 둔다

| 상황 | status · code | `details[].loc` |
|---|---|---|
| 지역·카테고리 코드 중복 | 409 `CONFLICT` | `["body","code"]` |
| 같은 지역 마트 이름 중복(비활성 포함, 대소문자·공백·NFC 차이 무시) | 409 `CONFLICT` | `["body","name"]` |
| 형식·범위·불변 필드 | 422 `VALIDATION_ERROR` | `["body","<필드>"]` |
| 없는·비활성 `region_id`로 마트 생성 | 422 `VALIDATION_ERROR` | `["body","region_id"]` |
| 없는 id | 404 `NOT_FOUND` | — |
| 깨진 커서 | 400 `BAD_REQUEST` | — |

## 5.2 상품군·상품·바코드·별칭·마트별 상품 (T07, 2026-12-12 claude-main 계약 + 보완 1·2)

공통 원칙은 5.1과 같다(요청 단위 트랜잭션·응답 전 커밋, 제약→HTTP 매핑, 커서, 삭제 없음, PATCH 규칙, 503 해석). 예외로 바코드·별칭은 DELETE가 있다(잘못 붙인 식별 연결을 떼어내야 오매칭을 고친다. 가격은 마트별 상품을 가리키므로 영향 없음).

**공개 노출(실효 활성)**
- 상품 = 상품·상품군·카테고리 모두 활성. 하나라도 비활성이면 공개 상세·바코드 조회에서 404
- 마트별 상품 = 마트별 상품·마트·지역·상품·상품군·카테고리 모두 활성(`effective_active`). T08 가격 입력은 이 값이 참일 때만 받는다
- 생성 때 부모가 실효 활성이 아니면 422(부모 행을 FOR SHARE로 잠근 뒤 판정). 재활성화(PATCH `active: true`)는 부모 상태와 관계없이 된다

**공개 API** — 인증 없음

| 요청 | 응답 | 비고 |
|---|---|---|
| `GET /api/v1/product-groups?category=<code>` | `{"items":[{id, category_code, name}], "next_cursor": null}` | 실효 활성(상품군·카테고리)만, 전체 반환. 정렬 카테고리 `sort_order`·코드 → 이름 → id |
| `GET /api/v1/products/{id}` | `{id, group_id, group_name, category_code, product_type, name, brand, manufacturer, origin, quantity, quantity_unit, pack_count, base_quantity, base_unit, attributes, barcodes}` | `base_quantity`·`base_unit`은 실효 기준(상품 재정의, 없으면 카테고리). `barcodes`는 GTIN-14 문자열 목록(오름차순) |
| `GET /api/v1/products/barcode/{code}` | 위와 같음 | 정리 규칙은 아래 바코드와 같다. 형식·체크 숫자·매장 내 범위 422(`loc ["path","code"]`), 미등록·실효 비활성 404. 64자 초과 422 |

공개 상품 목록·검색은 5.16절(T22).

**관리자 API** — `admin_api` 묶음(require_admin, no-store), 비활성 포함

| 요청 | 본문 | 비고 |
|---|---|---|
| `GET /admin/product-groups?category_id&active&limit&cursor` | — | 이름·id |
| `POST /admin/product-groups` | `{category_id, name}` | 201. 없는·비활성 카테고리 422 `category_id` |
| `PATCH /admin/product-groups/{id}` | `{name?, active?}` | `category_id` 불변(보내면 422) |
| `GET /admin/products?category_id&group_id&active&q&limit&cursor` | — | 이름·id. `q`: 이름·브랜드의 비교 키 부분 일치(공백 유무·개수·대소문자·전각·완성형/분해형 한글 무시. "신라면멀티"로 "신라면 멀티팩"을 찾는다. 1~100자, 공백뿐·제어 문자는 422 `["query","q"]`) |
| `POST /admin/products` | 아래 상품 필드 | 201 |
| `GET /admin/products/{id}` | — | 상품 항목 + `barcodes[{id, raw_code, gtin, created_at}]`·`aliases[{id, alias, created_at}]`(생성순) |
| `PATCH /admin/products/{id}` | `{name?, brand?, manufacturer?, group_id?, active?}` | 200, 상세와 같은 응답. `brand`·`manufacturer`는 null로 지운다. 불변 필드는 422 `extra_forbidden` |
| `POST /admin/products/{id}/barcodes` | `{code}` | 201 `{id, raw_code, gtin, created_at}`. 상품 없음 404. 비활성 상품에도 붙일 수 있다 |
| `DELETE /admin/products/{id}/barcodes/{barcode_id}` | — | 204. 없거나 그 상품 것이 아니면 404 |
| `POST /admin/products/{id}/aliases` | `{alias}` | 201 `{id, alias, created_at}` |
| `DELETE /admin/products/{id}/aliases/{alias_id}` | — | 204. 없거나 그 상품 것이 아니면 404 |
| `GET /admin/store-products?store_id&product_id&active&limit&cursor` | — | `store_id`·`product_id` 중 하나 필수(없으면 422 `["query","store_id"]`). `store_id`가 있으면 상품 이름·id, `product_id`만이면 마트 이름·id 순(커서 종류가 달라 섞으면 400) |
| `POST /admin/store-products` | `{store_id, product_id, store_label?}` | 201. 실효 비활성 마트(지역 포함) 422 `store_id`, 실효 비활성 상품(상품군·카테고리 포함) 422 `product_id` |
| `PATCH /admin/store-products/{id}` | `{store_label?, active?}` | `store_label: null`이면 지운다. `store_id`·`product_id` 불변 |

응답 항목
- 상품군(관리자): `{id, category_id, category_code, category_name, name, active, created_at, updated_at}`
- 상품(관리자): `{id, group_id, group_name, category_id, category_code, product_type, name, brand, manufacturer, origin, quantity, quantity_unit, pack_count, base_quantity, base_unit, effective_base_quantity, effective_base_unit, attributes, active, created_at, updated_at}`
- 마트별 상품: `{id, store_id, store_name, region_code, store_effective_active, product_id, product_name, store_label, active, effective_active, created_at, updated_at}`

**상품 필드와 규격 의미**

| 필드 | 규칙 |
|---|---|
| `group_id` | 필수. 생성 시 실효 활성 상품군. 수정은 같은 카테고리의 활성 상품군으로만(다른 카테고리 422 type `other_category`) |
| `product_type` | `STANDARD`(공산품)·`FRESH`(신선식품). 불변 |
| `name` | 1~200자, `brand`·`manufacturer`·`origin` 1~100자. 정리 규칙은 5.1 이름과 같다(공백 접기·앞뒤 제거, Cc·Cf·서로게이트 422). 선택 필드는 생략·null, 공백뿐인 문자열은 422 |
| `quantity` | 낱개 하나의 내용량. 문자열 `^[0-9]{1,9}(\.[0-9]{1,3})?$`, 0 아님, 응답은 뒤쪽 0 제거. `STANDARD`는 필수, `FRESH`는 생략 가능. `quantity_unit`과 짝(하나만 있으면 422 `quantity_unit`) |
| `quantity_unit` | `g`·`kg`·`mL`·`L`·`ea`·`bunch`(단)·`net`(망)·`pack`(팩). 단·망·팩은 `FRESH`만(422 type `fresh_only`) |
| `pack_count` | 입수(낱개 수), 정수 1~999, 기본 1. `ea`이면 1(422 type `ea_pack`) |
| `base_quantity`·`base_unit` | 상품별 기준 재정의(짝, 아니면 422 `base_unit`). 없으면 카테고리 값 |
| `attributes` | 허용 키만: `grade`(등급)·`variety`(품종) 정리 문자열 1~50자, `storage` = `REFRIGERATED`·`FROZEN`·`ROOM_TEMPERATURE`. 그 밖의 키 422. null 값은 키를 뺀다. 생략하면 `{}` |

- 총 내용량 = `quantity` × `pack_count`. 라면 120 g 5개 → `"120"` g × 5. 계란 30구 → `"30"` ea × 1(같은 상품이 30×1과 1×30으로 갈리지 않게)
- **불변**(사용자 결정 + claude-main): `product_type`, `quantity`, `quantity_unit`, `pack_count`, `base_quantity`, `base_unit`, `origin`, `attributes`. 바뀌면 이미 붙은 가격이 다른 상품의 가격이 된다. 잘못 넣었으면 새 상품을 등록하고 기존 상품을 비활성화한다
- **단위 호환**(SPEC F-08): 실효 기준 단위가 `g`이면 `g`·`kg`, `mL`이면 `mL`·`L`, `ea`이면 `ea`만. 아니면 422 `["body","quantity_unit"]` type `incompatible_unit`. 단·망·팩과 수량 없음은 환산할 수 없어 검사하지 않는다(단위가격은 T09). DB 트리거도 같은 규칙
- **중복(바코드 없는 상품)**: 같은 상품군에서 이름·브랜드·환산 수량과 단위(kg→g, L→mL ×1000)·입수·원산지·등급·품종·보관이 모두 같으면 409 `["body","name"]`. 텍스트는 상품 비교 키(공백 유무·개수·대소문자·전각·완성형/분해형 한글 무시. 분해형 자모 사이에 공백이 있어도 같다. "신라면 멀티팩" = "신라면멀티팩", 등급 "1++" = "1 + +", 2026-12-12 사용자 결정 "띄어쓰기 차이는 같은 것"), null끼리는 같다, 비활성 포함. 제조사·기준 재정의는 보지 않는다. 이름 수정·상품군 이동으로 같아져도 409
- 식별 키가 같으면 바코드가 달라도 같은 상품이다(409). 한 상품에 바코드를 여러 개 붙일 수 있으므로 같은 상품의 다른 바코드는 그 상품에 추가한다
- 상품군 이름도 같은 비교 키로 카테고리 안 중복을 막는다("돼지 고기" = "돼지고기" → 409 `["body","name"]`). 상품군이 갈리면 상품 중복 판정도 갈리기 때문이다(claude-main 결정). 마트·지역·카테고리 이름 키(T06, 공백 1칸 유지)는 그대로

**바코드**
- 정리: 앞뒤 공백 제거 → 안쪽 공백·하이픈 제거. ASCII 숫자 8·12·13·14자리가 아니면 422(type `value_error`), GTIN-14 체크 숫자가 틀리면 422 type `invalid_check_digit`
- 매장 내·회사 내부용·쿠폰 범위는 422 type `restricted_barcode`(사용자 결정). 회사 내부용 RCN-12(`001000000052` 같은 U.P.C. Company Prefix 001000~007999)도 포함. 범위와 근거는 docs/db/schema.md 5절. 소비자 화면은 "매장 내 바코드는 상품명으로 검색" 안내
- UPC-E(0으로 시작하는 8자리)는 EAN-8과 구분할 수 없어 8자리는 EAN-8로 판정한다(0·2로 시작하면 RCN-8이라 422). 스캐너(T24)와 검색 화면은 UPC-E를 UPC-A(12자리)로 펼쳐 보낸다
- 저장: `raw_code`(정리한 원문), `gtin`(GTIN-14). UPC-A `012345678905`와 EAN-13 `0012345678905`는 같은 GTIN → 409 `["body","code"]`, `details[0].product_id`에 이미 연결된 상품 id
- 409 직후 충돌한 연결이 다른 요청의 삭제로 사라지면 서버가 INSERT를 최대 2회 다시 시도한다. 그래도 연결 상품을 찾지 못하면 409 type `conflict_retry`("잠시 후 다시 시도")이고 `product_id`는 없다. `product_id`는 실제로 찾았을 때만 준다

**별칭**: 정리 규칙 1~200자. 같은 상품 안 비교 키(공백 유무·개수 무시) 중복 409 `["body","alias"]`, 상품 이름과 키가 같으면 422 type `same_as_name`. 반대로 상품 이름을 기존 별칭과 같게 PATCH하는 것은 허용한다(검색 결과 중복은 T22가 상품 ID 단위로 합친다). 검색 활용은 T22

**오류**

| 상황 | status · code | `details[].loc` · type |
|---|---|---|
| 상품군 이름 중복(같은 카테고리, 비활성 포함) | 409 `CONFLICT` | `["body","name"]` |
| 상품 중복(위 키) | 409 `CONFLICT` | `["body","name"]` |
| 바코드 GTIN 중복 | 409 `CONFLICT` | `["body","code"]`, `product_id` 포함. 연결 상품을 찾지 못하는 경합이면 type `conflict_retry`, `product_id` 없음 |
| 별칭 중복 | 409 `CONFLICT` | `["body","alias"]` |
| 마트별 상품 중복(비활성 포함 — 재활성화 사용) | 409 `CONFLICT` | `["body","product_id"]` |
| 부모가 없거나 실효 비활성 | 422 `VALIDATION_ERROR` | `category_id`·`group_id`·`store_id`·`product_id`, type `inactive_*` |
| 규격·단위·속성·텍스트 | 422 `VALIDATION_ERROR` | `["body","<필드>"]`(속성은 `["body","attributes","<키>"]`) |
| 바코드 형식·체크 숫자·매장 내 | 422 `VALIDATION_ERROR` | 관리자 `["body","code"]`, 공개 `["path","code"]` |
| 없는 id, 다른 상품의 바코드·별칭 id | 404 `NOT_FOUND` | — |

## 5.3 가격 출처·행사·가격 기록 (T08, 2026-12-12 claude-main 계약 A~D + 보완 1·2·3)

공통 원칙은 5.1·5.2와 같다(요청 단위 트랜잭션·응답 전 커밋, 제약→HTTP 매핑, 커서 최대 2048자, 삭제 없음). 모두 **관리자 전용**(`admin_api`, `Cache-Control: no-store`)이고 공개 가격 API는 T09 이후다.

- **시각**(가격·행사·기간 확정의 모든 시각 필드): **문자열** RFC 3339 `YYYY-MM-DDTHH:MM:SS[.소수 6자리까지](Z|±HH:MM)`, **오프셋 필수**(`2026-12-08T00:00:00+09:00`), 오프셋은 시 00~23·분 00~59. 숫자·숫자 문자열(epoch)·오프셋 없음·범위 밖 오프셋(`+08:60`)·공백 구분·없는 날짜는 422 type `timestamp_format`. UTC로 `2000-01-01T00:00Z` 이상 `2100-01-01T00:00Z` 미만만 받는다(밖이면 422 type `range`, 리뷰 1차). `observed_at`의 2020 하한은 따로 있다. 응답은 UTC(`...Z`)
- **기간**: 시작 포함·종료 제외. "12월 8일부터 13일까지" → `valid_from` `2026-12-08T00:00:00+09:00`, `valid_until` **`2026-12-14T00:00:00+09:00`**(응답 `2026-12-13T15:00:00Z`). 시작 ≥ 종료는 422 type `range`. 한쪽만 있는 기간도 받는다. 둘 다 없으면 "기간 모름"
- **동시성**: 직렬화 실패·교착(40001·40P01)은 409 `["body"]` type `retry`("잠시 후 다시 시도"). 서버가 자동 재시도하지 않는다
- **작성자**: `created_by`는 로그인한 관리자(JWT → `admin_users.id`). 본문으로 받지 않는다

**가격 출처** — 수정·삭제 없음(내용을 고치려면 새 출처를 만든다)

| 요청 | 본문·조건 | 비고 |
|---|---|---|
| `GET /admin/price-sources?store_id&include_shared&source_type&limit&cursor` | — | 최신 생성순(`created_at` desc, id). `include_shared=true`면 마트 출처와 공유 출처(마트 없음)를 함께, `store_id` 없이 `true`면 공유 출처만(기본 `false`, 보완 3) |
| `POST /admin/price-sources` | `{source_type, label, store_id?}` | 201. `FLYER`·`RECEIPT`·`PRICE_TAG`는 `store_id` 필수(422 type `missing`). `MANUAL`·`BULK_IMPORT`는 생략하면 여러 마트가 쓰는 공유 출처. `store_id`가 없거나 실효 비활성(마트·지역)이면 422 `["body","store_id"]` type `inactive`. `label` 정리 규칙 1~200자. 같은 내용의 출처를 또 만들어도 된다 |

응답: `{id, source_type, label, store_id, store_name, created_by_name, created_at}`

**행사**

| 요청 | 본문·조건 | 비고 |
|---|---|---|
| `GET /admin/promotions?store_id&active&current&limit&cursor` | — | `valid_from` desc nulls last, id. `current=true`: 기간이 하나라도 있고 `valid_from` ≤ 지금(또는 없음) 이고 지금 < `valid_until`(또는 없음). 기간 모름은 빠진다 |
| `GET /admin/promotions/{id}` | — | |
| `POST /admin/promotions` | `{store_id, source_id, title, description?, valid_from?, valid_until?}` | 201. 마트 실효 비활성 422 `store_id` type `inactive`. 출처는 같은 마트 것이나 공유 출처(아니면 422 `source_id` type `source_store_mismatch`, 없으면 `missing`). `title` 1~200자, `description` 1~1000자 |
| `PATCH /admin/promotions/{id}` | `{title?, description?, active?}` | `description: null`이면 지운다. `store_id`·`source_id`·`valid_from`·`valid_until`은 불변(보내면 422). 기간 확정으로 대체된 행사는 다시 활성화할 수 없다(422 `["body","active"]` type `replaced`). 행사 행을 잠근 뒤 판정하고 DB 트리거도 막으므로 기간 확정과 동시에 와도 대체된 행사는 비활성으로 남는다. 이관된 행사 중 기간의 시작·종료 중 하나라도(한쪽만 있는 기간 포함) 범위(UTC 2000-01-01 이상 2100-01-01 미만) 밖인 비활성 행사는 다시 활성화할 수 없다(422 `["body","active"]` type `range`). 비활성이라 그 행사로 새 행사가도 만들 수 없다 |
| `POST /admin/promotions/{id}/confirm-period` | `{valid_from, valid_until, idempotency_key}` 모두 필수 | 아래 기간 확정 |

응답: `{id, store_id, store_name, source_id, source_type, source_label, title, description, valid_from, valid_until, active, replaces_id, replaced_by_id, current_price_count, created_at, updated_at}`. `current_price_count`는 이 행사에 연결된 현재 가격(철회·정정되지 않은 것) 수

**기간 확정** — 기간을 모르고 등록한 행사의 기간이 나중에 밝혀졌을 때. 행사 기간은 불변이므로 새 행사로 대체한다. 한 트랜잭션에서
1. 같은 마트·출처·제목·설명에 새 기간을 단 새 행사를 만든다(`replaces_id` = 기존 행사)
2. 기존 행사의 현재 가격을 하나씩 새 행사·새 기간으로 정정한다(관측 시각·출처·금액 등 나머지는 그대로, 정정 기록의 멱등 키는 `<확정 키 앞 최대 80자>:<원본 가격 id>`)
3. 기존 행사를 비활성화한다

- 응답 `{promotion, corrected_count}`. 처음 201, 같은 키·같은 본문 200(같은 결과), 같은 키·다른 본문 409 type `idempotency_mismatch`
- 이미 확정한 행사에 다른 키 → 409 `["path","id"]` type `already_confirmed`, `details[0].new_promotion_id`
- 기존 행사에 기간이 하나라도 있으면 422 `["path","id"]` type `has_period`(새 행사로 등록한다). 비활성 행사·비활성 마트 422 type `inactive`
- 연결된 현재 가격 중 실효 비활성 마트별 상품의 가격이 있으면 **전체 거부**: 422 `["body"]` type `inactive`, `details[0].price_ids`에 해당 가격 id 전부. 일부만 건너뛰지 않는다. 비활성 매핑을 정리(재활성화)하거나 그 가격을 철회한 뒤 다시 확정한다
- 중간에 하나라도 실패하면 새 행사·정정·비활성화가 모두 롤백된다

**가격 기록**

| 요청 | 본문·조건 | 비고 |
|---|---|---|
| `GET /admin/prices?store_product_id\|store_id\|product_id\|promotion_id&state&price_type&limit&cursor` | — | 필터 하나 이상 필수(없으면 422 `["query","store_id"]` type `filter_required`). `state` = `current`(기본, 철회·정정 제외) · `all`. 정렬 `published_at` desc, id |
| `GET /admin/prices/{id}` | — | 항목 + `chain`(같은 정정 체인 전체, 원본 → 최신 순, 항목 모양 동일) |
| `POST /admin/prices` | 아래 필드 + `store_product_id` | 201. 같은 멱등 키·같은 내용이면 200(기존 기록) |
| `POST /admin/prices/{id}/correct` | 아래 필드(`store_product_id` 제외), **새** `idempotency_key` | 201, 새 기록의 `supersedes_id` = 원본. 출처·관측 시각·행사·유형도 바꿀 수 있다 |
| `POST /admin/prices/{id}/revoke` | `{reason}` 정리 규칙 1~500자 | 200. 실효 비활성이어도 철회할 수 있다 |

가격 필드

| 필드 | 규칙 |
|---|---|
| `price_type` | `REGULAR`·`PROMOTION`·`MEMBER`·`CARD`·`BULK`·`MULTIBUY`·`CLEARANCE` |
| `sale_price` | 원 단위 문자열(1.1절), 1 ~ 99,999,999 |
| `regular_price` | 선택. `sale_price`와 **같은 수량**을 정상가로 살 때의 금액(BULK는 `bundle_quantity`개 묶음 전체, MULTIBUY는 산 수량 `buy_count`개, 그 밖에는 1개. schema 4절과 같은 정의). 같은 범위, `sale_price` 이상(422 type `below_sale`). 모르면 생략 |
| `promotion_id` | `PROMOTION`만 필수(type `missing`), 다른 유형은 금지(type `not_allowed`, DB `price_records_promotion_iff_type`도 같은 규칙). 활성·같은 마트 행사(type `inactive`·`other_store`). 없는 행사 `missing` |
| `source_id` | 같은 마트 출처 또는 공유 출처(아니면 type `source_store_mismatch`, 없으면 `missing`) |
| `buy_count`·`free_count` | `MULTIBUY`만, 둘 다 필수, 정수 1~99. 다른 유형은 금지 |
| `conditions` | 객체. 아래 조건 표 |
| `observed_at` | 필수. 2020-01-01T00:00+09:00 이상(type `range`), 서버 시각 + 5분 이하(type `future`) |
| `valid_from`·`valid_until` | 선택. `PROMOTION`은 행사 기간을 복사한다(같은 값은 보내도 되고 다른 값은 422 type `promotion_period`) |
| `quantity`·`quantity_unit`·`pack_count` | 상품에 규격이 있으면 상품 규격을 복사한다. 보내려면 같은 값만(다르면 422 type `spec_mismatch` "다른 규격이면 다른 상품입니다"). 규격 없는 `FRESH` 상품은 `quantity`·`quantity_unit` 필수, `pack_count` 기본 1(1~999). `quantity` 형식은 5.2 상품과 같고 단위는 실효 기준 단위와 같은 차원이거나 단·망·팩(type `incompatible_unit`) |
| `idempotency_key` | 필수. 8~128자 `[A-Za-z0-9._:-]`(대소문자 구분) |

조건(`conditions`) 키 — 그 밖의 키·조합은 422 `["body","conditions","<키>"]`

| 키 | 값 | 유형 |
|---|---|---|
| `description` | 정리 문자열 1~200자 | `MEMBER`·`CARD` 필수, `PROMOTION`·`MULTIBUY`·`BULK`·`CLEARANCE` 선택, `REGULAR` 금지 |
| `card_issuer` | 정리 문자열 1~50자 | `CARD`만 선택 |
| `bundle_quantity` | 정수 2~99 | `BULK`만 필수 |
| `purchase_limit` | 정수 1~99 | 모든 유형 선택 |

유형별 금액의 뜻(T09 단위가격·대표가격 계산의 입력)

| 유형 | `sale_price`·`regular_price`의 뜻 | 예 |
|---|---|---|
| `REGULAR` | 1개(상품 규격 1단위) 정상 판매가. `regular_price`도 1개 | 신라면 5입 1팩 4,580원 |
| `PROMOTION` | 행사 기간 1개 판매가(행사에 연결) | 주말 특가 3,980원 |
| `MEMBER` | 회원 조건 1개 가격(`conditions.description`에 조건) | OO멤버십 3,780원 |
| `CARD` | 카드 결제 조건 1개 가격(`card_issuer` 선택) | OO카드 결제 3,680원 |
| `BULK` | `bundle_quantity`개 묶음 전체 가격. `regular_price`도 묶음 전체의 정상가 | 2개 7,900원(1개 정상가 4,580원) → `bundle_quantity` 2, `regular_price` 9160 |
| `MULTIBUY` | `buy_count`개를 사면 `free_count`개를 더 주는 거래의 **지불 금액**. `regular_price`는 산 수량 `buy_count`개의 정상가 | 1+1 4,580원 → 1·1, 지불 4,580원에 2개, `regular_price` 4580 |
| `CLEARANCE` | 마감·떨이 1개 가격 | 마감 할인 2,000원 |

**중복·멱등**
- **같은 관측일 중복**(사용자 결정): 현재 기록 중 아래 키가 모두 같으면 409 `["body","sale_price"]` type `duplicate_price`, `details[0].existing_price_id`. 키 = 마트별 상품, 유형, 판매가, 정상가, 행사, 구매·증정 수, 내용량·단위·입수, 조건, 기간, **관측 날짜(KST)**. null끼리는 같다. 출처·관측 시각(시분초)·작성자는 보지 않는다. 철회·정정된 기록, 정정의 원본은 비교하지 않으므로 출처나 시각만 고치는 정정은 된다
- **멱등**: 같은 키·같은 내용 → 200 기존 기록(처음은 201). 같은 키·다른 내용(다른 경로 포함) → 409 `["body","idempotency_key"]` type `idempotency_mismatch`. 같은 키를 동시에 보내도 201은 하나다
- 서버가 채운 값(상품에서 복사한 규격, `PROMOTION`의 행사 기간)은 생략해도·같은 값을 명시해도 같은 요청으로 본다. **`PROMOTION`이 아닌 유형의 `valid_from`·`valid_until`은 요청 값 그대로 비교**한다: 처음에 보낸 기간을 생략하거나 `null`로 바꾸거나 다른 값으로 보내면 409 `idempotency_mismatch`(리뷰 1차)

**정정·철회 상태**
- 응답의 `state`: `CURRENT` · `SUPERSEDED`(정정됨, `superseded_at`) · `REVOKED`(철회됨, `revoked_at`·`revoke_reason`)
- 정정: 원본이 철회됨 409 type `revoked`, 이미 정정됨 409 type `superseded` + `latest_price_id`(체인의 최신), 실효 비활성 422 `["path","id"]` type `inactive`, 출처·관측 시각·행사까지 모든 값이 원본과 같으면 409 `["body"]` type `no_change`
- 철회: 이미 철회 409 type `already_revoked`, 정정된 기록 409 type `superseded` + `latest_price_id`(최신 기록을 철회한다)
- 정정과 철회가 동시에 오면 하나만 이긴다(다른 쪽은 409 `revoked` 또는 `superseded`)

가격 응답 항목: `{id, store_id, store_name, store_product_id, product_id, product_name, price_type, sale_price, regular_price, promotion_id, promotion_title, source_id, source_type, source_label, buy_count, free_count, conditions, quantity, quantity_unit, pack_count, observed_at, valid_from, valid_until, published_at, supersedes_id, superseded_at, revoked_at, revoke_reason, created_by_name, state}`

**입력 차단** — 가격 입력·정정은 마트별 상품이 실효 활성일 때만 받는다(마트별 상품·상품·상품군·카테고리·마트·지역 모두 활성, 5.2). 아니면 422 `["body","store_product_id"]`(정정은 `["path","id"]`) type `inactive`. 부모 행을 지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품 → 행사 순서로 `FOR SHARE` 잠근 뒤 판정하므로, 커밋 전인 비활성화와 경합하면 기다렸다가 비활성을 보고 거부한다

**오류**(`details[0]`에 type)

| status | type | loc | 추가 필드 |
|---|---|---|---|
| 409 | `duplicate_price` | `["body","sale_price"]` | `existing_price_id` |
| 409 | `retry` | `["body"]` | |
| 409 | `idempotency_mismatch` | `["body","idempotency_key"]` | |
| 409 | `no_change` | `["body"]` | |
| 409 | `revoked` | `["path","id"]` | |
| 409 | `superseded` | `["path","id"]` | `latest_price_id` |
| 409 | `already_revoked` | `["path","id"]` | |
| 409 | `already_confirmed` | `["path","id"]` | `new_promotion_id` |
| 422 | `inactive` | `["body","<필드>"]` · `["path","id"]` · 기간 확정은 `["body"]` | 기간 확정은 `price_ids` |
| 422 | `filter_required` | `["query","store_id"]` | |
| 422 | `source_store_mismatch` | `["body","source_id"]` | 가격·행사의 출처가 다른 마트 전용(보완 3, DB `price_records_source_store_match`·`promotions_source_store_match`) |
| 422 | `timestamp_format` | 시각 필드 | |
| 422 | `missing`·`not_allowed`·`other_store`(행사가 다른 마트)·`range`(시각 범위 포함)·`future`·`below_sale`·`promotion_period`·`spec_mismatch`·`incompatible_unit`·`has_period`·`replaced` | `["body","<필드>"]`(조건은 `["body","conditions","<키>"]`) | |
| 404 | — | — | 없는 가격·행사 id |

## 5.4 가격 비교 계산 (T09, 2026-12-13 사용자 결정 D1~D4 + claude-main 계약·보완 1·2·3)

HTTP 엔드포인트는 없다(공개 상품 가격 API는 T23, 가격 체크 화면·API는 해당 태스크). 계산은 프레임워크 독립 순수 모듈 `app/modules/comparison/`(`engine`·`price_check`·`output`, DB·FastAPI import 금지 — 테스트가 확인)이고, DB 입력은 읽기 전용 로더 `loader.py`가 읽는다. **같은 입력 + 같은 기준 시각(now)이면 같은 결과**다(BR-015). 계산 함수는 now를 인자로 받고 시계를 읽지 않으며 입력 순서와 무관하다. now는 현재 스냅숏의 평가 시각이다(과거 재구성 아님, 카탈로그 활성은 현재 값).

**가격 묶음**(통계를 나누는 단위, BR-007): `REGULAR` = 일반 관측가, `PROMOTION` = 현재 행사가(BR-004), 조건부 = `MEMBER`·`CARD`·`BULK`·`MULTIBUY`·`CLEARANCE`(MULTIBUY는 D3, **CLEARANCE는 2026-12-13 사용자 결정**). `purchase_limit`은 계산에 쓰지 않고 대표 기록의 유형·조건을 결과에 그대로 넘긴다.

**비교 유형**(기준 상품 P, D4·보완 3-5)

| 유형 | 상품 | 비고 |
|---|---|---|
| `EXACT` | P 자신 | |
| `UNIT` | 같은 상품군 ∧ 같은 `product_type` ∧ 브랜드·원산지·등급·품종·보관 키가 모두 같음(T07 `product_text_key`, NULL끼리 같음) ∧ 환산 규격(kg→g·L→mL 수량, 단위, 입수)이 다름. 어느 한쪽 수량이 없으면 규격 비교 불가 → UNIT | 이름·제조사는 보지 않는다 |
| `SIMILAR` | 같은 상품군의 나머지(규격까지 같은 다른 상품 포함) | EXACT 통계에 섞지 않는다(BR-003). 결과에 다른 속성 목록. 상품 차원이 P의 기준 단위와 다르면 "비교 불가 대체 후보"(`comparable=false`, 통계 없음) |

상품 분류와 기록 참여는 따로다. 분류된 상품의 기록이 단위가격을 낼 수 없으면 그 기록만 `unit_incompatible`.

**차원 판정**(리뷰 1차 S1-1): 차원은 g·kg → g, mL·L → mL, ea → ea이고 단·망·팩·없음은 환산 불가다. 상품 차원 = 상품 수량 단위의 차원(수량이 없으면 상품의 실효 기준 단위). UNIT·SIMILAR 기록은 **상품 차원과 기록 수량 단위 차원이 모두** P의 실효 기준 단위와 같아야 단위가격을 낸다(예: 500mL 상품에 직접 입력된 120g 기록, g 기준 P에 대한 1망 기록은 `unit_incompatible`. 분류는 유지). SIMILAR 후보의 `comparable`도 같은 상품 차원 판정을 쓴다. EXACT는 아래 규격 일치 규칙(보완 2·3-3)을 따른다.

**통계 포함 조건**(모두 만족, 아니면 제외 사유 1개 — 아래 순서가 우선)

| 사유 | 조건 |
|---|---|
| `revoked` · `superseded` | 현재 기록만(정정 체인은 최신본, 최신본이 철회면 체인 전체 제외) |
| `inactive_mapping` | 마트별 상품 실효 활성 = 매핑 ∧ 마트 ∧ 지역 ∧ 상품 ∧ 상품군 ∧ 카테고리. 요청 지역 마트만 읽는다 |
| `invalid_value` | 판매가 없음·0 이하·정수 아님(BR-006, DB가 막지만 순수 입력 방어. 다른 기록은 계속 집계) |
| `unreadable_time` | 로더가 해석할 수 없는 시각(±infinity, 연도 범위 밖)이 있는 행. 행 단위로 표시하고 나머지는 정상 계산(T08 이관 전 확인 8)을 건너뛴 직접 입력 방어) |
| `future_observed` | `observed_at > now + 5분` |
| `inactive_promotion` | 행사가: 연결 행사가 없거나 비활성(기간 확정으로 대체된 행사 포함) |
| `period_unknown` | 행사가: 행사 기간 한쪽이라도 없음(SPEC 기간 불명 행사 제외) |
| `upcoming` · `expired` | 기간 `[valid_from, valid_until)`(없는 쪽은 열림). 행사가의 기간 = 행사 기간 ∩ 기록 기간(기록의 NULL 끝은 열림). 표시 상태와 같은 판정 함수(`period_state`)를 쓴다 |
| `stale` | 관측가(행사가 외): 관측 나이 > 7일(168시간, 경계 포함은 통과). 기간 확정 행사가는 관측 나이와 무관(D2) |
| `unit_incompatible` | 비교 값을 낼 수 없음(아래) |

**상태**(표시, 기록마다): `REVOKED` > `SUPERSEDED` > `UPCOMING` > `EXPIRED` > `UNCONFIRMED_PERIOD`(행사 기간 한쪽이라도 없는 행사가) > `STALE`(관측가 7일 초과) > `ACTIVE`. UPCOMING·EXPIRED·ACTIVE는 위 교집합 기간으로 정하므로, 확정 행사 + 기록 기간 NULL이면 `ACTIVE`이고 통계에 들어간다(리뷰 1차 S2-2). **최신성**: 관측 나이 = max(0, now − observed_at). ≤24시간 `FRESH`, ≤72시간 `RECENT`, ≤7일 `AGING`, 초과 `STALE`(경계 포함).

**값**(내부는 정확한 유리수 `Fraction`)
- 받는 총량 = 수량 × 입수 × 배수(MULTIBUY 구매+증정, BULK `bundle_quantity`, 그 밖 1). 기록의 규격을 쓴다. 증정은 **같은 상품 증정만** 전제한다(SPEC "서로 다른 증정품은 단순 합산 금지" — T08 입력에 다른 증정품이 없다. 수집·검수가 이 전제를 지킨다)
- 출력 반올림은 정수 계수·지수로 `Decimal`을 직접 만들어 호출자의 Decimal 문맥(정밀도·반올림)과 무관하다(리뷰 1차 S2-3)
- 단위가격 = 판매가 ÷ 받는 총량(환산) × **기준 상품 P의 실효 기준량**(상품 재정의 또는 카테고리). UNIT·SIMILAR도 P의 기준으로 통일한다. P의 기준 단위와 차원이 다르거나(g↔mL↔ea), 단·망·팩이거나, 수량이 없으면(기준이 ea일 때만 구매 단위 1개 = 1 ea) 단위가격 없음
- 기록의 표시 단위가격(`unit_price`)도 비교 값과 같은 판정(`record_unit_price`)을 쓴다. 상품 차원이 P와 달라 비교 불가인 UNIT·SIMILAR 기록은 단위가격 없음(원 판매가는 유지, 재리뷰 1 S2-R1-2)
- 비교 값(순위·대표가·통계): EXACT는 P에 수량이 있으면 기록 규격이 P와 같아야 하고(다른 레거시 행은 `unit_incompatible`), P 단위가 단·망·팩이면 그 단위 1단위당 금액(`PER_UNIT`), 아니면 단위가격(`UNIT_PRICE`). UNIT·SIMILAR는 단위가격만(BR-002)
- 할인율 = 1 − (판매가 ÷ 배수) ÷ (정상가 ÷ 정상가 배수). 정상가 배수는 MULTIBUY = 구매 수, BULK = 묶음 수, 그 밖 1. 정상가가 없으면 할인율 없음(SPEC)

**대표가**(D1·보완 1-5·3-1): 비교 유형 × 가격 묶음마다 (1) (마트, 상품)마다 **KST 관측일 내림차순 → 비교 값 오름차순 → 가격 id(UUID 문자열) 오름차순**으로 1건(같은 날이면 시분초는 보지 않는다. `published_at`·`created_at`은 쓰지 않는다), (2) 마트마다 그 상품 대표들 중 비교 값 최저, 같으면 상품 id 오름차순 1건. 통계 후보였지만 밀린 기록은 `not_representative`(제외 사유와 구분).

**통계**(비교 유형 × 가격 묶음마다, 대표 1건 = 마트 1곳): 0곳 `NONE`(숫자 없음), 1곳 `SINGLE`(그 값만), 2곳 `LOW_SAMPLE`(최저·최고·산술평균 + 표본 부족 안내), 3곳 이상 `OK`. 대표 기록 목록은 **가격 id** 순, 최저·최고 동률 마트 목록은 **마트 id** 순(UUID 문자열, 리뷰 1차 S3-1). 출력은 값 종류(`UNIT_PRICE` + 기준량·단위 / `PER_UNIT` + 단위), 값은 소수 2자리, 대표 기록의 판매가(`Won`).

**가격 체크**(F-04, 순수 함수 `check_price`): 입력 금액은 정수 1~99,999,999(아니면 `invalid_amount`). EXACT·REGULAR 통계와 **같은 대표 기록**으로 비교한다.

| 입력 | 비교 | 차액 |
|---|---|---|
| 금액만 | 대표 기록의 판매가(원). P에 수량이 없으면(수량 없는 FRESH) `quantity_required` | 원 정수 |
| 금액 + 수량·단위 | 입력 단위가격(P의 실효 기준량)과 대표 단위가격. 차원이 다르거나 PER_UNIT 상품이면 `unit_incompatible`, 수량 0 이하·단위 누락은 `invalid_quantity` | 단위가격 차(소수 2자리) |

0곳: 값 없음. 1곳: 그 가격과의 차액만. 2곳부터 차액 = 입력 − 최저, 평균 대비 비율 = (입력 − 평균) ÷ 평균 × 100(반올림 전 평균), 판단 `LOWEST`(입력 ≤ 최저)·`BELOW_AVERAGE`·`AVERAGE`(= 평균)·`ABOVE_AVERAGE`(≤ 최고)·`HIGHEST`. 2곳은 표본 부족 안내.

**로더**(읽기 전용, `load_comparison_input(conn, product_id, region_id, now)`): 기준 상품 id·지역 id → 상품군의 상품 전부(실효 기준량·텍스트 키) + 요청 지역 마트의 정정 체인 최신본(철회된 최신본, 실효 비활성 매핑 기록 포함 — 제외 사유용). now는 `compare`에 넘기는 값과 같아야 한다. **읽기 범위**(리뷰 1차 S2-1): (1) `observed_at ≥ now − 168시간`(경계 포함), (2) now가 연결 행사 기간 안인 행사가(관측 나이 무관), (3) 그 밖의 기록은 (마트별 상품, 가격 묶음)마다 (a) 재확인 표시 가능한 최신본 = 철회 아님 ∧ 기록 기간이 now에 ACTIVE(`valid_from` 없음 또는 ≤ now, `valid_until` 없음 또는 > now) 중 가장 최근 1건("재확인 필요" 표시, 재리뷰 2) + (b) 전체 중 가장 최근 1건(감사, a와 같으면 1건)(관측 시각 내림차순 → id, 재리뷰 1 S2-R1-1). 비활성 매핑 기록도 같은 범위다. 창 밖의 만료·시작 전 가격은 (b)일 때만 읽는다(더 최근 기록이 있으면 읽지 않음). 창 하한은 엔진과 같은 상수(`STALE_AFTER`)로 Python에서 절대 시각을 계산해 넘긴다. SQL은 세션 `TimeZone`에 기대는 날짜·interval 계산을 하지 않는다(재리뷰 1 S1-R1-1: `interval '7 days'`는 일광 절약 시간 지역에서 168시간이 아니다). 미래 관측 경계(+5분)와 KST 날짜는 엔진(Python)에서만 계산한다. **시각 정규화**(재리뷰 2): 로더·`compare`는 받은 now를 먼저 UTC로 바꾸고, 엔진은 기록의 관측·기간·행사 기간 시각도 UTC로 바꾼 뒤 계산한다(같은 `ZoneInfo`끼리의 뺄셈·비교는 벽시계 연산이라 일광 절약 시간에 한 시간이 어긋난다). KST 날짜만 고정 +09:00으로 변환한다. 가격 체크는 시각을 쓰지 않는다. 22,000건(마트 20 × 상품 10 × 110일) 측정에서 1,800건만 읽고 DB 실행 약 41ms(전체 읽기 121ms). 기존 인덱스 `price_records_store_product_observed_idx`를 써서 새 인덱스는 두지 않았다. **한 SQL 문장**이라 어느 격리 수준에서든 한 스냅숏이다(중간에 커밋된 정정·기준량 변경이 섞이지 않는다). 쓰기·행 잠금·새 DB 객체 없음, `app_api`의 기존 SELECT 권한만 쓴다. 기준 상품이 없으면 `None`, 지역이 없으면 기록이 빈 입력.

## 5.5 수집 이미지 업로드 (T11, 2026-12-14 사용자 결정 + claude-main 기술 결정·확인)

> 상태: 확정·구현(2026-12-14). 1단계 초안의 제안은 claude-main이 모두 채택했다(서명 URL 2시간 + upsert 없음 + 시도 id 경로, 이미지별 verify, `collection_type`, `STORAGE_UNAVAILABLE`, 같은 수집 안 중복 포함, 제안 값 전부, pi-heif(리뷰 1차에서 pillow-heif로 교체), httpx, 썸네일 없음, 출처 연결은 T17). 리뷰 1차(2026-12-14) 반영: 이어 올리기(`uploaded`·`replace`), 잠금 안 상태로 verify 결과 결정, `VERIFY_BUSY`, `objects_deleted`. 재리뷰 1 반영: 업로드 시도 식별자 `attempt_id`(verify·replace 필수, 잠금 안 대조), cancel의 수집 prefix 전체 삭제·재확인. 구현 `app/modules/collection/`, 테스트 `tests/db/test_collection_api.py`·`test_collection_storage_privacy.py`

관리자가 전단지·영수증·가격표 이미지를 올린다. **수집 1건 = 이미지 1~10장**(전단지 여러 페이지를 한 단위로 검수, 사용자 결정). 이미지는 모두 비공개이고 관리자만 본다. AI 추출(T13)·마스킹(T12)·처리 상태(T14)는 이 절 밖이다. 이 절의 엔드포인트는 외부 AI를 부르지 않는다.

공통: 모두 **관리자 전용**(`admin_api`, `Cache-Control: no-store`). 요청 단위 트랜잭션이 아니라 autocommit + 쓰기마다 짧은 트랜잭션(5.5.4), 40001·40P01 → 409 `["body"]` type `retry`(5.3절과 같음). 작성자는 로그인한 관리자.

### 5.5.1 흐름과 제한값

1. **생성** `POST /admin/collections` → 수집(`UPLOADING`) + 이미지 슬롯마다 서명 업로드 URL
2. **업로드** 브라우저가 슬롯마다 서명 URL에 파일을 `PUT`(Supabase Storage로 직접. API·웹 프록시를 거치지 않는다)
3. **검증** `POST /admin/collections/{id}/images/{image_id}/verify` → API가 그 이미지 하나를 검사하고 보기용 파생본을 만든다(`VERIFIED`)
4. **확정** `POST /admin/collections/{id}/finalize` → 모든 이미지가 `VERIFIED`면 수집이 `UPLOADED`

- 실패 슬롯은 URL을 다시 받아(`.../upload-url`) 2·3을 반복한다. 업로드 중인 수집은 취소(`.../cancel`)할 수 있다
- **직접 업로드 근거**(claude-main 결정 1): 웹 프록시 본문 상한 1MB와 배포 호스팅(R01 미정)의 요청 본문 제한에 막히지 않는다. Storage 비밀 키는 API에만 있다
- **검증을 이미지마다 나눈 이유**(claude-main 초안 "finalize에서 한꺼번에 검증"의 대안, 채택): finalize 한 요청이 최대 10 × 15MiB를 내려받아 디코드하면 배포 호스팅의 요청 시간·메모리 한도(R01 미정)에 걸리기 쉽다. 이미지마다 검증하면 한 요청이 15MiB 1장만 다루고, 웹이 올린 직후 그 이미지의 오류를 바로 보여 줄 수 있고, 재시도 단위도 이미지 하나가 된다. finalize는 상태 확인과 전환만 한다

| 항목 | 값 | 근거 |
|---|---|---|
| 형식 | JPEG·PNG·WebP·HEIC(HEIF 컨테이너의 HEVC 이미지) | 사용자 결정. AVIF 등 다른 HEIF 계열은 거부 |
| 파일 크기 | 1바이트 ~ **15MiB**(15,728,640바이트) | 사용자 결정(파일당 15MB). 버킷 `file_size_limit`과 검증이 같은 값 |
| 픽셀 수 | 가로 × 세로 ≤ **50,000,000** | 압축 폭탄 방지. 휴대폰 50MP 모드(8160 × 6120 = 49.9M)까지 받는다. 200MP 모드 원본은 거부(웹이 안내). 디코드 피크 메모리(최대 RSS 증가, 2026-12-14 macOS 실측, 축소 먼저 적용 뒤): 50MP JPEG 약 0.4GB, 50MP RGBA PNG 약 0.6GB, 25MP HEIC 약 0.55GB(수정 전 0.64~0.8GB). 디코드는 프로세스당 1개라 이 값 + 내려받은 원본(최대 15MiB × 동시 verify 2)이 R01 메모리 입력값이다 |
| 이미지 수 | 수집당 1~10 | 사용자 결정 |
| 서명 업로드 URL 수명 | **2시간**(Supabase Storage 설정값, 요청마다 정할 수 없음) | 아래 "서명 URL" |

**서명 URL**(claude-main 결정 1의 "짧은 만료(예 10분)"는 지킬 수 없음 — 확인 결과, 아래 방식 채택)
- Supabase Storage의 서명 업로드 토큰은 **버킷·경로·upsert 여부·만료만** 담는다. 만료는 서버 설정 `UPLOAD_SIGNED_URL_EXPIRATION_TIME`(로컬 storage-api v1.106.5에서 7200초 확인, 호스팅도 2시간)이고 요청마다 줄일 수 없다. 크기·MIME은 토큰에 묶이지 않고 업로드 때 **버킷 설정**으로만 막힌다
- 그래서 수명 대신 경로로 묶는다:
  - 토큰은 **upsert 없이** 발급한다. 객체가 이미 있는 경로에는 다시 올릴 수 없으므로(Storage 409), 검증을 마친 원본을 같은 토큰이나 유출된 URL로 덮어쓸 수 없다
  - 객체 경로에 **업로드 시도 id**(`upload_id`)를 넣는다. 검증에서 거부된 객체는 지우고 슬롯의 `upload_id`를 새로 만든다. 이전 토큰으로 옛 경로에 다시 올려도 DB가 가리키지 않는 고아 객체일 뿐이다(T14가 치운다)
  - 응답의 `expires_at`은 API가 발급 시각 + 2시간으로 계산한 **참고값**이다. 웹은 그 전에 업로드를 끝내고, 지나면 URL을 다시 받는다
- 서명 URL·토큰은 로그에 남기지 않는다(API·웹 모두)

### 5.5.2 엔드포인트

| 요청 | 본문·조건 | 성공 |
|---|---|---|
| `POST /admin/collections` | `{collection_type, store_id, image_count, idempotency_key}` | 201 `{collection, uploads}`. 같은 키·같은 본문이면 200(같은 수집, `PENDING` 슬롯만 다시 안내 — 원본이 이미 있으면 `uploaded: true`) |
| `GET /admin/collections?collection_type&store_id&status&limit&cursor` | — | 200 목록. `created_at` desc, id. 커서 종류 `admin-collections` |
| `GET /admin/collections/{id}` | — | 200 수집 + `images`(순서대로) |
| `POST /admin/collections/{id}/images/{image_id}/upload-url` | 본문 없음 또는 `{replace: bool, attempt_id: uuid}`(replace 기본 false, strict. replace=true면 attempt_id 필수, 없으면 422) | 200 업로드 항목 1개(아래, 현재 시도의 `attempt_id` 포함). `PENDING` 슬롯만. 원본이 이미 있으면 `uploaded: true`(URL 없음 → verify). `replace: true`면 수집 → 슬롯 순으로 잠그고 `UPLOADING`·`PENDING`·`attempt_id` = 현재 시도를 한 트랜잭션에서 확인한 뒤 새 시도를 만들고(옛 원본 삭제) 새 경로 URL. 현재 시도가 아니면 409 `attempt_mismatch`(URL·새 시도 값을 주지 않는다), 취소가 먼저면 409 `not_uploading`(경로 그대로) |
| `POST /admin/collections/{id}/images/{image_id}/verify` | `{attempt_id: uuid}` 필수(검증할 업로드 시도 = 그 파일을 올린 업로드 항목의 `attempt_id`) | 200 이미지(`VERIFIED`). 같은 시도가 이미 `VERIFIED`면 같은 결과 200(확정 뒤 재시도 포함. 취소된 수집은 409 `not_uploading`). `attempt_id`가 현재 시도가 아니면 409 `attempt_mismatch`(그 시도가 거부돼 바뀐 경우는 그 거부 type) — **다른 파일을 확정하지 않는다** |
| `POST /admin/collections/{id}/finalize` | 본문 없음 | 200 수집(`UPLOADED`). 이미 `UPLOADED`면 200. 그 밖의 상태(`CANCELLED`·`PROCESSING`·`PENDING_REVIEW`·`FAILED`·새 상태)는 409 `not_uploading` |
| `POST /admin/collections/{id}/cancel` | 본문 없음 | 200 수집(`CANCELLED`) + `objects_deleted: bool`(이번 요청 끝에 이 수집의 객체가 **하나도 남지 않았음**을 확인했는지 — 과거 시도 포함). 이미 `CANCELLED`면 200(남은 객체 삭제를 다시 시도) |
| `GET /admin/collections/{id}/images/{image_id}/content?variant=display\|original` | `variant` 기본 `display` | 200 이미지 바이트(아래 "바이트 응답") |

- `collection_type`: `FLYER`·`RECEIPT`·`PRICE_TAG`(가격 출처 `source_type`과 같은 값. 이름은 `source_type`·`price_type`과 맞춤)
- `store_id`: 필수. 없으면 422 `["body","store_id"]` type `missing`, 실효 비활성(마트·지역)이면 type `inactive`(지역 → 마트 `FOR SHARE` 잠금 뒤 판정, 5.3절과 같음)
- `image_count`: 정수 1~10(밖이면 422, pydantic 기본 type). 문자열·실수(`"3"`·`2.0`)도 422(strict)
- 모르는 필드는 422(`extra="forbid"`). 예: `filename`
- `idempotency_key`: 8~128자 `[A-Za-z0-9._:-]`(5.3절과 같음). 같은 키·다른 본문은 409 `["body","idempotency_key"]` type `idempotency_mismatch`. 같은 키를 동시에 보내도 201은 하나
- 수집에 가격 출처(`price_sources`)는 첫 공개 때 만들어 연결한다: 수집마다 같은 유형·마트의 출처 1개(T17, 5.13.2)
- 원래 파일 이름은 **받지 않는다**(본문에 필드가 없다. 개인정보가 섞일 수 있음). 웹도 Storage 경로·메타데이터에 넣지 않는다

**응답 모양**

```json
{
  "collection": {
    "id": "…", "collection_type": "RECEIPT", "store_id": "…", "store_name": "OO마트",
    "status": "UPLOADING", "image_count": 2, "verified_count": 0,
    "created_by_name": "운영자", "created_at": "…Z", "updated_at": "…Z",
    "uploaded_at": null, "cancelled_at": null,
    "review_completed_at": null, "originals_delete_after": null,
    "images": [
      { "id": "…", "position": 1, "status": "PENDING", "format": null, "byte_size": null,
        "width": null, "height": null, "sha256": null, "verified_at": null, "last_rejection": null }
    ]
  },
  "uploads": [
    { "image_id": "…", "position": 1, "attempt_id": "…", "uploaded": false, "upload_url": "https://…/storage/v1/object/upload/sign/collection-images/originals/…?token=…", "expires_at": "…Z" },
    { "image_id": "…", "position": 2, "attempt_id": "…", "uploaded": true, "upload_url": null, "expires_at": null }
  ]
}
```

- 목록 항목은 `images`가 없는 수집 모양(`verified_count`로 진행 표시). 상세·verify·finalize·cancel 응답의 이미지 항목은 위 모양
- `format`: `JPEG`·`PNG`·`WEBP`·`HEIC`(매직 바이트와 디코드로 판별한 값. 업로드 Content-Type이 아니다). `width`·`height`: 회전(EXIF orientation)을 적용한 뒤의 픽셀 크기. `sha256`: 원본 바이트의 소문자 16진수 64자
- `last_rejection`: 마지막 검증 거부의 type(아래 오류 표) 또는 null. 슬롯이 다시 `PENDING`이 된 이유를 웹이 보여 준다

**이어 올리기**(T11 리뷰 1차 S1-3·웹 S2-2, 2026-12-14 확정)
- 서명은 upsert 없이 발급하므로 원본이 이미 있는 경로에는 Storage가 서명을 거절한다(400 + 본문 `statusCode: "409"`). 이건 장애가 아니라 "이미 올라감"이라 503이 아니라 업로드 항목 `uploaded: true`(URL·만료 null)로 답한다. 생성 재요청과 upload-url이 같은 모양이다
- 세 경계: (1) PUT 성공·verify 전 → `uploaded: true` → verify 200. (2) verify 성공·응답 소실 → 슬롯 `VERIFIED` → upload-url 409 `already_verified`, 생성 재요청의 `uploads`에서 빠짐, verify 다시 200. (3) 객체 없음 → `uploaded: false` + 새 URL, verify는 409 `not_uploaded`
- **업로드 시도 식별자 `attempt_id`**(재리뷰 1 S1-3): 업로드 항목마다 그 시도의 `attempt_id`(= 슬롯 `upload_id`, `uploaded: true`여도 그 시도의 값)를 준다. 웹은 파일을 올린 항목의 `attempt_id`를 그 파일과 묶어 두고 verify·replace에 그대로 보낸다. 서버는 처음 읽을 때와 마지막 잠금 때 현재 시도와 대조한다
- 사용자가 **다른 파일을 새로 고르면** `upload-url {replace: true, attempt_id: <지금 알고 있는 시도>}` → 받은 새 항목의 URL로 PUT → 그 항목의 `attempt_id`로 verify. 파일을 새로 고르지 않은 재진입은 `upload-url`(replace 없이)로 현재 시도를 받아 verify부터(이때 확정되는 것은 이미 올라가 있는 파일이다)
- **409 `attempt_mismatch`는 자동 재검증 금지 신호**다: 다른 화면·탭이 이 슬롯을 바꿨다. 웹은 현재 시도로 다시 verify하지 말고 멈춰 사용자에게 파일을 다시 고르게 한다(다시 고르면 replace). 같은 `attempt_id`로 재시도해도 같은 409다. 이렇게 하면 서버가 확정하는 파일은 그 시도를 받은 화면이 올린 파일이다(테스트 `test_replace_before_verify_never_confirms_other_file`·`test_replace_during_verify_never_confirms_other_file`·`test_concurrent_replace_loser_gets_no_url`)
- replace와 진행 중인 verify가 겹치면 verify는 409 `attempt_mismatch`로 끝나고 자기 파생본을 지운다

**웹 업로드 규칙**(claude-1용)
- `PUT upload_url`, 본문 = 파일 바이트 그대로(멀티파트 아님), `Content-Type` = `image/jpeg`·`image/png`·`image/webp`·`image/heic`·`image/heif` 중 하나. 브라우저가 형식을 비워 주면(HEIC에서 흔함) 확장자로 정하고, 그래도 모르면 올리지 않고 안내한다. `x-upsert` 헤더를 보내지 않는다
- **Storage가 직접 답하는 실패**(로컬 storage-api v1.106.5 실측, 테스트 `test_storage_upload_failures_report_status_in_body`): **HTTP status는 모두 400**이고 원인은 JSON 본문 `statusCode`(문자열)·`error`에 있다. 2절 오류 모양이 아니다. 웹은 본문 `statusCode`로 분기하고, 본문이 없거나 숫자가 아니면 HTTP status를 쓴다(호스팅 Storage 버전이 실제 status를 줄 수 있어서)

  | 상황 | HTTP | 본문 `statusCode` · `error` | 웹 처리 |
  |---|---|---|---|
  | 토큰 만료·변조 | 400 | `"400"` · `InvalidJWT` | upload-url로 URL을 다시 받아 1회 재시도 |
  | 허용 밖 Content-Type(빈 값·`application/octet-stream` 포함) | 400 | `"415"` · `invalid_mime_type` | 형식 안내(재시도 없음) |
  | 15MiB 초과(버킷 한도) | 400 | `"413"` · `Payload too large` | 크기 안내(재시도 없음) |
  | 같은 경로에 이미 객체 있음 | 400 | `"409"` · `Duplicate` | 이미 올라간 슬롯 → verify를 부른다 |
- **CORS**(실측, 테스트 `test_browser_preflight_for_signed_put_is_allowed`): 로컬 Storage는 `PUT` + `content-type` 사전 요청을 `127.0.0.1:3000`·`localhost:3000` 모두 허용한다(`Access-Control-Allow-Origin: *`). 실패 응답에도 CORS 헤더가 있어 브라우저가 본문을 읽을 수 있다
- **서명 URL의 주소**: API 설정 `SUPABASE_STORAGE_PUBLIC_URL`(없으면 `SUPABASE_URL`)로 만든다. **웹 `NEXT_PUBLIC_SUPABASE_URL`과 같은 origin이어야 한다**(`127.0.0.1`과 `localhost`는 다른 origin. 웹은 다른 origin의 URL로 올리지 않는다). API 자신의 Storage 호출은 늘 `SUPABASE_URL`로 한다(배포에서 내부 주소를 쓸 수 있게). 테스트 `test_upload_url_uses_public_base`
- **verify 시간**(2026-12-14 로컬 Apple Silicon 측정, 내려받기 + 디코드·파생본 + 파생본 저장): 14.3MB HEIC(5000×5000 잡음, 최악 비트레이트) 1.5~1.7초, 50MP HEIC(7000×7000) 0.8초. 디코드는 프로세스당 1개라 **여러 verify를 동시에 보내면 줄을 선다**(10장 동시면 마지막 응답까지 약 15초). 웹은 verify를 순서대로(동시 1~2개) 부른다. 배포 CPU에서의 시간은 R01에서 다시 잰다
- 업로드가 끝나면 그 이미지의 verify를 부른다. 전부 `VERIFIED`가 되면 finalize
- CSP `connect-src`에 Supabase Storage 출처가 필요하다

**검증(verify)이 하는 일** — 이미지 하나, 순서대로

1. 수집이 `UPLOADING`이고 이미지가 `PENDING`인지 본다
2. Storage에서 현재 경로의 원본을 내려받는다(서버 비밀 키). 없으면 409 `not_uploaded`. 15MiB를 넘는 바이트가 오면 그 자리에서 끊고 413
3. **매직 바이트**로 형식을 판별한다(Content-Type·확장자는 보지 않는다). JPEG `FF D8 FF`, PNG `89 50 4E 47 0D 0A 1A 0A`, WebP `RIFF????WEBP`, HEIC = ISO BMFF `ftyp` 박스의 major·compatible brand에 `heic`·`heix`·`heim`·`heis`가 있음. 그 밖(AVIF `avif`, GIF, PDF 등)은 415
4. 헤더의 픽셀 크기로 상한을 먼저 본다(디코드 전) → 413 `too_many_pixels`. Pillow 자체 폭탄 검사(`MAX_IMAGE_PIXELS`)는 끈다: 상한~2배를 경고로만 알려 경고를 오류로 바꾸는 실행에서 500이 되기 때문이다. 이 검사가 그 역할을 한다
5. **실제 디코드**(Pillow 13.0.0, HEIC는 pillow-heif 1.9.0 — 번들 libheif 1.23.7·libde265 1.1.3. pi-heif 1.4.0은 libheif 1.23.0이 CVE-2026-84383(1.22.0~1.23.1 힙 범위 밖 쓰기) 영향이고 유지보수가 끝나 교체, 리뷰 1차 S1-1. 로드된 libheif ≥ 1.23.2를 테스트 `test_heic_decoder_has_fixed_libheif`가 CI x64에서도 확인. Pillow에는 판별한 형식의 디코더만 쓰게 한다). 주 이미지 전체를 픽셀까지 읽는다. 깨짐·잘림·헤더와 다른 형식이면 422 `undecodable`. 여러 프레임인 **WebP·PNG(APNG)만** 415 `animated`. JPEG의 MPF 보조 이미지(카메라 미리보기·게인맵, Pillow가 MPO로 여는 일반 사진)와 HEIC의 보조 이미지는 무시하고 주 이미지만 쓴다(리뷰 1차 S2-1)
6. sha256을 계산하고 **중복**을 본다: 취소되지 않은 다른 이미지(같은 수집 포함)에 같은 값이 있으면 409 `duplicate_image`. 이 조회를 통과한 뒤 같은 바이트의 다른 검증이 먼저 커밋하면 8의 DB 고유 인덱스(`collection_images_sha256_key`)가 막고 같은 409가 된다(방금 만든 파생본도 지운다)
7. **보기용 파생본**을 만든다: 긴 변 최대 4096px로 먼저 축소(확대하지 않음, 메모리) → 회전 적용 → RGB(투명은 흰 배경) → JPEG 품질 85. **RGB 색공간 ICC 프로필만** 남긴다(CMYK·GRAY 프로필은 RGB 픽셀과 맞지 않아 뺀다, 리뷰 1차 S3-3). EXIF·XMP·GPS 등 메타데이터는 모두 뺀다. `display/` 경로에 저장(같은 `upload_id`면 덮어쓰기)
8. 수집 행 `FOR SHARE`, 슬롯 행 `FOR UPDATE`로 잠그고 **잠금 안에서 읽은 현재 상태**로 정한다(리뷰 1차 S1-2): 슬롯의 `upload_id`가 요청의 `attempt_id`와 다르면 방금 만든 파생본을 지우고 409(`last_rejection`이 있으면 그 거부, 없으면 `attempt_mismatch`). 1단계(처음 읽기)에서도 같은 대조를 해서 다르면 내려받지 않고 409. 수집이 취소됐으면 파생본을 지우고 409 `not_uploading`. 같은 시도가 이미 `VERIFIED`면(다른 verify가 먼저 통과, 확정까지 끝났어도) **아무것도 지우지 않고** 200 — 같은 바이트라 같은 경로에 같은 파생본이고 DB가 가리킨다. 아니면 `VERIFIED`로 바꾼다

- 3~6에서 거부하면 슬롯의 `upload_id`를 새로 만든 뒤(`last_rejection` 기록, DB 커밋) **옛 원본 객체를 지우고** 오류로 답한다. 웹은 URL을 다시 받아 올린다. `upload_id`를 바꾸지 못했으면(다른 요청이 먼저 바꿈) 다시 읽고, 같은 시도가 그사이 `VERIFIED`가 됐으면(중복을 막던 수집이 취소된 경우 등) 그 결과 200을 주고 지우지 않는다(리뷰 1차 S3-1). DB가 가리키는 경로는 어느 경우에도 지우지 않는다
- 같은 바이트는 항상 같은 결과다(결정적. 예외는 `duplicate_image`로, 막던 수집이 취소되면 바뀐다)
- 처리 동시성: 프로세스당 verify 2개(`VERIFY_CONCURRENCY`, 내려받기·디코드), 그중 디코드 1개. 차례를 10초(`VERIFY_WAIT_SECONDS`·`DECODE_WAIT_SECONDS`) 안에 못 얻으면 503 `VERIFY_BUSY` + `Retry-After: 5`(웹 프록시 헤더 대기 15초 안에 답하기 위해, 리뷰 1차 S3-2). 배포 사양에 맞춘 재조정은 R01
- 원본은 **받은 그대로** 보관한다(EXIF·GPS 포함, 2026-12-14 사용자 결정). 메타데이터는 보기용 파생본에서만 뺀다

**finalize** — 허용 목록: `UPLOADING`(확정)과 이미 `UPLOADED`(멱등 200)만, 그 밖은 409 `not_uploading`(2026-12-21 핫픽스 리뷰 수정 1). 응답 상세는 행 잠금을 쥔 같은 트랜잭션 안에서 읽어, 확정 직후 시작된 추출 상태와 섞이지 않는다. 모든 이미지가 `VERIFIED`면 `UPLOADED`, `uploaded_at` 기록. 아니면 409 `images_not_verified` + `image_ids`(아직 `PENDING`인 이미지). 다른 작업은 하지 않는다

**cancel** — 허용 목록: `UPLOADING`(취소)과 이미 `CANCELLED`(남은 객체 삭제 재시도)만. 그 밖의 모든 상태(`UPLOADED`·`PROCESSING`·`PENDING_REVIEW`·`FAILED`, 앞으로 생길 상태 포함)는 409 `not_uploading`이고 상태·객체를 건드리지 않으며 Storage를 부르지 않는다(2026-12-21 핫픽스: 처리 이후 수집의 객체를 지우던 결함). `UPLOADING`이면 DB를 먼저 `CANCELLED`로 커밋한 뒤 그 수집의 객체를 **모두** 지운다: DB의 현재 경로 + Storage 목록으로 찾은 `originals/{id}/`·`display/{id}/` 아래 전부(replace·거부 때 지우지 못한 과거 시도의 원본, 남은 파생본, 옛 토큰 고아 포함). 지운 뒤 다시 목록을 봐서 비어 있을 때만 `objects_deleted: true`. 목록·삭제가 실패하거나 남은 것이 있으면 200 + `false`(웹은 "취소됨"과 "사진까지 삭제됨"을 구분해 보여 준다, 재리뷰 1 S2-5). 남은 객체는 다시 cancel하거나 T14가 지운다. 취소된 수집의 이미지는 중복 판정에서 빠진다 — `released_at`은 DB 트리거 `collections_release_images`가 취소 전이와 같은 트랜잭션에서 채운다. Storage 설정(`SUPABASE_URL`·`SUPABASE_SECRET_KEY`)이 없으면 핸들러 전에 503 `STORAGE_UNAVAILABLE`(취소 안 됨). `UPLOADED` 이후의 취소·반려는 T14·T16이 정한다

**바이트 응답**(`.../content`) — API가 Storage에서 읽어 그대로 흘려보낸다. 서명 다운로드 URL은 쓰지 않는다(링크가 새면 로그인 없이 열린다, claude-main 결정 2e)

| 헤더 | `display` | `original` |
|---|---|---|
| `Content-Type` | `image/jpeg` | 판별한 형식(`image/jpeg`·`image/png`·`image/webp`·`image/heic`) |
| `Content-Disposition` | `inline` | `attachment; filename="<image_id>.<jpg\|png\|webp\|heic>"`(원래 파일 이름 아님) |
| 공통 | `Cache-Control: private, no-store` · `X-Content-Type-Options: nosniff` · `Content-Security-Policy: default-src 'none'; sandbox` · `Cross-Origin-Resource-Policy: same-origin` | |

- **`variant=original`은 받은 그대로라 촬영 위치(EXIF GPS) 등 메타데이터가 들어 있을 수 있다**(2026-12-14 사용자 결정). 내려받은 원본을 공유할 때 주의한다. `display`에는 없다(테스트 `test_rotation_applied_and_gps_only_in_original`)
- 관리자 경로 공통 `no-store` 미들웨어는 이미 `no-store`를 담은 값을 덮어쓰지 않는다(`app/core/cache_control.py`)
- `VERIFIED` 이미지만. `PENDING`은 409 `not_verified`. 취소된 수집, DB에는 있는데 객체가 없는 경우는 404. 객체 누락은 로그 `collection_object_missing`(id만). 보관 기한 삭제가 확인된 변형은 410 `GONE` type `retention_deleted`(T14b, 5.9.3)
- 웹 프록시는 이 응답을 **버퍼링하지 않고** 바이너리 그대로 넘기고 위 헤더를 유지해야 한다(claude-1)

### 5.5.3 오류

| status | `code` | type | loc | 추가 필드 | 경로 |
|---|---|---|---|---|---|
| 409 | `CONFLICT` | `idempotency_mismatch` | `["body","idempotency_key"]` | | 생성 |
| 409 | `CONFLICT` | `retry` | `["body"]` | | 모든 POST |
| 409 | `CONFLICT` | `not_uploading` | `["path","id"]` | | upload-url·verify(수집이 `UPLOADING`이 아님)·finalize(`UPLOADING`·`UPLOADED`가 아님)·cancel(`UPLOADING`·`CANCELLED`가 아님) |
| 409 | `CONFLICT` | `already_verified` | `["path","image_id"]` | | upload-url |
| 409 | `CONFLICT` | `not_uploaded` | `["path","image_id"]` | | verify(객체 없음) |
| 409 | `CONFLICT` | `duplicate_image` | `["path","image_id"]` | `existing_collection_id`·`existing_image_id` | verify |
| 409 | `CONFLICT` | `attempt_mismatch` | `["body","attempt_id"]` | | verify(요청한 시도가 현재 시도가 아님), upload-url replace(바꾸려는 시도가 현재가 아님 — 다른 replace가 먼저). 자동 재시도 금지 |
| 409 | `CONFLICT` | `images_not_verified` | `["path","id"]` | `image_ids` | finalize |
| 409 | `CONFLICT` | `not_verified` | `["path","image_id"]` | | content |
| 413 | `PAYLOAD_TOO_LARGE` | `file_too_large` · `too_many_pixels` | `["path","image_id"]` | | verify |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | `unsupported_format` · `animated` | `["path","image_id"]` | | verify |
| 422 | `VALIDATION_ERROR` | `undecodable` | `["path","image_id"]` | | verify |
| 422 | `VALIDATION_ERROR` | `missing` · `inactive` | `["body","store_id"]` | | 생성 |
| 400 | `BAD_REQUEST` | | | | 목록(깨진 커서) |
| 404 | `NOT_FOUND` | | | | 없는 수집·이미지 id, 다른 수집의 이미지 id, content의 취소·객체 없음 |
| 503 | `STORAGE_UNAVAILABLE`(5xx 코드, 2절 표에 등록) | | | | Storage 호출 실패·시간 초과(서명·내려받기·올리기·열기), Storage 설정(`SUPABASE_URL`·`SUPABASE_SECRET_KEY`) 없음 |
| 503 | `DATABASE_UNAVAILABLE` | | | | DB 장애(5절과 같음) |
| 503 | `VERIFY_BUSY`(5xx 코드, 2절 표에 등록) | | | | verify 차례 대기 10초 초과. `Retry-After: 5` |

- 413·415는 요청 본문이 아니라 **검증한 객체**에 대한 판정이다(이 API에는 업로드 본문이 없다). 3절 표의 T11 행이 이것이다
- `cancel`의 객체 목록·삭제 실패나 남은 객체는 503이 아니라 200 + `objects_deleted: false`다(취소는 DB 기준으로 끝났고 다시 cancel하면 다시 지운다). Storage 설정 없음은 503(OpenAPI에 선언)

### 5.5.4 저장소

- 버킷 `collection-images`: **migration으로 만든다**. `public = false`, `file_size_limit = 15728640`, `allowed_mime_types = {image/jpeg, image/png, image/webp, image/heic, image/heif}`. 이미 있으면 같은 migration이 이 값으로 맞춘다(공개 버킷으로 남지 않게)
- Storage 호출: httpx2 2.18.1(런타임 의존성, 버전 고정), 시간 제한 연결 3초·읽기 20초·쓰기 20초·풀 대기 3초. 인증은 `apikey` 헤더(서버 비밀 키)만. Storage는 실패를 HTTP 400 + 본문 `statusCode`로 답한다: 객체 없음 `"404"`, 이미 있음 `"409"`(storage-api v1.106.5 확인). 응답 헤더·오류 본문 읽기·스트림과 클라이언트는 한 소유 범위에서 닫고, 오류 본문을 읽다 끊겨도 503이 된다. 바이트 응답은 정상 끝·클라이언트 끊김·Storage 중간 끊김 모두에서 Storage 응답을 닫는다(`ObjectResponse`, 테스트 `tests/test_collection_storage_stream.py`, 리뷰 1차 S2-2)
- HEIC 디코더 라이선스: pillow-heif **바이너리 휠은 GPLv2**(HEVC 인코더 x265 번들, 우리는 디코드만 씀). 2026-12-14 사용자가 위험 수용: 서버 내부 실행만. 앱·컨테이너 이미지를 외부에 배포하게 되면 다시 검토
- DB 연결: 수집 경로는 요청 단위 트랜잭션 대신 autocommit 연결(`AutocommitDB`)을 쓰고 쓰기마다 짧은 트랜잭션을 연다. 내려받기·디코드 동안 DB 트랜잭션·잠금을 잡지 않고, "DB 커밋 → 객체 삭제" 순서(5.5.5)를 지키기 위해서다
- 접근: `storage.objects`에 이 버킷을 허용하는 정책을 두지 않는다 → `anon`·`authenticated`(publishable key, 로그인 사용자 토큰)는 읽기·쓰기·목록·서명 발급이 모두 막힌다. API만 서버 전용 `SUPABASE_SECRET_KEY`로 Storage REST를 부른다(웹·`NEXT_PUBLIC_*`에 비밀 값 없음). 브라우저가 쓰는 것은 API가 발급한 서명 업로드 URL뿐이다
- 경로(claude-main 초안 `originals/{collection_id}/{image_id}`에 시도 id를 더함, 5.5.1 "서명 URL". DB CHECK `collection_images_original_path_format`·`_display_path_format`이 같은 모양을 강제)
  - 원본 `originals/{collection_id}/{image_id}/{upload_id}`(확장자 없음)
  - 보기용 `display/{collection_id}/{image_id}/{upload_id}.jpg`
  - 영수증 가린 본 `redacted/{collection_id}/{image_id}/{redaction_id}.jpg`(T12, 5.6)
- 로그·경로·메타데이터에 원래 파일 이름, 서명 토큰, 이미지 내용을 남기지 않는다. 로그에는 수집·이미지 id, 판정 type, 바이트 수만

### 5.5.5 Storage와 DB의 일관성

Storage와 DB는 한 트랜잭션이 아니다. 실패 순서별로 남는 것과 치우는 쪽:

| 단계 | 실패 지점 | 남는 것 | 처리 |
|---|---|---|---|
| 생성 | DB 커밋 뒤 서명 발급 실패 | 수집 `UPLOADING` + 슬롯 `PENDING`, 객체 없음 | 503. 같은 키로 다시 생성(200 + 새 URL)하거나 upload-url·cancel. 방치되면 T14 |
| 업로드 | `PUT` 성공, verify를 부르지 않음 | 객체 + 슬롯 `PENDING` | 나중에 verify. 방치되면 T14 |
| verify 거부 | DB(`upload_id` 교체) 커밋 → 옛 객체 삭제 실패 | 옛 경로 고아 객체 | 응답은 거부 4xx 그대로. 고아는 T14. DB 커밋이 실패하면 객체를 지우지 않는다(다시 verify하면 같은 거부) |
| verify 성공 | 파생본 저장 뒤 DB 갱신 실패 | `display/…/{upload_id}.jpg` + 슬롯 `PENDING` | 503. 다시 verify하면 같은 경로에 덮어쓴다(쌓이지 않음) |
| verify vs cancel | 파생본 저장 뒤 수집이 취소됨 | 취소된 수집의 파생본 | 409 `not_uploading`, 그 자리에서 지운다. 삭제 실패면 cancel 재시도나 T14 |
| verify vs 거부·replace | 같은 슬롯의 다른 verify가 거부해 `upload_id`를 바꿈(3자 경합), 또는 replace | 옛 `upload_id`의 파생본 | 409(`last_rejection` 또는 `attempt_mismatch`), 그 자리에서 지운다. 삭제 실패면 cancel(prefix 전체) 또는 T14 규칙 (2) |
| verify vs verify·finalize | 같은 시도를 다른 verify가 먼저 통과(확정까지) | 없음(같은 경로의 같은 파생본) | 둘 다 200. 지우지 않는다 |
| replace | DB(`upload_id` 교체) 커밋 → 옛 원본 삭제 실패 | 옛 경로 고아 원본 | 200 새 URL. 취소하면 cancel이 prefix 목록으로 찾아 지운다(`objects_deleted`는 다 지웠을 때만 true). 확정되면 T14 규칙 (2) |
| replace vs replace | 같은 시도를 두 요청이 바꾸려 함 | 없음 | 슬롯 잠금으로 하나만 성공. 진 쪽은 409 `attempt_mismatch`(URL·새 시도 값 없음) |
| replace vs cancel | 취소가 먼저 커밋 | 없음 | replace 409 `not_uploading`, 경로 그대로, URL 없음. replace가 먼저면 cancel이 새 시도까지 지운다 |
| upload-url(replace 없이) vs cancel | 서명 발급 직후 취소 | 그 URL로 올린 고아 원본 | 다시 cancel하면 지운다. 아니면 T14 규칙 (3) |
| cancel | DB 커밋 뒤 객체 삭제 일부 실패 | 취소된 수집의 객체 | 200. cancel 다시 부르면 다시 지운다. 아니면 T14 |
| 옛 토큰 | 거부·교체된 경로에 2시간 안에 다시 업로드 | 고아 객체 | T14 |

- **T14가 넘겨받는 정리 규칙**(claude-main 확인, TASKS 넘김용): (1) `UPLOADING`으로 24시간 넘게 남은 수집은 만료 처리하고 객체를 지운다. (2) 버킷 객체 중 DB의 현재 경로(취소되지 않은 이미지의 `original_path`·`display_path`)가 아닌 것은 만든 지 24시간(서명 수명 2시간 + 여유)이 지나면 지운다. (3) 취소된 수집의 객체는 모두 지운다. 목록 조회는 Storage list API(prefix 단위)
- 동시 verify 두 개(같은 이미지)는 같은 바이트를 보고 같은 결과를 낸다. 슬롯 잠금(위 8)으로 한쪽만 바꾸고 다른 쪽은 잠금 안에서 `VERIFIED`를 보고 200(테스트 `test_late_verify_after_finalize_keeps_display`)

### 5.5.6 보관(판단 열과 규칙만 — 실행은 T14)

| 시점 | 원본 | 보기용 파생본 | DB 행 |
|---|---|---|---|
| 검수 완료·수집 반려(`review_completed_at`, 5.13.5) | 보관 | 보관 | 유지 |
| `originals_delete_after`(= 검수 완료 + 30일) 이후 | 삭제 | 삭제(가리지 않은 내용의 사본이므로 원본과 같이) | 유지(sha256 중복 판정 계속) |
| 영수증 | 위와 같음 | 위와 같음 | T12 가린 본만 남는다 |
| 취소 | 즉시 삭제(cancel) | 즉시 삭제 | 유지(중복 판정에서 빠짐) |

- 30일은 `review_completed_at`에서 30 × 24시간(시각 연산, KST 날짜 아님). 사용자 결정(검수 끝난 뒤 30일, 그 뒤 영수증은 가린 본만, 전단지·가격표는 삭제)
- "검수 끝남" = 수집이 `COMPLETED`(모든 품목이 공개 또는 반려) 또는 `REJECTED`(수집 반려)가 된 때. 두 열은 그 전이에서 DB가 함께 쓴다(T17, 5.13.5)
- 삭제 뒤 `content` 요청: 삭제가 확인된 변형은 410, 기한 전 객체 누락은 404(T14b 구현, 5.9.3)

### 5.5.7 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| `UPLOADING` 만료, 고아·취소 객체 청소, 보관 기한 삭제(5.5.5·5.5.6 규칙) | T14b: **처리**(5.9) |
| 수집 상태 확장(`PROCESSING`·`PENDING_REVIEW` 등), `UPLOADED` 이후 취소·반려 | T13: **상태 확장 처리**(5.7). `PENDING_REVIEW` 수집 반려 T16: **처리**(5.12) |
| 영수증 가린 본(`redacted/`) | T12: **처리**(5.6) |
| 수집 ↔ 가격 출처 연결, `review_completed_at` 기록 시점 | T17: **처리**(5.13) |
| 목록용 작은 썸네일 — 만들지 않음(claude-main 확인). 필요하면 `variant=thumbnail` 추가 | T16 UI가 필요할 때 |
| 배포 메모리·요청 시간에 맞춘 픽셀 상한·동시성 재조정(입력값: 5.5.1 디코드 메모리 실측) | R01 |
| HEIC 디코드를 자원 제한된 별도 프로세스로 격리(심층 방어, 리뷰 1차 S1-1 선택지 b) | R01 보안 강화 후보 |
| 호스팅 Storage에서 서명 토큰 범위·upsert 금지·경로 고정 재확인, `httpx2` 로거 WARNING | R01 |

## 5.6 영수증 가리기 (T12, 2026-12-19 사용자 결정 + claude-main 기술 결정·확인)

> 상태: 확정·구현(2026-12-20). 1단계 초안 제안 1~7을 claude-main이 모두 채택했다(정확한 유리수 반올림·1e-9 여유, 상자 0개도 가린 본, 허용 메타데이터 정의, 호출자가 허용 상태를 넘기는 차단 함수, DELETE base 필수, type 이름, DB 상자 모양 CHECK). 결정 A: `display_sha256` 넣지 않음(5.6.5 남은 위험). 결정 B: 가린 본 4:4:4, 허용 오차 실측값(5.6.7). 리뷰 1차(2026-12-20, codex 반영 보류 S1 2건 + S2 3건, claude-review S3 4건) 반영: 가린 본·전송 바이트에 원본 ICC 없음, 커밋 결과 불명 시 객체 보존, JPEG 구조 검사 강화·실제 디코드, 좌표 십진 비교·DB strict 타입, 경합 보장 범위 정정·`allowed_statuses` 필수. 구현 `app/modules/collection/redaction.py`·`ai_input.py`·`service.py`, 테스트 `tests/test_collection_redaction.py`·`tests/db/test_redaction_api.py`. 사용자 결정(2026-12-19): (1) 관리자가 검수 화면에서 **직접 상자를 그려** 가린다. 서버 OCR·OpenAI로 찾지 않는다. (2) 가릴 것: 카드번호(일부 가려져 있어도)·승인번호·할부·회원/포인트 번호와 잔액·구매자 이름/전화·영수증 바코드/거래번호. 남길 것: 마트 이름·사업자번호·주소·전화, 구매 일시, 품목, 가격. (3) **영수증은 가림 완료 전에는 AI로 보내지 못한다(필수)**. 전단지·가격표는 같은 도구로 선택 적용. 근거: PLAN "마스킹은 외부 전송 전 검증, 불확실하면 전송 보류", BR-017, 5.5.4·5.5.6·5.5.7. 이 절의 엔드포인트는 외부 AI를 부르지 않는다.

공통은 5.5와 같다: **관리자 전용**(`admin_api`), `Cache-Control: no-store`, autocommit + 쓰기마다 짧은 트랜잭션, 40001·40P01 → 409 `["body"]` type `retry`. 작성자는 로그인한 관리자.

### 5.6.1 흐름

1. 수집이 `UPLOADED`(모든 이미지 `VERIFIED`)가 되면 관리자가 보기용 파생본(`display`) 위에 상자를 그린다
2. `PUT .../redaction` → API가 display를 내려받아 상자를 **불투명 검정**으로 채운 새 JPEG(**가린 본**)를 `redacted/`에 저장하고 DB가 그것을 가리킨다
3. 외부 전송(T13)은 `load_ai_inputs`(5.6.5)로만 이미지를 얻는다. 영수증은 가린 본이 없으면 거기서 막힌다

- 가린 본은 **display에서 만든다**(원본이 아니다). 그래서 좌표 기준도 display, 가린 본 크기 = display 크기(긴 변 최대 4096px, 회전 적용 후)
- 상자 0개 + `no_pii_confirmed: true`("개인정보 없음 확인")도 가린 본을 만든다(display를 다시 인코드한 사본). 외부 전송 경로가 늘 `redacted/` 한 곳만 읽게 하기 위해서다(5.6.5)

### 5.6.2 엔드포인트

| 요청 | 본문·조건 | 성공 |
|---|---|---|
| `PUT /admin/collections/{id}/images/{image_id}/redaction` | `{boxes, no_pii_confirmed, base_redaction_id}` (아래, strict·`extra="forbid"`) | 200 이미지 항목(5.6.3) |
| `DELETE /admin/collections/{id}/images/{image_id}/redaction?base_redaction_id=…` | 쿼리 `base_redaction_id` **필수**(uuid) | 200 이미지 항목(`redaction: null`). 영수증은 다시 AI 차단 상태 |
| `GET /admin/collections/{id}/images/{image_id}/content?variant=redacted` | 5.5.2 `content`에 값 추가 | 200 `image/jpeg` inline, 5.5 "바이트 응답" 헤더 그대로. 가린 본이 없으면 409 `not_redacted` |

**PUT 본문**
- `boxes`: 0~50개, 각 `{x, y, width, height}` 실수(모르는 키는 422). **display(회전 적용) 기준 0~1 정규화 좌표**(왼쪽 위가 원점, `x`·`width`는 폭 대비, `y`·`height`는 높이 대비). 0 ≤ `x`·`y` < 1, `width`·`height` > 0, `x+width` ≤ 1, `y+height` ≤ 1. 부동소수 오차를 위해 합이 1을 **1e-9 넘는 것까지**(≤ 1.000000001) 받고 이미지 경계로 자른다. 합은 저장되는 JSON의 십진 표현(`repr`)을 정확한 유리수(`Fraction`)로 더해 비교한다 — DB CHECK(numeric 정확한 합)와 같은 값이다. double 합은 `0.5 + 0.5000000010000001`(리뷰 1차 S2-3), Decimal 합은 기본 28자리 반올림 때문에 `1e-30 + 1.000000001`(재리뷰 1 S2-3)에서 API는 받고 DB는 거부(500)하는 경계가 생겼다. NaN·Infinity·문자열·불리언(`"0.5"`·`true`)은 422(strict)
- `no_pii_confirmed`: bool, 기본 false(`StrictBool`). 빠뜨려도 기본값으로 아래 규칙을 검사한다(구현 중 발견: pydantic은 기본값에 검사기를 돌리지 않아 `validate_default`를 켬)
  - 상자 0개인데 false → 422 `no_pii_not_confirmed` `["body","no_pii_confirmed"]`(영수증을 실수로 "가림 없이 통과"시키지 못하게)
  - 상자가 있는데 true → 422 `no_pii_with_boxes` `["body","no_pii_confirmed"]`(모순)
- `base_redaction_id`: uuid 또는 null. **화면이 알고 있는 현재 가린 본 id**(없으면 null). 잠금 안에서 현재 값과 다르면 409 `redaction_mismatch`(5.5의 `attempt_mismatch`와 같은 교훈: 다른 화면·탭의 결과를 덮어쓰지 않는다. 자동 재시도 금지 — 웹은 이미지를 다시 읽어 사용자에게 보여 준다). 같은 요청을 응답 유실로 다시 보내도(앞선 것이 커밋됨) 이 409가 된다: 다시 읽으면 내 결과가 이미 있다
- 필수 조건: 수집 `UPLOADED`, 이미지 `VERIFIED`·미해제. 아니면 409 `not_redactable`(`["path","id"]`). 취소·`UPLOADING` 수집, 없는 id는 5.5와 같은 404·409

**PUT 처리 순서**(Storage와 DB는 한 트랜잭션이 아니다 — 5.6.4)
1. (autocommit) 수집·이미지 읽기, `UPLOADED`·`VERIFIED`·미해제·`base_redaction_id` 확인. 다르면 내려받지 않고 바로 409
2. verify와 **같은 세마포어**(디코드 1개, 대기 10초)를 얻는다. 못 얻으면 503 `VERIFY_BUSY` + `Retry-After: 5`(의미를 "이미지 처리 차례 대기 초과"로 넓혀 문서화. 새 코드는 만들지 않는다)
3. display를 내려받아 디코드(JPEG, 15MiB 상한은 파생본에도 적용, 헤더 픽셀 수 먼저 확인)
4. 상자마다 **바깥쪽 반올림**한 픽셀 사각형을 만든다: `x0 = floor(x·W)`, `y0 = floor(y·H)`, `x1 = ceil((x+width)·W)`, `y1 = ceil((y+height)·H)`, 이미지 경계로 자름. 계산은 **정확한 유리수**(`Fraction`)로 한다 — 부동소수 오차로 덮는 범위가 줄어드는 일이 없게. 상자끼리 겹쳐도 된다
5. display에 원본 유래 RGB ICC 프로필이 있으면 픽셀을 sRGB로 색 변환한다(프로필을 읽지 못하면 픽셀 그대로 — 색만 달라진다). 사각형을 불투명 검정 `(0,0,0)`으로 채운다 → RGB JPEG 품질 85, **4:4:4**(크로마 서브샘플링 없음, 결정 B), **ICC 프로필을 넣지 않는다**(원본 ICC 안의 임의 바이트가 가린 본에 남지 않게, 리뷰 1차 S1-1). EXIF·XMP·GPS·COM 등 메타데이터 없음 → sha256
6. `redacted/{collection_id}/{image_id}/{redaction_id}.jpg`에 **upsert 없이** 저장(`redaction_id`는 서버가 새로 만든 uuid → 경로가 매번 새롭다)
7. (트랜잭션) 수집 `FOR SHARE` → 이미지 `FOR UPDATE`, **잠금 안에서** `UPLOADED`·`VERIFIED`·미해제·`base_redaction_id` = 현재 값을 다시 확인하고 DB를 갱신한다(경로·상자·`no_pii`·sha256·시각·작성자). 하나라도 다르면 방금 올린 객체를 지우고 409. 진 쪽 동시 PUT도 이 경로로 객체가 남지 않는다. **트랜잭션 본문 안에서 난 예외**(COMMIT을 보내기 전 — 확정 롤백)도 새 객체를 지운다. **본문이 끝난 뒤의 예외**(COMMIT 중 연결 끊김 등 — 커밋 여부 불명)는 새 객체를 **지우지 않는다**: 서버가 커밋했다면 DB가 그 경로를 가리킨다. 커밋되지 않았다면 고아로 남아 T14 규칙 (2)가 지운다(리뷰 1차 S1-2). 응답은 503
8. 커밋이 확인된 뒤에만 **옛 가린 본을 지운다**(실패하면 고아 — T14 규칙, 5.6.6)

- 검은 칠은 JPEG 인코드 **전에** 한다. 그래서 상자 안의 원래 픽셀은 가린 본 어디에도 남지 않는다. JPEG 압축은 상자 가장자리에서 이웃 블록의 색이 번지는 정도의 오차만 만든다(색 번짐은 상자 밖의 내용이라 개인정보가 아니다). 허용 오차는 5.6.7
- **DELETE**: 같은 잠금 안에서 `UPLOADED`·`VERIFIED`·미해제·`base_redaction_id` = 현재 값을 확인하고 DB 열을 비운다. 커밋이 확인된 뒤에만 객체를 지운다(실패하면 고아). COMMIT 결과가 불명이면 지우지 않는다(커밋됐다면 T14 고아, 아니면 DB가 계속 가리킨다). 가린 본이 없는데 호출하면 `base_redaction_id`가 무엇이든 409 `redaction_mismatch`(이미 해제됨 = 화면이 낡음). `not_redactable`이 `redaction_mismatch`보다 먼저다

### 5.6.3 응답 추가(기존 필드 불변 — non-breaking)

이미지 항목(5.5 응답 모양의 `images[]`):

```json
{ "id": "…", "position": 1, "status": "VERIFIED", "…": "…",
  "redaction": {
    "id": "…",
    "boxes": [ { "x": 0.12, "y": 0.4, "width": 0.3, "height": 0.05 } ],
    "no_pii_confirmed": false,
    "redacted_at": "…Z",
    "redacted_by_name": "운영자"
  },
  "ai_ready": true }
```

- `redaction`: 가린 본이 없으면 null. `boxes`는 요청한 값 그대로(반올림 전). `redacted_by_name`은 `created_by_name`과 같은 방식
- `ai_ready`(이미지): `RECEIPT` → 가린 본이 있음. 그 밖 → `VERIFIED`(미해제)면 true
- 수집(목록·상세 공통): `redaction_required: bool`(`RECEIPT`이면 true), `ai_ready: bool`(`UPLOADED`이고 이미지가 모두 `ai_ready`)
- `ai_ready`는 **표시용**이다. 외부 전송 허용 여부의 진짜 판정은 5.6.5가 매번 다시 한다

### 5.6.4 오류

| status | `code` | type | loc | 경로 |
|---|---|---|---|---|
| 409 | `CONFLICT` | `redaction_mismatch` | `["body","base_redaction_id"]`(DELETE는 `["query","base_redaction_id"]`) | PUT·DELETE. 자동 재시도 금지 |
| 409 | `CONFLICT` | `not_redactable` | `["path","id"]` | PUT·DELETE(수집이 `UPLOADED`가 아님, 이미지가 해제됨) |
| 409 | `CONFLICT` | `not_redacted` | `["path","image_id"]` | content `variant=redacted`(가린 본 없음) |
| 409 | `CONFLICT` | `retry` | `["body"]` | PUT·DELETE(40001·40P01) |
| 422 | `VALIDATION_ERROR` | `no_pii_not_confirmed` · `no_pii_with_boxes` | `["body","no_pii_confirmed"]` | PUT |
| 422 | `VALIDATION_ERROR` | `box_out_of_bounds` | `["body","boxes",i]` | PUT(`x`·`y`가 [0,1) 밖, `width`·`height` ≤ 0, 합이 1 + 1e-9 초과) |
| 422 | `VALIDATION_ERROR` | pydantic 기본(`too_long`·`list_type`·`float_type`·`bool_type`·`extra_forbidden`·`missing`) | `["body","boxes"]`·`["body","boxes",i,"x"]`·`["body",…]` | PUT(51개 이상, `boxes: null`, 문자열·불리언 좌표, `no_pii_confirmed: null`·문자열, 모르는 필드, `base_redaction_id` 없음). DELETE `base_redaction_id` 없음·uuid 아님 |
| 404 | `NOT_FOUND` | | | 없는 id, 다른 수집의 이미지, content의 취소·객체 없음(5.5와 같음) |
| 503 | `STORAGE_UNAVAILABLE` | | | Storage 호출 실패·설정 없음. **DB는 바뀌지 않았다** |
| 503 | `VERIFY_BUSY` | | | 이미지 처리 차례 대기 10초 초과. `Retry-After: 5` |
| 503 | `DATABASE_UNAVAILABLE` | | | 5절과 같음 |

### 5.6.5 외부 전송 전 확인·차단 — T13이 반드시 이 경로로만 이미지를 얻는다

`app/modules/collection/ai_input.py`: `load_ai_inputs(conn, storage, collection_id, allowed_statuses) -> list[AiImage]`, `AiImage(image_id, position, jpeg_bytes)`. `allowed_statuses`는 **필수 인자**(기본값 없음 — 전송용 호출이 실수로 `UPLOADED`를 쓰지 않게, 리뷰 1차 S2-1). 차단은 `AiInputBlocked(reason, collection_id, image_id)` — `reason`: `collection_not_found`·`collection_not_ready`·`image_not_ready`·`redaction_required`·`unexpected_path`·`storage_unavailable`·`object_missing`·`hash_mismatch`·`not_jpeg`·`metadata_present`·`undecodable`·`decoder_busy`·`changed_during_load`·`too_large`. 행 값이 예상 타입이 아니면 단정(`assert`) 대신 `image_not_ready`로 막는다. **AI(T13)와 외부 호출은 이 함수가 돌려준 바이트만 쓴다.** 원본·display를 직접 읽어 보내는 경로를 다른 곳에 만들지 않는다(리뷰가 확인할 항목).

- **fail-closed**: 어느 한 단계라도 실패·불확실하면 `AiInputBlocked`(사유 열거형 `reason`)를 던지고 **한 장도 돌려주지 않는다**(수집 전체 차단). 다른 변형으로 **대체하지 않는다**(가린 본이 없다고 display·원본을 주지 않는다)
- 순서
  1. 수집 상태가 호출자가 넘긴 허용 집합이 아니면 `collection_not_ready`. 전송용(T13)은 가린 본 변경을 DB가 거부하는 처리 중 상태만 넘긴다
  2. 이미지마다(position 순): `RECEIPT` → DB의 가린 본 열이 모두 있어야 한다(없으면 `redaction_required`). 그 밖 → 가린 본이 있으면 그것, 없으면 display(`VERIFIED`·미해제여야 함 — 아니면 `image_not_ready`)
  3. **경로 접두사 단정**: 읽을 경로는 `redacted/{collection_id}/…` 또는 `display/{collection_id}/…`이고 DB가 가리키는 값과 같아야 한다. `originals/`는 어떤 경우에도 읽지 않는다(`unexpected_path`)
  4. Storage에서 내려받는다(5.5.4와 같은 한도·시간). 실패·객체 없음 → `storage_unavailable`·`object_missing`
  5. **가린 본**은 sha256을 다시 계산해 DB `redaction_sha256`과 같아야 한다(`hash_mismatch` — 객체가 바뀐 경우)
  6. **모든 바이트(가린 본·display)** 의 구조를 서버 인코더(Pillow)가 쓰는 모양으로만 허용한다(`redaction.parse_jpeg`, 리뷰 1차 S2-2·S3-1 — 마커 이름만이 아니라 내용·길이까지):
     - SOI로 시작, EOI로 끝(뒤 바이트 없음). SOF0~2는 정확히 한 번·SOS 앞·8비트·크기 > 0·성분 1/3·길이 일치. SOS는 SOF 뒤·길이 일치·성분이 SOF에 있음. 스캔 사이에는 DHT·DQT·DRI·SOS만
     - **영상 데이터가 있어야 한다**(재리뷰 1 S2-2): 스캔마다 채움 `FF`·RST를 뺀 실제 엔트로피 바이트(`FF 00`은 1바이트)가 1개 이상, 모든 성분이 스캔되어야 하고, 전체 엔트로피 비트 ≥ 블록 수 × (순차 2 / progressive 1). 허프만 부호가 1비트 이상이라 순차는 블록마다 DC·EOB 두 부호, progressive는 DC 첫 스캔 한 부호가 최소다. 단색 영상이 이 하한에 딱 맞는다(테스트로 확인). Pillow는 채움·RST뿐인 스캔도 회색 영상으로 복구해 크기 대조를 통과시키므로 디코드만으로는 못 잡는다
     - DQT·DHT: 표 길이의 합 = 세그먼트 길이. DRI 길이 4
     - APP0: 첫 SOF 앞 한 번, JFIF **정확히 16바이트(썸네일 0×0)**. APP2: ICC 조각 순번 1..n이 한 번씩, 이어 붙인 크기 = 프로필 선언 크기, 서명 `acsp`
     - 그 밖의 APPn(EXIF·XMP·IPTC·APP14 등)·COM → `metadata_present`. 나머지 어긋남 → `not_jpeg`
  7. 통과한 바이트에서 **ICC(APP2)를 무손실로 뺀다**(영상 데이터는 그대로). T11 display에 남은 원본 유래 ICC가 외부로 나가지 않는다(리뷰 1차 S1-1. 가린 본에는 처음부터 ICC가 없다). 디코드 전에 SOF 크기의 긴 변이 display 상한 **4096**(5.5.2 verify 7단계)을 넘으면 `too_large`로 막는다 — 관문 입력은 모두 display에서 나오므로 그보다 크면 서버 사본이 아니고, 디코드 메모리도 묶인다(5.5.1의 50,000,000은 원본 기준이라 더 느슨해 쓰지 않음). 뺀 바이트를 **실제로 끝까지 디코드**해 크기가 SOF와 같아야 한다(`undecodable`, 디코드 차례 대기 초과 `decoder_busy`). Pillow `LOAD_TRUNCATED_IMAGES`가 켜져 있으면 디코드 결과를 믿지 않는다(`undecodable`)
  8. 모두 내려받은 뒤 이미지 행을 다시 읽어 계획(상태·해제·가린 본 id·해시·경로)과 같은지 본다. 다르면 `changed_during_load`
- 돌려주는 바이트 = 7의 결과(ICC 없음). 가린 본의 해시 대조(5)는 빼기 전 저장 바이트로 한다
- 로그에는 수집·이미지 id와 `reason`만. 바이트·경로·상자 좌표·토큰은 남기지 않는다
- T13이 `AiInputBlocked`를 잡아 수집 상태·사유로 남긴다. 사유는 사용자에게 보이는 문장이 아니라 열거 값이다
- **경합의 보장 범위(리뷰 1차 S2-1 정정)**: `UPLOADED` 상태에서 부르면 교체(PUT)·해제(DELETE)와 경합할 때 **옛 가린 본을 돌려줄 수 있다**. 8의 재확인은 "내려받는 사이 커밋된 변경"만 잡고, 재확인 직후의 변경이나 옛 객체가 아직 남은 경우는 막지 못한다. 막는 것은 호출 순서다: **T13은 가린 본 변경을 DB 트리거가 거부하는 처리 중 상태로 전이를 커밋한 뒤에만** 이 함수를 부른다(5.6.6·5.6.8)
- **남은 위험(결정 A)**: display 경로(가린 본이 없는 전단지·가격표)는 **해시 대조가 없다**. DB에 display 해시가 없어서다(T11). display는 서버가 만든 사본이고 접근은 서버 비밀 키뿐이라 6단계 구조 확인만 한다. 누군가 비밀 키로 display 객체를 메타데이터 없는 다른 JPEG로 바꾸면 그 바이트가 나간다. 필요해지면 `display_sha256` 열 + verify 기록을 추가한다
  - 같은 위험의 다른 모양(재리뷰 1 claude-review 참고): 마지막 스캔 데이터와 EOI 사이에 `FF`가 없는 바이트를 덧붙이면 구조 검사·디코드를 모두 통과하고(libjpeg는 경고만 내고 Pillow는 경고를 드러내지 않음) 그 바이트가 display 경로 반환본에 남는다. 가린 본은 해시 대조로 막힌다. 막으려면 허프만 전체 복호로 데이터 끝을 정확히 찾아야 해서(자체 복호기 = 새 결함 면적) T12에서는 두지 않는다. 닫는 방법은 결정 A와 같다(`display_sha256`)

### 5.6.6 Storage·DB 일관성, 보관

| 단계 | 실패 지점 | 남는 것 | 처리 |
|---|---|---|---|
| PUT | 객체 저장 뒤 DB 갱신 실패(503) | `redacted/…/{새 id}.jpg` 고아 | 응답 503. 다시 PUT하면 새 id. 고아는 T14 규칙 (2) |
| PUT vs PUT | 둘 다 같은 base | 진 쪽 객체 | 진 쪽이 잠금 안에서 불일치를 보고 **자기 객체를 지운다**, 409. 지우기 실패 시 T14 |
| PUT/DELETE | DB 커밋 뒤 옛 객체 삭제 실패 | 옛 가린 본 고아 | 응답은 성공(200). T14 규칙 (2) |
| PUT vs verify·cancel | 수집이 `UPLOADED`가 아니게 됨 | 없음(잠금 안에서 거부) | 409 `not_redactable`, 방금 올린 객체 삭제 |
| PUT | COMMIT 중 연결 끊김(커밋 여부 불명) | 커밋됐으면 없음(DB가 새 경로를 가리킴, 옛 가린 본은 고아), 아니면 새 객체 고아 | 응답 503. 새 객체를 지우지 않는다. 고아는 T14 규칙 (2) |
| DELETE | COMMIT 중 연결 끊김 | 커밋됐으면 옛 객체 고아, 아니면 없음 | 응답 503. 객체를 지우지 않는다 |

- 가린 본 열은 **이미지 `VERIFIED`·미해제이고 수집이 `UPLOADED`일 때만** 바뀐다(DB 트리거, schema 5.2). T13이 상태를 넓힐 때 이 트리거의 허용 상태를 같이 정한다(처리 시작 뒤에는 변경 불가)
- **T14로 넘김**(TASKS·5.5.7에 기록): (1) 영수증 가린 본은 `originals_delete_after`(30일) 뒤에도 **남긴다**. 전단지·가격표 가린 본은 원본·display와 함께 삭제한다. (2) 고아 규칙에 `redacted/` 접두사를 포함한다(현재 경로 = `redaction_path`). (3) 수집 취소 때 객체 prefix 삭제 목록에 `redacted/{id}`를 포함한다. (4) 가린 본 없이 끝난 영수증은 30일 뒤 **아무 이미지도 남지 않는다**(의도)

### 5.6.7 검증 항목(테스트가 확인할 것)

- **픽셀**: 가린 본을 디코드해 상자 영역(바깥쪽 반올림한 사각형 전체)의 최대 채널 값 **≤ 48**, 가장자리에서 8px 안쪽 **≤ 4**(2026-12-20 실측: 잡음 최악 입력 200회에서 전체 최대 29, 8px 안쪽 0. 품질 85·4:4:4). 경계·1픽셀 상자·이미지 가장자리·겹치는 상자, 상자 밖은 display와 거의 같음(과가림 방지), 바깥쪽 반올림(소수 좌표가 픽셀 중간일 때 덮는 범위가 정확히 `floor`·`ceil`)
- **메타데이터**: 가린 본에 EXIF·GPS·XMP 없음(원본에 GPS가 있어도). ICC만 허용
- **회전**: EXIF orientation이 있는 원본에서도 display 기준 좌표로 맞는 위치가 가려진다
- **동시성**: 같은 base로 PUT 두 개 → 하나만 성공, 진 쪽 409·객체 남지 않음. PUT vs DELETE, PUT vs 다른 PUT 결과 덮어쓰기 금지(`redaction_mismatch`)
- **차단(`load_ai_inputs`)**: 영수증 미가림, `no_pii` 가린 본은 통과, 해시 불일치, 메타데이터 섞임(EXIF·COM·EOI 뒤 바이트), Storage 실패·객체 없음, **원본 미반환**(Storage 호출 경로를 기록해 `originals/`가 한 번도 읽히지 않음), 전단지는 display, 가린 본 우선, 한 장이라도 차단이면 전체 차단
- 권한·카탈로그(`test_privileges.py`·`test_contract.py`·`test_migration_chain.py` T04→…→T11→T12)

### 5.6.8 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| `load_ai_inputs`를 쓰는 AI 추출. **처리 중 전이 뒤에** `load_ai_inputs`를 부르고(`allowed_statuses`에 그 상태), 가린 본 트리거(`collection_images_status_rules`)의 허용 상태를 함께 정한다(처리 시작 뒤 변경 불가) | T13: **처리**(5.7.1, schema 5.3 `FOR SHARE`) |
| `redacted/` 고아 정리, 보관(영수증만 가린 본 유지), 취소 prefix | T14b: **처리**(5.9) |
| display 해시(`display_sha256`) — 넣지 않음(결정 A, 남은 위험 5.6.5). 필요해지면 추가 | — |
| 가린 본 미리보기·상자 편집 화면 | 웹(claude-1, `feat/T12-web`) |

## 5.7 AI 추출 (T13, 2026-12-21 사용자 결정 + claude-main 확정)

> 상태: 구현(2026-12-21, claude-2). CI api-db 통과(run 50712887729), 듀얼 리뷰 1차 수정 중. 사용자 결정(2026-12-21): 모델 선택 기준(기본 = 이미지 입력·Structured Outputs 지원 최저가 계열, 대체 = 한 단계 위·구조 검증 실패 때만, 구체 모델명은 공식 Models 페이지·실제 호출로 확인 후 `.env.example`에 — **아직 미확정**), 추출 항목(아래 5.7.3), 가린 영수증·전단지·가격표 이미지의 OpenAI API 전송 위험 수용. claude-main 확정: 대체 모델은 구조 오류일 때만 최대 1회(총 2회), 빈 품목은 `FAILED no_items`, 근거 이미지 번호 누락·범위 밖은 구조 오류, BULK 묶음 수량 포함, 모델 출력 금액은 JSON 정수·API에서만 숫자 문자열, 실제 OpenAI는 명시 설정(`AI_PROVIDER=openai`)일 때만, 기본은 꺼짐(`disabled`, 보완 요청 1 — 운영에서 Mock 후보가 생기지 않게), 결과는 공개 입력용 `PriceBody`가 아니라 별도 후보 모델. 테스트 전략 [codex-main](../../.codex-out/T13-test-plan.md). 구현 `app/modules/extraction/`, migration `20261221090000_t13_extraction.sql`, 테스트 `tests/test_extraction_output.py`·`test_extraction_provider.py`·`tests/db/test_extraction_api.py`

공통: **관리자 전용**(`admin_api`, `Cache-Control: no-store`), autocommit + 쓰기마다 짧은 트랜잭션, 40001·40P01 → 409 `["body"]` type `retry`(5.5와 같음). 외부 호출은 HTTP 요청 안에서 동기로 한다(PLAN "초기 HTTP 요청 시간 내 실행"). 작업 잠금·만료·재시도·비용 예약은 **T14**다.

### 5.7.1 상태와 호출 순서

수집 상태: `UPLOADED → PROCESSING → PENDING_REVIEW | FAILED`. `PENDING_REVIEW` 뒤의 검수·수집 반려(`REJECTED`)는 T16 5.12절, 공개·검수 완료(`COMPLETED`)는 T17 5.13절. `FAILED`의 재시도·되돌리기·`PROCESSING` 만료는 **T14a 5.8절**이 더했고, 시작 처리 순서도 5.8.2가 대체한다(시도 식별자·비용 예약·외부 호출 중 연결 반납). DB 트리거가 허용 전이를 강제한다(schema 5.3·5.4).

`POST /admin/collections/{id}/extraction` 처리 순서(T12 넘김 5.6.5·5.6.8):
1. (autocommit) 수집이 없으면 404. `UPLOADED`가 아니면 409 `not_extractable`. 표시용 `ai_ready`(5.6.3)가 false면 409 `not_ai_ready` — 가림 안 된 영수증을 상태를 바꾸지 않고 돌려보낸다(`FAILED`가 T13에서 끝이라 고칠 수 없게 되는 것을 막는다). 진짜 판정은 3의 관문이 다시 한다
2. (트랜잭션) `update … set status = 'PROCESSING' where id = … and status = 'UPLOADED'` **조건부 전이를 커밋**한다. 0행이면(동시 시작·재전달에서 짐) 409 `not_extractable`이고 관문·외부 호출을 하지 않는다. 커밋 결과가 불명이면(연결 끊김) 503 `DATABASE_UNAVAILABLE`이고 외부 호출을 하지 않는다(커밋됐다면 `PROCESSING`으로 남는다 → T14 만료)
3. 커밋 뒤 `load_ai_inputs(conn, storage, id, allowed_statuses={"PROCESSING"})`(5.6.5). 이때부터 가린 본은 DB가 바꾸지 못한다(schema 5.3 트리거). 차단(`AiInputBlocked`)이면 외부 호출 0회, `FAILED` + `failure_reason` = 차단 사유(5.6.5 열거 값 그대로), `extraction_model` null
4. 기본 모델 1회. 응답이 **구조 오류**(5.7.3)일 때만 대체 모델 1회(설정돼 있고 기본과 다를 때). 대체 결과가 맞으면 그것을 채택. 장애·거부·불완전·빈 응답은 대체 모델로 넘기지 않는다. 호출은 최대 2회, 순환 없음
5. (트랜잭션) 성공(품목 1개 이상)이면 수집을 `FOR UPDATE`로 잠가 아직 `PROCESSING`인지 보고 후보를 모두 넣은 뒤 `PENDING_REVIEW`. 빈 품목이면 `FAILED no_items`. 저장이 실패하면 후보는 롤백되고 `FAILED save_failed`를 따로 기록한다
6. `FAILED`·`PENDING_REVIEW`로 바꿀 때 이미 `PROCESSING`이 아니면(T14 만료 등이 먼저 바꿈) **덮어쓰지 않고** 수집 id·사유만 로그에 남긴다

- 응답은 실패도 200 + 추출 상태(5.7.5)다. 실패는 요청 오류가 아니라 기록된 결과다
- 2 뒤에 예상하지 못한 예외(프로그램 오류·관문의 차단 밖 예외·연결 끊김)가 나면 **실패로 기록하지 않고** 그대로 던진다: 응답은 500 `INTERNAL_ERROR`(연결 끊김은 503 `DATABASE_UNAVAILABLE`), 수집은 `PROCESSING`에 남는다. **결과 저장 중 40001·40P01도 공통 규칙(409 `retry`)과 달리 503**이고 `PROCESSING`에 남는다(외부 호출을 이미 했으므로 재시도 요청을 받을 상태가 아니다, T14). 원인이 DB 연결이면 `FAILED`도 쓸 수 없고, 원인을 모르는 채로 사유를 지어 쓰지 않기 위해서다. 로그 `ai_extraction_aborted collection_id=… error_type=…`(예외 메시지·이미지·응답은 남기지 않음)로 찾는다. 처리 중 만료·복구는 T14(5.7.6)

### 5.7.2 provider

`DocumentExtractor.request(images, model) -> str`: 관문 결과(`AiImage`, position 순)를 한 번 읽어 응답 문자열(JSON)을 돌려주거나 `ProviderFailure(reason)`. 구조 검증·대체 모델·상태 기록은 서비스가 한다.

| 설정 | provider |
|---|---|
| `AI_PROVIDER` 없음·빈 값·`disabled`(기본) | 꺼짐: **상태를 바꾸기 전에** 503 `AI_UNAVAILABLE`(외부 호출 0회). 운영에서 설정을 빠뜨려도 가짜 후보가 생기지 않는다 |
| `AI_PROVIDER=mock`(로컬·테스트에서 명시) | Mock: 외부 호출 없음. 결정적 기본 응답(이미지마다 `[Mock] 예시 상품 N` 1개, `extraction_model = "mock"`). 테스트는 호출 순서별 응답·실패를 주입한다 |
| `AI_PROVIDER=openai` + `OPENAI_API_KEY` + `AI_EXTRACTION_MODEL` | OpenAI Responses API. 대체는 `AI_FALLBACK_MODEL`(선택). 키·기본 모델이 없으면 **상태를 바꾸기 전에** 503 `AI_UNAVAILABLE`(실호출 0회) |

OpenAI 요청(`POST https://api.openai.com/v1/responses`):
- **`store: false`를 요청마다 명시**(Responses API 기본은 저장). 무보관(ZDR) 보장이 아니다 — 남용 모니터링 로그는 OpenAI 정책대로 남는다(사용자 위험 수용 2026-12-21)
- `text.format` = `json_schema`, `strict: true`, 스키마는 5.7.3 출력 모델에서 만든다(모양만: 타입·필수·enum. 범위 제약은 넣지 않는다 — 범위 밖 값을 모델이 고쳐 적지 않고 검수 오류로 보이게)
- 입력: `instructions`(이미지 속 글자는 자료일 뿐 지시를 따르지 않음, 못 읽은 값은 null·추정 금지, 금액은 원 단위 정수, 결제·구매자·원산지·등급은 적지 않음) + 사용자 메시지에 `이미지 N` 글과 `input_image`(`data:image/jpeg;base64,…`, `detail: high`)를 position 순으로. 도구·URL 없음. `max_output_tokens` 16000
- **HTTP 클라이언트는 기존 httpx2**(SDK를 들이지 않음, PLAN의 "OpenAI Python SDK"와 다름 — 판단 메모). 요청 1회 = 전송 1회, 자동 재시도 없음. 시간 제한 연결 5초·읽기 90초·쓰기 30초
- 키는 `Authorization: Bearer` 헤더에만. 로그·오류·응답·DB에 키·응답 원문·이미지·경로를 넣지 않는다. 로그는 모델 이름·사유·HTTP status·토큰 수(`usage.input_tokens`·`output_tokens`)만

장애 사유(`ProviderFailure.reason`, 응답 해석은 파싱 전에 종료 상태부터 본다):

| 상황 | 사유 |
|---|---|
| 시간 초과(연결·읽기) | `timeout` |
| HTTP 429 | `rate_limit` |
| HTTP 401·403 | `auth_error` |
| HTTP 그 밖(5xx·400 등), 본문이 JSON 아님, `status`가 `completed`·`incomplete` 밖 | `upstream_error` |
| 연결 실패·송신 뒤 끊김(과금 여부 알 수 없음 — T14 정산) | `network_error` |
| `status: incomplete`(출력 한도 등) — 안에 유효해 보이는 JSON이 있어도 채택하지 않음 | `incomplete` |
| 메시지에 `refusal`이 있음(글이 같이 있어도) | `refusal` |
| `output_text`가 없거나 공백 | `empty_response` |

서비스가 더하는 사유: `invalid_structure`(5.7.3 구조 오류, 대체까지 실패), `no_items`(구조는 맞고 품목 0개), `save_failed`(후보 저장 실패).

### 5.7.3 추출 항목과 구조 오류

출력 JSON(모든 키 필수, 못 읽은 값은 **명시적 null** — 0원·현재 시각·`REGULAR`·임의 수량으로 채우지 않는다, BR-006):

| 위치 | 필드 |
|---|---|
| `document` | `store_name`(마트 이름) · `observed_at`(관측 일시 원문, `YYYY-MM-DDTHH:MM` 또는 `YYYY-MM-DD` — 초·시간대·공백 구분 없음) · `promotion_start`·`promotion_end`(행사 기간 `YYYY-MM-DD`, 마지막 날은 적힌 그대로) |
| `items[]` 상품 | `product_name`(이미지 원문) · `brand` · `quantity`(숫자) · `quantity_unit`(문자열) · `pack_count` · `barcode`(보이는 숫자, 문자열 — 앞자리 0 보존) |
| `items[]` 가격 | `price_type`(5.3 `PriceType` 7종 또는 null) · `sale_price`·`regular_price`(원 단위 JSON 정수) · `buy_count`·`free_count`(MULTIBUY) · `bundle_quantity`(BULK, `Conditions.bundle_quantity`와 같은 의미) · `condition_description` |
| `items[]` 근거 | `evidence_images`(그 품목이 보이는 이미지 position 1개 이상) · `uncertain_fields`(읽었지만 확실하지 않은 필드 이름 목록) |

뽑지 않는 것: 상품 매칭(T15), 원산지·등급, 결제·구매자 정보. 출력 스키마에 그 필드가 없고 허용 밖 키는 구조 오류다.

**구조 오류**(엄격, 강제 변환 없음 — 응답 전체를 버리고 대체 모델 1회): 깨진 JSON, 필수 키 누락(값 null과 다름), 허용 밖 키, 배열 대신 객체, 문자열 숫자(`"4500"`)·불리언 수(`true`)·실수 금액(`4500.0`), 미등록 `price_type`(소문자 포함), 문자열 500자 초과·NUL 포함, 품목 500개 초과, 금액 절댓값 2^53 이상·개수 int32 밖·수량 절댓값 10^12 이상, 수량을 응답 `DecimalStr`(고정 소수 40자)로 돌려줄 수 없음(예 `1e-39` → 41자, `1e-38`은 40자라 통과. 반올림하지 않는다)(저장하거나 돌려줄 수 없는 값만 — 그 밖 범위는 검수 오류), `evidence_images` 빈 배열·0·이미지 수 초과·중복, `uncertain_fields` 모르는 이름·중복. 일부 정상 품목만 먼저 저장하지 않는다.

### 5.7.4 검수 오류(값 보존)

구조가 맞으면 값이 틀려도 **버리지 않고 그대로 저장**하고 저장값에서 매번 계산해 `review_errors: [{field, type}]`로 표시한다(승인 가능한 값으로 바꾸지 않는다). 규칙은 가격 입력(5.3)·상품 규격과 같은 기준이다.

| type | 조건 |
|---|---|
| `missing` | `product_name`(공백뿐이어도)·`price_type`·`sale_price`가 null(판매가 null = 가격 확정 불가). MULTIBUY의 `buy_count`·`free_count`, BULK의 `bundle_quantity`, MEMBER·CARD의 `condition_description`(공백만도) |
| `out_of_range` | 금액이 1~99,999,999 밖(판독한 0·음수 포함). `buy_count`·`free_count` 1~99 밖, `bundle_quantity` 2~99 밖, `quantity` ≤ 0, `pack_count` 1~999 밖 |
| `below_sale` | `regular_price` < `sale_price`(같으면 허용, 판매가가 범위 밖이면 비교하지 않음) |
| `not_allowed` | MULTIBUY 밖의 `buy_count`·`free_count`, BULK 밖의 `bundle_quantity`, REGULAR의 `condition_description` |
| `unknown_unit` | `quantity_unit`이 g·kg·mL·L·ea·bunch·net·pack 밖 |
| `value_error`·`invalid_check_digit`·`restricted_barcode` | 바코드 검사(5.2와 같음) |
| `invalid_format` · `range` | 문서: 날짜 형식 오류 · 행사 종료 < 시작. 형식은 모양(ASCII 숫자, 위 표기 그대로 — `20261221`·`2026-W51-1`·초·`+09:00`·공백·`T10`은 오류)을 먼저 보고 달력 유효성(윤일 포함, `24:00` 불가)을 본다 |

`price_type`이 null이면 유형별 규칙은 보지 않는다. 행사 기간을 모르면 현재 행사로 확정하지 않고 행사(`promotion_id`)를 만들지 않는다(공개 때 관리자가 기간을 확인해 넣는다, 5.13.2).

### 5.7.5 엔드포인트

| 요청 | 성공 | 오류 |
|---|---|---|
| `POST /admin/collections/{id}/extraction` | 200 추출 상태(아래). `PENDING_REVIEW` 또는 `FAILED`(만료·교체된 경우 `PROCESSING`, 5.8) | 404 · 409 `not_extractable`·`not_ai_ready`·`attempts_exhausted`·`budget_exceeded`·`retry` · 503 `AI_UNAVAILABLE`·`STORAGE_UNAVAILABLE`·`DATABASE_UNAVAILABLE` |
| `GET /admin/collections/{id}/extraction` | 200 추출 상태(어느 수집 상태든. `PENDING_REVIEW`·`REJECTED`·`COMPLETED`가 아니면 `items: []`. 검수가 끝난 수집은 읽기용으로 계속 준다, 5.12.2) | 404 |

```json
{ "collection_id": "…", "status": "PENDING_REVIEW", "failure_reason": null,
  "extraction_model": "…", "processing_started_at": "…Z", "processed_at": "…Z",
  "document": { "store_name": "…", "observed_at": "2026-12-21T10:30", "promotion_start": null,
                "promotion_end": null, "review_errors": [] },
  "items": [ { "id": "…", "item_no": 1, "status": "PENDING_REVIEW", "product_name": "…",
               "sale_price": "0", "regular_price": null, "quantity": "120.0", "…": "…",
               "evidence_images": [1], "uncertain_fields": [],
               "review_errors": [ { "field": "sale_price", "type": "out_of_range" } ] } ] }
```

- **조회 일관성**: 후보는 `PENDING_REVIEW` 전이와 같은 트랜잭션에서만 생기고 T13에서 `PENDING_REVIEW`는 끝이므로, 먼저 읽은 상태가 `PENDING_REVIEW`일 때만 후보를 읽는다. 동시에 처리가 끝나도 `PROCESSING` + 완료 후보가 섞여 나오지 않는다
- 금액(`sale_price`·`regular_price`)은 숫자 문자열(1.1절 `Won`), 범위 밖(0·음수)도 그대로. `quantity`는 `DecimalStr`(모델이 준 실수의 십진 표현, 예 `"120.0"`)
- `document`는 `PENDING_REVIEW`·`REJECTED`·`COMPLETED`(5.12.2)일 때만, 그 밖은 null. `failure_reason`은 `FAILED`일 때만
- 수집 목록·상세의 `status`에 `PROCESSING`·`PENDING_REVIEW`·`FAILED`가 추가된다(응답 enum 확장, 7.1절 판정 대상). 목록 `status` 필터도 같다
- 새 5xx 코드 `AI_UNAVAILABLE`(AI 꺼짐·설정 부족, 등록부에 추가)
- 기존 엔드포인트 영향: 가리기 PUT·DELETE는 `PROCESSING` 이후 409 `not_redactable`(5.6.4 그대로, DB 트리거도 거부)

### 5.7.6 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 구체 모델명 확정(공식 Models 페이지·실제 호출)·`.env.example` 기재, 실호출 스모크(합성 가격표 1장, 사용자 승인 뒤) | claude-main 지시 |
| 처리 중 잠금·만료 복구(`PROCESSING` 고착), 재시도 제한·`FAILED` 이후 재시도·되돌리기(관문 차단 사유는 재시도 가능하게 — `ai_ready` 확인과 전이 사이에 가림이 해제되면 `FAILED redaction_required`가 될 수 있다, 리뷰 1차 S3-2), 비용 예약·사용량 기록(`ai_usage_logs`)·송신 뒤 끊김 정산, 지연 응답 무효화 | T14a에서 처리(5.8절) |
| 후보 ↔ 상품 매칭 | T15 |
| 검수 화면·승인·반려 상태(`collection_items.status` 확장), 추출 상태 화면 | T16: **처리**(5.12) |
| 공개(`price_records.collection_item_id` INSERT 권한, 행사 마지막 날 → 다음 날 00:00 KST) | T17: **처리**(5.13) |
| 실제 모델 정확도·지시 저항성·지연·실비 평가 | T20 |

## 5.8 AI 추출 안정화: 재시도·되돌리기·만료·비용 한도 (T14a, 2026-12-21 사용자 결정 + claude-main 확정)

> 상태: 구현(2026-12-22, claude-2). CI api-db 통과(run 50738132022), 듀얼 리뷰 1차 수정 중(재시도 대상 시도 ID, 조회 스냅샷, 대체 송신 승인·만료 직렬화, 미송신 시도 예약 해제 — claude-main 결정). 사용자 결정(2026-12-21): 재시도는 관리자 수동만·수집당 시도 총 3회, `PROCESSING` 10분 초과 → `FAILED expired`, KST 달력 월 `AI_MONTHLY_BUDGET_USD` 예약 → 실제 토큰 정산·초과면 새 추출 거부·관리자 우회 없음. claude-main 확정(TASKS T14, 중간 보고 설계안 승인): 외부 호출까지 간 시도만 셈, 관문 차단은 되돌리기, `auth_error`는 키 지문이 바뀐 때만, 워커 없이 요청에서 조건부 만료, 시도 식별자로 늦은 응답 거부, micro-USD 올림·단가 코드 상수·예산 없으면 503, 귀속 월 = 시도 시작 KST 월, 결과 불명 예약은 사용으로 봄(외부 호출 전 시도는 만료 때 해제, 리뷰 1차), 4xx·5xx 응답(사용량 없음)도 예약액을 사용으로 봄, 외부 호출 중 DB 연결 없음, 만료는 수집 상세 GET에도. 테스트 전략 [codex-main](../../.codex-out/T14-test-plan.md) T14a. 구현 `app/modules/extraction/`(`budget.py` 새로)·`app/db/connection.py`(`Connector`), migration `20261222090000_t14a_extraction_recovery.sql`(schema 5.4), 테스트 `tests/test_extraction_budget.py`·`tests/db/test_extraction_recovery_api.py`

### 5.8.1 상태 전이

```
UPLOADED ──시작──▶ PROCESSING ──▶ PENDING_REVIEW
   ▲                 │  ▲
   │                 ▼  │ 재시도(재시도 가능 사유, 시도 < 3)
   └──되돌리기─── FAILED ┘
     (관문 차단 사유)
PROCESSING ──10분 초과──▶ FAILED expired
```

| 사유 | 다음 동작 | 시도 차감 |
|---|---|---|
| `timeout`·`rate_limit`·`upstream_error`·`network_error`·`save_failed`·`expired`·`invalid_structure`·`no_items` | 재시도 `FAILED → PROCESSING` | 외부 호출까지 갔으면 이미 셌다 |
| `auth_error` | 재시도. **현재 키의 지문이 실패한 시도의 지문과 다를 때만**(지문 = sha256 앞 12자, 키는 저장하지 않음). 아니면 409 `key_unchanged` | 〃 |
| 관문 차단 사유 14종(5.6.5) | 재시도가 아니라 **되돌리기** `FAILED → UPLOADED`(가림을 고친 뒤 다시 시작). 재시도는 409 `revert_required` | 없음(보내지 않았다) |
| `refusal`·`incomplete`·`empty_response` | 끝(409 `not_retryable`). 같은 입력을 다시 보내도 같은 결과일 가능성이 커서 사용자 결정 목록에 없다 | |

- **시도 한도**: 관문을 통과해 외부 호출까지 간 시도(`called`)만 센다. 수집당 3회. 구조 오류 → 대체 모델은 같은 시도의 두 번째 호출이라 1회다. 4번째는 409 `attempts_exhausted`(되돌린 뒤 시작도 같다). DB 전이 트리거도 같은 조건으로 막는다
- **이전 시도 기록**: 시도마다 `extraction_attempts` 한 행(시작·끝·`called`·결과·사유·모델). 수집 행의 `failure_reason`·`extraction_model`·`processed_at`은 **현재 시도만** 보여 준다 — 재시도로 `PROCESSING`이 되면 비운다. 이전 사유·모델은 응답의 `attempts`(오래된 순)로 본다
- 동시 재시도·시작: 수집 행 `FOR UPDATE` 안에서 판정·전이하므로 한 요청만 이긴다. 진 요청은 409(`not_retryable`·`not_extractable`·`attempt_mismatch`), 관문·외부 호출 0회
- **재시도 대상 시도**(리뷰 1차 S1): 재시도·되돌리기 요청 본문 `{"attempt_id": uuid | null}`(필수, null은 명시)에 화면이 본 `current_attempt_id`를 그대로 보낸다. 잠금 안에서 현재 시도와 다르면 **판정·예약 전에** 409 `attempt_mismatch`. 같은 실패에 대한 두 번째 요청은 그 사이 첫 요청이 새 시도 B로 전이하고 곧바로 다시 실패했어도 B의 실패를 재시도하지 않는다. 다시 하려면 최신 상태(B)를 읽고 B로 요청한다. 현재 시도가 없는 행(시도 기록 전 T13 행, 되돌린 뒤)은 `null`로 맞춘다 — 첫 전이 뒤에는 현재 시도가 생기므로 같은 `null` 요청을 다시 쓸 수 없다. 대조는 다른 판정보다 먼저다(없는 수집은 404)

### 5.8.2 시작·재시도 처리 순서(5.7.1 대체)

1. (만료 판정, 5.8.3) → 시작이면 `UPLOADED`·`ai_ready` 사전 확인(5.7.1과 같음)
2. (트랜잭션) 수집 행 `FOR UPDATE` → 판정(5.8.1) → 시도 행(새 시도 식별자, 귀속 월) → `PROCESSING` 전이(`current_attempt_id` = 새 시도, 이전 결과 열 비움) → 예산이 있으면 비용 예약(5.8.4). **예약이 한도를 넘으면 전부 롤백**: 409 `budget_exceeded`, 상태·시도·예약 그대로. 커밋 결과 불명이면 503, 외부 호출 없음
3. 커밋 뒤 관문(`allowed_statuses={"PROCESSING"}`). 차단이면 예약 전부 해제, `FAILED` + 차단 사유(외부 호출 0회, 시도 차감 없음)
4. (트랜잭션) 수집이 **아직 이 시도로** `PROCESSING`인지 잠금 안에서 확인하고 `called = true`·키 지문 기록. 아니면(만료·다른 시도) 예약 해제, 호출 없음
5. **DB 연결을 닫고** 기본 모델 호출. 호출이 끝날 때마다 새 연결로 그 호출을 정산(5.8.4)
6. 구조 오류면 대체 호출 **전에** 새 연결의 한 트랜잭션에서 만료를 판정하고, 수집 행을 잠가 이 시도가 아직 현재인지 본 뒤 대체 예약을 **`APPROVED`(송신 승인)** 로 바꾼다. 만료도 같은 수집 행 잠금을 잡으므로 둘은 줄을 선다: 만료가 먼저면 승인 0건이고 대체 예약은 만료가 해제한다(대체 호출하지 않고 결과를 버린다). 승인이 먼저면 대체 호출은 진행 중으로 보고 그 뒤 만료돼도 예약을 해제하지 않으며 호출 결과로 정산한다(결과 저장은 시도 대조로 거부). **승인 뒤 실제 송신까지의 간격은 DB 확인으로 없앨 수 없다**(그 사이 만료돼도 승인한 호출은 나간다)
7. 새 연결로 쓰지 않은 예약(대체 불필요 등)을 해제하고, 수집이 이 시도로 `PROCESSING`일 때만(`current_attempt_id` 대조, 행 잠금) 후보 저장 + `PENDING_REVIEW` 또는 `FAILED`. 아니면 덮어쓰지 않고 로그(`ai_result_discarded`·`ai_failure_not_recorded`)

- 예상 밖 예외(5.7.1)는 그대로 500/503이고 `PROCESSING`에 남는다 → 10분 뒤 만료. 정산하지 못한 예약은 해제하지 않는다(사용으로 본다)
- 전이·예약 트랜잭션의 COMMIT 결과를 모르면(연결 끊김) 503 `DATABASE_UNAVAILABLE`, 관문·외부 호출 없음. 실제로 커밋됐으면 `PROCESSING` + 예약이 남고, 10분 뒤 만료 때 외부 호출 전(`called = false`)이므로 예약을 해제한다. 커밋되지 않았으면 아무것도 남지 않는다
- 시도 행 불변·`current_attempt_id` 채움·원장 합계는 DB 트리거가 아니라 **앱 트랜잭션이 지킨다**(schema 5.4)
- 외부 호출 중 DB 연결을 쥐지 않으므로 느린 응답이 연결·잠금을 붙잡지 않는다. 배포 프록시의 요청 시간 제한(최대 약 2×125초 대기)은 배포 단계에서 확인 필요

### 5.8.3 만료

- `PROCESSING`이고 `now − processing_started_at > 10분`(**초과**만, 정확히 10분은 유지) → `FAILED expired`, `extraction_model` null, 그 시도 행도 `FAILED expired`. 조건부 UPDATE라 여러 요청이 겹쳐도 한 번만 반영된다. 시각은 DB `now()`
- **워커가 없다**: 그 수집의 요청이 판정한다 — `GET /admin/collections/{id}`(수집 상세), `GET·POST …/extraction`, `…/extraction/retry`, `…/extraction/revert`. 조회도 이 갱신을 쓴다. 함수(`service.expire_stale(conn, None)`)는 T14b 정리 실행이 전체에 쓸 수 있다. 수집 목록은 판정하지 않는다(오래된 `PROCESSING`이 목록에 남아 보일 수 있다)
- 만료 뒤 늦게 온 원래 요청: 결과 저장·실패 기록이 `current_attempt_id` 불일치·상태 불일치로 거부된다(같은 수집에서 새 시도 B가 이미 `PROCESSING`이어도 덮어쓰지 않는다). 대체 호출도 하지 않는다. 이미 보낸 호출의 비용은 그 시도에 한 번 정산된다

### 5.8.4 비용 한도

- 단위: micro-USD 정수(1 USD = 1,000,000). 단가(USD/1M 토큰)는 코드 상수 `budget.PRICES`: `gpt-6-luna` 입력 $0.10·출력 $0.50, `gpt-6.1-terra` $1·$5(2026-12-21 Pricing). 비용 = 입력 토큰 × 입력 단가 + 출력 토큰 × 출력 단가, **올림**(작은 양수를 0으로 버리지 않음). 한도는 내림
- **최대 예상액**(호출 1회): (기본 4,000 + 이미지당 4,000) 입력 토큰 + 출력 상한 16,000 토큰. 근거: T13 스모크 1장 입력 2,287 토큰. T20 실측으로 조정한다. 예: `gpt-6.1-terra` 10장 = 44,000 × 1 + 16,000 × 5 = 124,000 micro($0.124)
- **예약**: 시작·재시도 전이와 같은 트랜잭션에서 그 달(시도 시작 KST 월) 원장 행을 `FOR UPDATE`로 잠그고, `사용 + 미정산 예약 + (기본 + 대체 최대 예상액) ≤ 한도`일 때만 예약한다(정확히 한도까지 허용). 동시 요청은 원장 잠금으로 줄을 서서 같은 잔액을 두 번 쓰지 못한다. 넘으면 409 `budget_exceeded`(관리자도 우회 없음, 한도 변경은 환경변수·재배포)
- **정산**(호출마다, 한 트랜잭션: 호출 기록 + 원장, 이미 정산했으면 무시):

| 호출 결과 | 정산 |
|---|---|
| 응답에 사용량(`usage.input_tokens`·`output_tokens`)이 있음 — 성공·구조 오류·거부·불완전·빈 응답 모두 | 실제 토큰 비용. 예약액보다 커도 그대로(그 뒤 새 추출이 막힌다. 월 한도를 넘을 수 있다 — 절대 상한이 아니다) |
| 보내지 않음(연결 실패·연결 시간 초과·풀 대기 초과) | 예약 해제(0원) |
| 보냈는데 사용량 없음(HTTP 4xx·5xx, 본문이 JSON 아님, 송신 뒤 끊김·읽기 시간 초과) | **예약액을 쓴 것으로 본다**. 오류 응답이 실제로 과금되는지는 확인 필요(과금되지 않으면 보수적으로 더 막는 쪽) |
| 대체 호출을 하지 않음 | 대체 예약 해제 |
| 결과 불명(정산 전에 예외·연결 끊김)·만료 | 보냈을 수 있는 호출(기본 호출 표시 뒤의 기본 예약, `APPROVED` 대체 예약)은 **해제하지 않는다**(사용으로 본다) |
| 만료 때 보내지 않은 것이 확실한 예약 | 해제(만료와 같은 트랜잭션): 외부 호출 전 시도(`called = false`, 관문 단계 예외·커밋 불명 등)는 전부, 호출한 시도는 승인 전(`RESERVED`) 대체 예약. claude-main 결정(리뷰 1차 S3-1) |

- 귀속 월은 시도 시작 시각의 KST 월이다(`timestamptz`를 Asia/Seoul로 바꿔 계산하므로 DB 세션 시간대와 무관. 기준 시각은 앱의 `service.clock`, 운영에서는 DB `now()`). 월을 넘겨 끝난 호출·대체 호출도 시작 달에서 정산한다(새 달에서 차감·해제하지 않는다). 말일 23:59:59 / 1일 00:00:00 KST 경계는 DB 테스트로 확인
- 설정: `AI_PROVIDER=openai`는 `AI_MONTHLY_BUDGET_USD`가 유한한 양수(1 micro 이상)이고 기본·대체 모델 모두 단가가 있을 때만 켜진다. 미설정·0 이하·NaN·무한대·단가 없는 모델이면 **상태를 바꾸기 전에** 503 `AI_UNAVAILABLE`(무제한으로 처리하지 않는다). 숫자가 아닌 문자열은 설정 읽기에서 실패한다(기동 거부). Mock은 비용 회계를 하지 않는다

### 5.8.5 엔드포인트

| 요청 | 성공 | 오류 |
|---|---|---|
| `POST /admin/collections/{id}/extraction` | 200 추출 상태 | 5.7.5 + 409 `attempts_exhausted`·`budget_exceeded` |
| `POST /admin/collections/{id}/extraction/retry` | 200 추출 상태(`PENDING_REVIEW`·`FAILED`, 만료·교체된 경우 `PROCESSING`) | 404 · 409 `attempt_mismatch`·`not_retryable`·`revert_required`·`key_unchanged`·`attempts_exhausted`·`budget_exceeded`·`retry` · 422(본문) · 503 `AI_UNAVAILABLE`·`STORAGE_UNAVAILABLE`·`DATABASE_UNAVAILABLE` |
| `POST /admin/collections/{id}/extraction/revert` | 200 추출 상태(`UPLOADED`, 처리 열 null) | 404 · 409 `attempt_mismatch`·`not_revertible`·`retry` · 422(본문) · 503 `DATABASE_UNAVAILABLE` |
| `GET /admin/ai-usage` | 200 `{month: "YYYY-MM", budget_micro: int \| null, reserved_micro, used_micro}`(이번 KST 달) | — |

- 시작·재시도는 AI 설정 확인(503 `AI_UNAVAILABLE`)이 수집 존재·상태 확인(404·409)보다 먼저다(5.7.1과 같은 순서, 설정은 요청 의존성). 되돌리기는 AI 설정을 보지 않는다
- 추출 상태(5.7.5)에 더한 필드: `attempts_used`(외부 호출까지 간 시도 수), `attempts_limit`(3), `attempts: [{id, started_at, finished_at, called, outcome, failure_reason, extraction_model}]`(오래된 순, 처리 중·결과 불명은 끝 필드 null). `failure_reason` 열거에 `expired` 추가
- `budget_micro`는 OpenAI 경로의 유효한 설정이 있을 때만 값, 아니면 null(그때 실호출은 503). F-10 대시보드는 나중
- 요청 본문(재시도·되돌리기): `{"attempt_id": uuid | null}` 필수(빠지면 422). 응답에 `current_attempt_id`(현재 또는 마지막 시도, 없으면 null)를 더했다
- 조회는 **한 스냅샷**(REPEATABLE READ 읽기 트랜잭션)으로 수집·`attempts_used`·`attempts`·후보를 읽는다. 그 사이 다른 요청이 호출 표시·완료·재시도를 커밋해도 한 응답 안에서 섞이지 않는다(리뷰 1차 S2). 되돌리기 응답은 되돌리기와 **같은 잠금 트랜잭션**에서 만든다 — 커밋 직후 다른 요청이 새 시작을 커밋해도 응답은 `UPLOADED`·`current_attempt_id` null이다(재리뷰 1 S2)

### 5.8.6 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 저장소 청소(만료 `UPLOADING`·고아·보관 기한), 정리 실행에서 `expire_stale(conn, None)` 호출 | T14b: **처리**(5.9) |
| 추출 시작·재시도·되돌리기 화면 | T16: **처리**. 시작 버튼은 `UPLOADED`에서만 보이고 조건 판정은 서버가 한다. 웹 프록시는 응답 헤더를 15초만 기다리므로, 끊긴 시작·재시도는 실패로 단정하지 않고 상태를 다시 읽는다 |
| 사용량 표시 | T19(5.15) |
| 예상 토큰 상수·단가 실측 보정, 오류 응답 과금 여부 확인 | T20 |
| 배포 프록시 요청 시간 제한 확인 | 배포(R01) |

## 5.9 저장소 정리 (T14b, 2026-12-21 사용자 결정 + claude-main 확정)

> 상태: 구현(2026-12-21, claude-2, 조율 codex-main). 사용자 결정(2026-12-21): 관리자 API "정리 실행"(수동, 여러 번 실행해도 같은 결과), 자동 실행은 배포 단계에서 검토. claude-main 확정(TASKS T14): `UPLOADING` 24시간 **초과** → `CANCELLED`(취소자 없음·사유 `expired`, 해시 해제는 취소와 같게), 취소된 수집은 나이와 무관하게 세 prefix 전부, 미참조 객체는 24시간 **초과**만, 보관 기한 뒤 영수증은 현재 가린 본만, 삭제 뒤 `content` 410(객체 누락 404와 구분), 응답은 만료 수집 수·삭제 객체 수·실패 수·`has_more`, 실행당 객체 500·이어서 실행, 정리 실행이 `expire_stale(conn, None)`도 부른다. 테스트 전략 [T14 테스트 계획](../../.codex-out/T14-test-plan.md) T14b. 구현 `app/modules/collection/cleanup.py`·`storage.py`(`list_objects`·`remove`), migration `20261223090000_t14b_storage_cleanup.sql`(schema 5.5), 테스트 `tests/db/test_storage_cleanup_api.py`·`tests/test_storage_cleanup_shapes.py`(Storage 응답 모양, 듀얼 리뷰 수정)

### 5.9.1 엔드포인트

| 요청 | 성공 | 오류 |
|---|---|---|
| `POST /admin/collections/cleanup` | 200 `{expired_collections, deleted_objects, failed_objects, has_more}` | 401·403(관리자 공통) · 409 `retry` · 503 `STORAGE_UNAVAILABLE`(Storage 설정 없음)·`DATABASE_UNAVAILABLE` |

- `expired_collections`: 이번 실행에서 만료한 수집 수 = `UPLOADING` 24시간 초과 → 취소 + `PROCESSING` 10분 초과 → `FAILED expired`(5.8.3)의 합
- `deleted_objects`: 이번 실행이 **실제로 지운** 객체 수. Storage 일괄 삭제 응답의 지운 목록으로 센다 — 이미 없던 객체(다시 실행, 동시 실행의 다른 쪽이 먼저 지움)는 세지 않는다
- `failed_objects`: 삭제 요청이 실패해 삭제를 확인하지 못한 객체 수(Storage 장애). 그 객체는 기록하지 않고 다음 실행이 다시 시도한다. **삭제 응답이 비정상이면 그 배치(최대 100개) 전체를 실패로 본다**: 배열이 아님, 항목이 객체가 아님, 요청하지 않은 이름, 같은 이름의 중복, `error`·`statusCode` 항목, 다른 버킷. 이 경우 일부가 실제로 지워졌더라도 기록·집계하지 않는다(그사이 그 변형은 404, 다음 실행이 다시 지워 0개로 기록한다). 정상 응답에서 이미 없던 경로가 빠지는 것(빈 배열 포함)은 정상이다(T14b 듀얼 리뷰 S2-2)
- `has_more`: 실행당 한도(객체 500개, 삭제 시도 기준)에 걸렸거나 Storage 목록을 끝까지 보지 못했다. 목록 페이지 모양이 모순이면 끝까지 본 것으로 치지 않는다: `hasNext`가 bool이 아님, `hasNext: true`인데 커서가 없거나 빈 문자열·직전과 같음·객체 0개(진행 없음), `hasNext: false`인데 커서가 있음(로컬 storage-api의 마지막 페이지는 `nextCursor` 키가 없다, S3-1). 다시 부르면 이어서 한다(상태를 따로 저장하지 않는다 — 처리한 것은 이미 지워졌거나 기록됐다)
- Storage 목록·삭제 실패는 503이 아니라 200(위 개수·`has_more`). 응답·로그에는 개수만 싣는다(경로·id·서명 없음)
- 자동 실행·응답 뒤 작업 지속은 없다(요청 안에서 끝난다). 자동 실행은 배포 단계(R01)에서 검토
- 동시 실행 두 건: 전용 실행 잠금(advisory lock 등)은 없다. 만료는 조건부 UPDATE, 보관 기록은 이미지 행 잠금·한 번만 기록, 삭제 수는 실제로 지운 목록이라 같은 최종 상태로 수렴하고 이중 집계가 없다(테스트 `test_concurrent_runs_converge_without_double_count`)
- **보관 단계는 행 잠금을 쥔 채 Storage를 부른다**(수집 `FOR SHARE`·이미지 `FOR UPDATE` → 삭제 → 기록 → 커밋). 기한 연장·변경과 삭제가 엇갈리지 않게 하려는 의도된 설계다(삭제 뒤 기한이 미래가 되는 상태를 막는다). 대가: Storage 삭제가 오래 걸리면(읽기 제한 20초) 같은 이미지를 잠그려는 다른 정리 실행이나 그 수집 행을 쓰는 요청이 DB `statement_timeout`(5초)을 넘겨 503 `DATABASE_UNAVAILABLE`이 될 수 있다. 데이터는 바뀌지 않고 다시 부르면 수렴한다. 지금은 보관 기한을 쓰는 경로가 없어(T16·T17) 실제로 겹치는 요청은 정리 실행끼리뿐이다(claude 듀얼 리뷰 S3-1, 제안 b 선택 — `skip locked` 등은 5.9.4 인계)

### 5.9.2 처리 순서(한 실행)

1. **만료**: `expire_stale(conn, None)`(5.8.3). 그 뒤 `UPLOADING`이고 `기준 시각 − created_at > 24시간`인 수집을 조건부 UPDATE로 `CANCELLED`(`cancelled_at` = 기준 시각, `cancelled_by` null, `cancel_reason = 'expired'`). 해시 해제(`released_at`)는 기존 취소 트리거가 같은 트랜잭션에서 한다. verify(수집 `FOR SHARE`)·finalize·취소와 행 잠금으로 줄을 서고 잠금 뒤 상태를 다시 본다 — verify가 먼저 커밋하면 아직 `UPLOADING`이라 만료되고(그 verify 결과는 취소와 함께 해제), finalize가 먼저면 `UPLOADED`라 건너뛴다. 만료가 먼저면 늦은 verify는 409 `not_uploading`이고 자기 파생본을 지운다(5.5.2)
2. **보관 기한**(DB 기준, 5.9.3): 대상 이미지를 고른 뒤 수집 `FOR SHARE`·이미지 `FOR UPDATE` 잠금 안에서 다시 판정 → Storage 일괄 삭제 → 성공하면 그 변형의 `*_deleted_at` 기록 → 커밋. 삭제 실패면 기록하지 않는다(실패 수). 삭제 뒤 기록이 실패하면(연결 끊김 등) 그사이 그 변형은 404(예기치 않은 누락)이고, 다음 실행이 다시 지워(이미 없음 = 0개) 기록한다. 기한 연장(T16·T17)은 수집 행 잠금으로 이 판정과 줄을 선다
3. **목록 청소**(Storage 기준): `originals/`·`display/`·`redacted/`를 list-v2(구분자 없음, 키 커서)로 끝까지 또는 남은 한도까지 본다. 접두사는 `/`까지 붙인다(문자열 접두사라 `originals`만이면 다른 접두사도 섞인다). **목록과 삭제를 나눈다**: 목록을 다 본 뒤 지우기 직전에 DB를 다시 읽어 판정하고(그사이 커밋된 replace·verify 등으로 보호 대상이 된 것을 뺀다) 지운다. 지울 것:
   - 취소된 수집(`CANCELLED`)의 모든 객체 — 나이 무관(옛 서명 URL로 취소 뒤 올라온 객체 포함)
   - 그 밖에 **보호 경로가 아닌** 객체 중 바뀐 지(Storage `created_at`·`updated_at` 중 늦은 것) 24시간 **초과**. 나이를 확정할 수 없으면 보류: `created_at`이 없거나 해석 불가(시간대 없음 포함), 또는 `updated_at`이 **주어졌는데** 해석 불가. `updated_at`이 없거나 null이면 `created_at`만 쓴다(S2-1). 취소된 수집은 나이를 몰라도 지운다. 모르는 모양·없는 수집·없는 이미지의 경로도 같은 나이 규칙
   - 보호 경로: 이미지의 현재 원본(`original_path`), `VERIFIED`의 현재 보기용, `PENDING`의 현재 시도 보기용(`display/{c}/{i}/{upload_id}.jpg` — verify가 파생본을 쓰고 DB를 바꾸기 전), 현재 가린 본. 보관 기한 삭제가 **기록된** 변형은 보호하지 않는다. 기한이 지났지만 아직 기록되지 않은 변형은 2단계만 지운다(삭제와 기록을 함께)
4. 기준 시각: 실행 시작 때 DB `now()` 한 번(테스트만 `cleanup.clock`으로 바꾼다). 객체 나이는 Storage 시각과 이 값을 비교한다(서버 간 시계 차는 24시간에 비해 무시)

- DB 판정이 불확실하면(연결 끊김 등) 예외로 끝나 그 뒤 삭제를 하지 않는다(503). 추측 삭제 없음
- 경로를 새로 쓰는 경우는 모두 새 uuid 경로라(`upload_id`·`redaction_id`), 미참조로 판정된 경로가 나중에 현재 경로가 되는 일은 PENDING 이미지의 현재 시도 경로(보호)와 같은 슬롯의 시도 교체뿐이다 — 지우기 직전 재판정이 막는다(테스트 `test_replace_committed_after_listing_is_not_deleted`)

### 5.9.3 보관 기한

- 대상: `originals_delete_after`가 있고 **기준 시각 ≥ 기한**(도달 = 정각 포함)인 수집의 `VERIFIED` 이미지. 기한 null(검수 전)은 보호. 기한은 검수 완료·수집 반려 때 DB가 기록한다(T17, 5.13.5)
- 지우는 변형: 원본·보기용. **영수증이 아니면** 현재 가린 본도. 영수증의 현재 가린 본은 남긴다(가린 본이 없던 영수증은 이미지가 하나도 남지 않는다 — 의도, 5.6.6)
- DB 행·`sha256`·경로·미해제 상태는 그대로다 → 같은 이미지를 다시 올리면 여전히 409 `duplicate_image`
- `content`: 삭제가 **기록된** 변형만 410 `GONE` type `retention_deleted`(loc `["query","variant"]`). 기한만으로 410 하지 않는다 — 기한이 지났어도 아직 지우지 못했으면 200(Storage 장애를 삭제로 보지 않는다). 기한 전·기록 전 객체 누락은 404(`collection_object_missing`). 남긴 영수증 가린 본은 200

### 5.9.4 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 자동(주기) 실행, 배포 플랫폼의 요청 시간 제한 안에서 한도 500의 소요 시간 확인 | 배포(R01) |
| 응답에 만료 사유(`cancel_reason`)·삭제 기록 열 노출(화면 표시용) — 지금은 응답 모양을 바꾸지 않았다 | T16(화면이 필요할 때) |
| `review_completed_at`·`originals_delete_after` 기록 | T17: **처리**(5.13.5). 기한 연장 기능은 만들지 않았다(요청 없음) |
| 호스팅 Storage의 list-v2·일괄 삭제 응답 모양 재확인(로컬 storage-api v1.106.5로만 확인) | R01 |
| 대량(수천 객체) 목록 시간·메모리 측정(P1) | R01 |
| 보관 단계의 Storage 호출 중 행 잠금(5.9.1): 배포 Storage 지연 측정, 정리 실행이 겹칠 때 503 빈도 확인. 필요하면 잠금 조회에 `skip locked`(건너뛴 행은 `has_more`)를 더하거나 실행 단위 advisory lock으로 정리 실행끼리 직렬화 | R01 |
| 기한 연장·검수 완료처럼 수집 행을 쓰는 새 경로가 보관 단계 잠금과 겹칠 때 503 대신 재시도할지, 기한 기록 뒤 가린 본 변경을 막을지(삭제 기록이 있으면 가린 본 변경 거부 등) 정하기 | T17: **해당 없음**. 기한은 검수가 끝나는 전이에서만 생기고 그 뒤 수집 행을 쓰는 요청이 없다. 가린 본은 `UPLOADED`에서만 바꾼다 |

## 5.10 매칭 추천 (T15, 2026-12-22 사용자 결정 + claude-main 확정)

> 상태: 구현(2026-12-22, claude-2). 사용자 결정(TASKS T15): 규칙 기반만(AI 호출·비용 없음, 같은 입력이면 같은 결과), 확실할 때만 미리 선택(확정은 T16 관리자, BR-005), 충돌은 보류로 표시, 학습(라벨·별칭 등록)은 T17. claude-main 확정: 저장 없이 조회 때 계산, migration 없음, `pg_trgm` 미사용. 구현 `app/modules/matching/`(`rules.py` 순수 판정), 테스트 `tests/test_matching_rules.py`·`tests/db/test_matching_api.py`

### 5.10.1 엔드포인트

| 요청 | 성공 | 오류 |
|---|---|---|
| `GET /admin/collections/{id}/matches` | 200 `{collection_id, items}` | 401·403(관리자 공통) · 404 · 409 `not_reviewable`(`PENDING_REVIEW`가 아님 — UPLOADING·UPLOADED·PROCESSING·FAILED 등) · 503 `DATABASE_UNAVAILABLE` |

- 읽기만 한다(행 잠금·쓰기 없음). 한 스냅샷(REPEATABLE READ, READ ONLY)에서 수집·품목·신호·상품을 읽는다. 쿼리는 4개로 품목 수와 무관하다(품목은 배열로 한 번에 넘긴다)
- `items`: 품목(`collection_items`)마다 1개, `item_no` 순

| 필드 | 뜻 |
|---|---|
| `item_id`, `item_no` | 품목 |
| `item_version` | 추천을 계산한 품목의 `version`(T16). 품목 조회(5.7.5)와는 다른 스냅샷이므로, 화면은 지금 품목의 `version`과 같을 때만 추천을 보이고 쓴다 |
| `decision` | `PRESELECTED` · `CANDIDATES` · `HOLD` · `NO_MATCH` |
| `preselected_product_id` | `PRESELECTED`일 때만, 그 밖 null |
| `hold_reasons` | `HOLD`일 때만(그 밖 빈 배열): `barcode_conflict` · `spec_mismatch_only` · `inactive_only` (이 순서) |
| `barcode_excluded` | 품목 바코드를 신호에서 뺀 이유: `barcode_invalid`(형식·체크 숫자) · `barcode_restricted`(매장 내·쿠폰 번호). 바코드가 비었거나 신호로 쓴 경우 null(유효하지만 등록 상품이 없는 바코드도 null) |
| `candidates` | 최대 5개. `product_id`·`name`·`brand`·`quantity`(숫자 문자열)·`quantity_unit`·`pack_count`·`active`(상품 실효 활성)·`store_product`(수집 마트의 마트별 상품 `{id, active}` — active는 매핑·상품 실효·마트·지역, 없으면 null)·`signals`·`spec` |

### 5.10.2 신호

강한 순(계층): ① `barcode` ② `store_label` ③ `name`·`alias`(같은 계층) ④ `partial`. 키는 모두 DB `app.product_text_key`(공백·대소문자·전각 무시, 5.2).

1. `barcode`: 품목 바코드를 `clean_barcode` → `to_gtin`(형식·체크 숫자·매장 내 번호 검사, 5.2)으로 통과한 것만 `product_barcodes.gtin`과 비교. 실패하면 신호에서 빼고 `barcode_excluded`에 이유
2. `store_label`: **그 수집의 마트**의 `store_products.store_label` 키 = 품목명 키(다른 마트 라벨은 신호가 아니다)
3. `name`·`alias`: `products.name` 키 또는 `product_aliases.alias` 키 = 품목명 키
4. `partial`: 품목명 키 ⊂ 상품명 키 또는 상품명 키 ⊂ 품목명 키(`strpos`, 같은 키는 `name`이라 제외). 별칭·라벨은 부분 일치를 보지 않는다

- 품목명이 없거나 키가 빈 문자열이면 이름 신호(②~④)가 없다. 비활성 상품·매핑도 신호로 찾는다(후보에 `active: false`로 표시)
- `signals`는 그 상품에 일치한 신호 전부(위 순서)

### 5.10.3 규격(`spec`)

- 품목과 상품 모두 수량·단위·입수가 있고 품목 수량·입수가 0보다 클 때만 비교, 아니면 `UNKNOWN`
- 같은 단위면 수량 그대로, 다르면 g·kg / mL·L 환산(5.4 `CONVERTIBLE`). 환산된 수량과 입수가 모두 같으면 `MATCH`, 다르면 `MISMATCH`. 둘 다 환산할 수 있는데 차원이 다르면(g ↔ mL ↔ ea) `MISMATCH`. 단·망·팩·모르는 단위(예 `봉`)가 다른 단위와 만나면 비교할 수 없어 `UNKNOWN`
- 입수는 따로 비교한다(120 g × 5 ≠ 600 g × 1)
- 품목 `uncertain_fields`의 규격 필드는 **축별로** 반영한다(재리뷰 1 S2). 축 = 환산 수량(`quantity`·`quantity_unit`)과 입수(`pack_count`)이고, 그 축의 필드가 하나라도 불확실하면 그 축이 불확실하다. 확실한 축이 하나라도 다르면 `MISMATCH`(보류 판정에도 그대로 쓴다), 확실한 차이가 없고 불확실한 축이 있으면 `UNKNOWN`, 둘 다 확실하고 같으면 `MATCH`. 그래서 규격 필드가 하나라도 불확실하면 `MATCH`가 될 수 없고 미리 선택하지 않는다. 예(상품 500 g × 1): 500 g × 5에서 `quantity`만 불확실 → `MISMATCH`, 100 g × 1에서 `pack_count`만 불확실 → `MISMATCH`, 500 g × 5에서 `pack_count`만 불확실 → `UNKNOWN`. 값이 비었거나 단위를 비교할 수 없으면 불확실 표시와 관계없이 위 규칙대로 `UNKNOWN`

### 5.10.4 순서와 판정

- 후보 순서(결정적, BR-015 정신): 신호 계층 → 규격(MATCH > UNKNOWN > MISMATCH) → 상품 실효 활성 우선 → id. 보류 판정은 5개로 자르기 전 **모든** 후보로 한다
- 후보 없음 → `NO_MATCH`
- 보류(하나라도 있으면 `HOLD`, 미리 선택 없음):
  - `barcode_conflict`: 바코드 상품이 있는데 그 상품에 `store_label`·`name`·`alias` 신호가 없거나(품목명이 있을 때 — **부분 일치만 있어도 불일치**로 본다: 부분 일치는 맛·용량이 다른 다른 상품일 때가 많다), 그 상품 규격이 `MISMATCH`
  - `spec_mismatch_only`: 후보가 모두 `MISMATCH`
  - `inactive_only`: 후보가 모두 상품 실효 비활성
- 미리 선택(`PRESELECTED`): 1순위가 `barcode` 또는 `store_label` 계층, 규격 `MATCH`(UNKNOWN 안 됨), 상품 실효 활성, 수집 마트 매핑이 있으면 그 매핑도 실효 활성, 1순위 계층에 다른 상품이 없음(비활성 상품 포함), 품목명이 있음(바코드만으로는 이름 대조를 못 한다), 보류 아님, 그리고
  - **불확실 표시 없음**(리뷰 1차 S1): `uncertain_fields`에 `product_name`이 있으면(라벨·이름 대조 근거) 미리 선택하지 않는다. 1순위가 `barcode` 계층인데 `barcode`가 있으면 미리 선택하지 않는다. 규격 필드가 불확실하면 규격이 `MATCH`가 될 수 없어 미리 선택하지 않는다(5.10.3). 판매가 등 매칭과 무관한 필드만 불확실하면 영향 없다
  - **경쟁 라벨 없음**(리뷰 1차 S2): 1순위가 아닌 다른 상품이 상품 실효 활성이고, 수집 마트 매핑이 실효 활성이며, `store_label` 신호와 규격 `MATCH`를 함께 가지면 미리 선택하지 않는다(`CANDIDATES`, 보류 아님). 비활성 매핑·비활성 상품·규격 불일치 라벨은 막지 않는다. `name`·`alias`·`partial`만 있는 경쟁 상품도 막지 않는다(기존 순위 유지)
- 그 밖 → `CANDIDATES`. 원산지·등급만 다른 동점 상품(같은 라벨 등)은 보류가 아니라 `CANDIDATES`
- 결과는 추천일 뿐이다. 매칭 확정·저장은 T16(검수)·T17(공개·학습)

### 5.10.5 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 추천 화면, 관리자 확정·변경 | T16: 확정·변경 API **처리**(5.12) |
| 확정 매칭의 학습(마트 라벨·별칭 등록), 공개 때 마트별 상품 매핑 생성 | T17: **처리**(5.13.4). 별칭은 자동 등록하지 않는다(사용자 결정) |
| 유사 검색(`pg_trgm` 등, 한글 로캘 확인), 짧은 품목명(1~2자)의 부분 일치 과다 — 전체 후보를 가져온 뒤 5개로 자르므로 조회 비용이 후보 수에 따라 늘 수 있다. 정밀도·성능 재검토 | T22 |
| 이름 키 인덱스(지금은 상품·별칭·라벨 순차 비교 — 품목 500개 × 상품 수가 커지면 `EXPLAIN`으로 확인) | 운영 데이터 규모 확인 때 |
| 실제 추출 결과로 정확도·오매칭 비율 측정 | T20 |

## 5.11 참고 시세: 참가격(KCA)·KAMIS 수동 수집 (T18, 2026-12-22 사용자 지정 + codex-main 기술 판단 A~E)

> 상태: 구현(2026-12-22, claude-1, 조율 codex-main). 범위: 관리자 수동 수집 → 전용 표 저장 → 관리자 조회. **공개 조회(`GET /products/{id}/reference`)·표준 상품 연결·UI·스케줄은 T27·T38 등 후속**이다. 구현 `app/modules/reference/`, migration `20261224090000_t18_reference_prices.sql`(schema 5.6), 테스트 `tests/test_reference_adapters.py`·`test_reference_service.py`·`tests/db/test_reference_api.py`

### 5.11.1 원칙

- **공공 값은 지역 실판매가와 섞지 않는다(BR-010)**: 별도 표(`reference_items`·`reference_prices`)·별도 경로다. 가격 체크·비교·대표가·지역 통계는 이 표를 읽지 않고, 이 표는 `price_records`·`price_sources`·`stores`·`products`와 FK가 없다. 표준 상품 **자동 매칭 금지**(연결은 T27이 설계)
- 응답마다 **출처(`attribution`)·관측 기준일(`observed_on`, 공공 API의 조사일)·범위(`scope_label`)**를 싣는다. 수집 시각(`collected_at`)과 다르다. 가격은 원 단위 정수 **문자열**(1.1절)
- **실자료(`origin=live`)와 모의(`origin=mock`)는 섞지 않는다**: 같은 표에 두되 키·조회에 `origin`이 있어 `REFERENCE_PROVIDER=mock`일 때만 mock 자료가 보인다
- 단위·기준일·범위·가격이 불명확하면 **임의 해석하지 않고 응답 전체를 거부**하고 기존 값을 그대로 둔다. HTTP 200을 정상으로 보지 않는다(본문의 결과 코드·구조를 검사)

### 5.11.2 설정

| 값 | 동작 |
|---|---|
| `REFERENCE_PROVIDER` 없음·빈 값·`disabled`(기본) | 꺼짐: 수집은 **상태를 바꾸기 전에** 503 `REFERENCE_UNAVAILABLE`(외부 호출 0회). 조회는 `live` 자료만 |
| `mock`(로컬·테스트에서 명시) | 외부 호출 없는 결정적 응답(`[Mock]` 이름, `origin=mock`). 조회도 mock 자료만 |
| `live` + 출처별 키 | KAMIS는 `KAMIS_API_KEY`·`KAMIS_API_ID` **둘 다**, KCA는 `KCA_API_KEY`가 있어야 그 출처가 켜진다. 없으면 그 출처만 503(**mock으로 대신하지 않는다**) |

키는 서버 환경변수로만 읽고(`SecretStr`) 요청 URL 쿼리로만 보낸다(웹 번들·`NEXT_PUBLIC_*`·응답·로그·기록에 없음). 요청은 **HTTPS만**, 리다이렉트를 따르지 않고, 자동 재시도 없음(연결 5초·쓰기 5초·읽기 20초 — 읽기는 소켓 읽기 한 번 사이의 제한). 본문은 스트림으로 읽고 5MB를 넘는 순간 끊는다(`invalid_response`). 또 **본문 청크를 받을 때마다** 요청 시작부터 30초가 지났는지 보고 넘으면 끊는다(`timeout`). 이 30초는 **요청 전체 상한이 아니다**: DNS 조회와 응답 헤더 수신 단계에는 적용되지 않아(헤더를 조금씩 흘리는 응답은 더 오래 걸릴 수 있다) 전체 시간을 보장하지 않는다. 요청 전체 하드 타임아웃은 후속(T38·R01, 5.11.6). KCA 키는 포털의 **Decoding 키**를 쓴다(Encoding 키는 이중 인코딩된다).

### 5.11.3 엔드포인트(모두 관리자)

| 요청 | 성공 | 오류 |
|---|---|---|
| `POST /admin/sources/{kamis\|kca}/sync` 본문(선택) `{inspect_day?, entp_id?, good_id?}` | 200 `SyncLog` | 401·403 · 409 `sync_in_progress`·`retry` · 422 · 503 `REFERENCE_UNAVAILABLE`·`DATABASE_UNAVAILABLE` |
| `GET /admin/sources/sync-logs?source=&limit=&cursor=` | 200 `CursorPage<SyncLog>`(시작 시각 최신순) | 400(커서) |
| `GET /admin/reference-items?source=&q=&limit=&cursor=` | 200 `CursorPage<ReferenceItem>`(등록 최신순, `latest_observed_on`·`attribution`) | 400 |
| `GET /admin/reference-items/{id}/prices?limit=&cursor=` | 200 `CursorPage<ReferencePrice>`(기준일 최신순) | 400 · 404 |

- 수집 요청 검사(422, 외부 호출·상태 변경 전): **KAMIS**는 본문 값을 받지 않는다. **KCA**는 `inspect_day`(필수, **금요일**, 오늘(KST) 이전)와 `entp_id`·`good_id` 중 하나 이상(숫자)
- **수집이 실패해도 HTTP는 200**이고 `SyncLog.status = FAILED`·`error_code`가 결과다(관리자 화면이 사유를 본다). `error_code`: `timeout`·`network_error`·`auth_error`·`rate_limit`·`upstream_error`·`invalid_response`·`empty_response`·`save_failed`·`expired`. 응답 원문·키·URL은 어디에도 없다
- 같은 출처를 동시에 수집하면 두 번째는 409 `sync_in_progress`(외부 호출 없음). 비정상 종료로 `RUNNING`이 남아도 10분이 지나면 다음 수집이 `FAILED expired`로 정리한다. 만료된 수집이 늦게 저장을 끝내면 그 저장은 **전부 롤백**되고 기록은 `FAILED expired` 그대로다(기존 값 보존)
- 아직 수집된 적이 없으면 목록은 빈 배열이다(빈 상태). 외부 실패는 저장값을 지우거나 덮어쓰지 않아 **마지막으로 성공한 기준일 값이 그대로 조회된다**

### 5.11.4 수집 순서

1. 설정·요청 검사(503·422 — 상태 변경 없음) → 2. 한 트랜잭션: 오래된 `RUNNING` 만료 + `RUNNING` 기록 삽입(동시 수집은 부분 유일 인덱스로 409) → 3. **DB 연결을 닫고** 외부 호출 1회 → 4. 새 연결·한 트랜잭션: 품목·가격 upsert + 기록 `SUCCEEDED`. 한 행이라도 저장하지 못하면 전체 롤백하고 기록만 `FAILED save_failed` → 5. 외부 실패는 저장 없이 기록만 `FAILED`
- 저장 단위 `(품목, 범위, 기준일)`은 한 행(유일). 재수집은 같은 값이면 행을 건드리지 않고(`unchanged`), 값이 다르면 그 행을 갱신(`updated`), 새 기준일이면 새 행(`inserted`). 건수는 `item_count = inserted + updated + unchanged`

### 5.11.5 출처별 계약과 **미확인** 항목

관찰(공식 문서 열람 2026-12-22)과 추정을 구분한다. **실제 키로 호출해 확인한 것은 없다**(실권한·이용 조건·실응답은 미확인).

| | KAMIS `dailySalesList`(최근일자 도·소매가격, 문서 boardno=6) | KCA `getProductPriceInfoSvc`(생필품 가격 정보 조회, data.go.kr 15158701) |
|---|---|---|
| 요청 | `p_cert_key`·`p_cert_id`·`p_returntype=json` | `serviceKey`·`goodInspectDay`(YYYYMMDD, 매주 금요일)·`entpId`/`goodId` 중 하나 이상(응답의 두 ID도 ASCII 숫자 1~20자리만 인정) |
| 응답 | JSON, 행: `product_cls_code`(01 소매·02 도매)·`productno`·`productName`·`unit`·`lastest_date`·`dpr1`·`result_code`(000 성공) | XML: `resultCode`·`resultMsg`·`result/iros.openapi.service.vo.goodPriceVO`(`goodInspectDay`·`entpId`·`goodId`·`goodPrice`·`plusoneYn`·`goodDcYn`·`goodDcStartDay`·`goodDcEndDay`) |
| 범위 | 소매·도매(`retail`·`wholesale`) | **점포별**(`store-<entpId>`), 점포 값을 합치지 않는다 |
| 기준일 | `lastest_date`(`YYYY-MM-DD`만 인정, 오늘(KST) 이후 거부) | `goodInspectDay`(요청한 날짜와 다르면 거부) |
| 단위 | `unit` 문자열을 그대로 저장(의미 미확인) | 없음(null) |
| 할인·1+1 | 없음 | `goodDcYn`→`on_discount`, 기간→`discount_start/end`, `plusoneYn`→`plus_one`. **가격을 다시 계산하지 않는다**(1+1 행의 가격이 한 개 값인지 묶음 값인지 미확인) |
| 출처 표시 | KAMIS 농산물유통정보 | 한국소비자원 참가격(공공누리 1유형 출처표시) |

**미확인(위반하면 거부 + 기존 값 보존, 실호출 전 확인 필요)**: KAMIS — 응답 JSON 최상위 구조(문서에 샘플 없음, 행 목록을 `price` 키로 가정), `lastest_date` 형식, 가격 단위(원으로 가정)와 `unit` 의미, 소매·도매의 지역 범위(문서에 지역 필드 없음 → "소매"·"도매"만 표시), 오류 응답 구조, 호출 한도·이용 약관, `https` 지원(문서 URL은 http, 키 평문 전송을 피하려 https만 쓴다 — 안 되면 `network_error`로 실패). KCA — 성공 `resultCode` 값(`00`으로 가정), 가격 단위(원으로 가정), 할인 기간 날짜 형식, 상품명(가격 응답에 없어 "상품 <goodId>", 상품 조회 `getProductInfoSvc.do`는 후속), 게이트웨이 오류 응답 구조, 일일 호출 한도(개발 계정 2,000건으로 전해지나 문서 확인 못 함).

### 5.11.6 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 공개 `GET /products/{id}/reference`, 표준 상품 연결(자동 매칭 금지), 상품명 조회 | T27 |
| 주기 수집(스케줄), 수집 실패 알림 | T38 |
| 실제 키 발급·실호출로 위 미확인 항목 확인, 호출 한도·이용 약관 확인 | T18-F · T27 착수 전 |
| 수집 실패를 HTTP 200으로 알리는 방식의 재검토(스케줄러가 상태 코드로 판단하려면) | T38 |
| 외부 호출의 요청 전체 하드 타임아웃(DNS·헤더 수신 포함, 지금은 본문 청크마다 30초 점검뿐 — 5.11.2) | T38·R01 |

## 5.12 검수: 품목 수정·승인·반려, 수집 반려 (T16, 2026-12-22)

> 상태: 구현(2026-12-22, claude-2). 범위: **검수 확정까지**. 승인은 공개가 아니다(BR-005) — 가격 기록·학습(라벨)·`review_completed_at`·가격 출처 연결은 T17(5.13절). 구현 `app/modules/review/`, migration `20261225090000_t16_review.sql`(schema 5.7), 테스트 `tests/test_review_rules.py`·`tests/db/test_review_api.py`

### 5.12.1 상태

품목(`items[].status`):

| 지금 | 할 수 있는 것 → 다음 상태 |
|---|---|
| `PENDING_REVIEW` | 수정(그대로) · `hold` → `HELD` · `reject` → `REJECTED` · `approve` → `APPROVED` |
| `HELD` | 수정(그대로) · `reopen` → `PENDING_REVIEW` · `reject` → `REJECTED` · `approve` → `APPROVED` |
| `REJECTED` · `APPROVED` | `reopen` → `PENDING_REVIEW`만. 값 수정은 되돌린 뒤에(승인한 값 = 관리자가 본 값). **공개한 품목(`price_id` 있음)은 아무것도 할 수 없다**(409 `published`, 5.13) |

수집: `PENDING_REVIEW → REJECTED`(수집 반려, **되돌릴 수 없음**, 공개한 품목이 있으면 409 `published`) · `PENDING_REVIEW → COMPLETED`(검수 완료, 5.13.5). 품목은 수집이 `PENDING_REVIEW`일 때만 바뀐다. 반려해도 품목 상태는 그대로 남으므로, 승인된 품목이라도 수집이 `REJECTED`면 공개 대상이 아니다. 반려한 수집의 이미지는 중복 판정에서 풀린다(마트를 잘못 고른 경우 등 같은 사진을 새 수집으로 다시 올릴 수 있게. 반려한 수집은 공개되지 않으므로 중복 공개는 생기지 않는다).

### 5.12.2 엔드포인트(모두 관리자, `/admin/collections/{collection_id}` 아래)

| 요청 | 본문 | 성공 | 오류 |
|---|---|---|---|
| `PATCH /items/{item_id}` | `{version, …바꿀 필드}` | 200 품목 | 404 · 409 `not_reviewable`·`version_mismatch`·`invalid_transition`·`retry` · 422(`inactive` 포함) |
| `POST /items/{item_id}/hold`·`/reject`·`/reopen` | `{version}` | 200 품목 | 404 · 409 같음 |
| `POST /items/approve` | `{items: [{item_id, version, product_id}]}` 1~500개, 중복 `item_id` 422 | 200 `{items}`(요청한 품목, `item_no` 순) | 404 · 409(5.12.4) |
| `POST /reject` | 없음 | 200 추출 상태(5.7.5 모양) | 404 · 409 `not_reviewable`·`published`·`retry` |

- 품목 응답은 추출 결과(5.7.5)의 품목과 같은 모양이고 필드가 늘었다: `status`(4종), `version`, `matched_product`(확정 상품 `{id, name, brand, quantity, quantity_unit, pack_count, active}` 또는 null), `approval_errors`(승인을 막는 오류), `price_id`(공개한 가격 기록 id, T17). `GET …/extraction`에도 같이 실린다. `REJECTED`·`COMPLETED` 수집은 `document`·`items`를 읽기용으로 계속 준다(5.7.5의 "`PENDING_REVIEW`일 때만"을 넓힘). `GET …/matches`는 여전히 `PENDING_REVIEW`만
- `PATCH`: **보낸 필드만** 바꾼다. null은 비움(`matched_product_id: null` = 확정 해제). 바꿀 수 있는 필드는 추출 필드 13개와 `matched_product_id`뿐이다(근거 이미지 불변). 보낸 필드는 관리자가 확인한 값으로 보고 `uncertain_fields`에서 뺀다(값이 같아도). 한 필드의 형식·범위는 가격 입력(5.3)·상품(5.2)과 같은 규칙으로 422, 필드 사이 규칙(유형별 필수·정상가 < 판매가)은 저장하고 `review_errors`로 돌려준다
- 확정 상품은 상품·상품군·카테고리가 모두 활성이어야 한다. 없거나 비활성이면 422 `inactive`(`["body","matched_product_id"]`). 새 상품은 기존 `POST /admin/products`로 만든 뒤 고른다

### 5.12.3 동시 수정·반복 요청

- `version`은 품목이 바뀔 때마다 DB가 1씩 올린다. 요청이 본 값과 다르면 409 `version_mismatch`이고 아무것도 바꾸지 않는다. 판정 순서는 수집 상태 → 버전 → 품목 상태
- **같은 상태로의 반복 요청**: 버전이 맞고 이미 그 상태면 200(버전·이력 그대로). 응답을 잃고 옛 버전으로 다시 보내면 409 `version_mismatch` — 다시 읽으면 된다. 버전을 먼저 보는 이유: 그 사이 다른 관리자가 값을 고쳐 승인했다면, 못 본 값을 "승인됨"으로 답하면 안 된다. 수집 반려는 버전이 없고 이미 `REJECTED`면 200
- 모든 변경은 수집 행을 먼저 `FOR UPDATE`로 잠근다(재시도·되돌리기 5.8, 취소 5.5와 같은 순서). 멱등 키는 쓰지 않는다(새 레코드를 만들지 않는다. 공개는 5.13.3)

### 5.12.4 승인

전부 승인하거나 하나도 바꾸지 않는다. 막히면 409 `CONFLICT`이고 `details`에 **막힌 이유 전부**를 `{loc: ["body","items",<요청 순번>,<필드>], type, item_id}`로 준다: `item_not_found`(이 수집의 품목 아님) · `version_mismatch` · `invalid_transition`(반려한 품목, 이미 승인한 품목에 다른 상품) · `approval_errors`의 type.

`approval_errors` = 아래 전부(비어 있어야 승인 가능, DB도 같은 규칙으로 막는다):

| 막는 것 | 막지 않는 것 |
|---|---|
| 5.7.4의 품목 검수 오류 중 바코드를 뺀 전부 | 바코드 오류(`value_error`·`invalid_check_digit`·`restricted_barcode`): 매칭 신호일 뿐 가격에 쓰지 않는다. 저울 라벨처럼 정상인 경우도 있다 |
| `matched_product_id` `missing`(확정 상품 없음)·`inactive` | 불확실 표시(`uncertain_fields`): 화면이 접힌 행에도 알리고, "모두 선택"은 불확실·보류 품목을 빼고 고른다(하나씩만 체크) |
| 확정 상품에 규격이 없으면(무게를 재서 파는 신선식품) `quantity`·`quantity_unit` `missing` | 문서 오류(관측 일시·행사 기간), `PROMOTION`의 행사 연결: 공개할 때 본다(5.13.2) |

- **상품 확정과 승인은 한 트랜잭션**이다. `product_id`는 관리자가 화면에서 본 상품(확정 상품 또는 '미리 선택' 추천)이고 필수다. 품목의 확정 상품과 다르면 먼저 확정(이력 `SELECT_PRODUCT`)하고 승인(`APPROVE`)하므로 `version`이 2 오른다. 막히면 확정도 남지 않는다. 서버는 추천을 스스로 고르지 않는다
- 승인 조건은 저장된 상품이 아니라 요청의 `product_id`로 본다. 상품을 카테고리 → 상품군 → 상품, 같은 표 안에서는 id 순으로 `FOR SHARE`로 잠근 뒤 활성 여부를 읽으므로, 승인 도중 비활성화돼도 409 + 품목별 `inactive`다(`PATCH`의 상품 확정은 422 `inactive` 그대로)
- 화면은 체크할 때의 `version`·상품을 그대로 보낸다. 다시 읽은 품목의 `version`이나 상품이 체크할 때와 다르면 체크를 푼다

### 5.12.5 이력

모든 변경은 `review_logs`에 관리자·동작·바뀐 필드의 전/후 값을 남긴다(불변). 처음 고칠 때의 "전" 값이 AI 원값이다. 순서는 `seq`로 본다(시각은 한 요청 안에서 같다). 조회 API는 아직 없다.

### 5.12.6 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 공개: `PENDING_REVIEW` 수집의 `APPROVED` 품목만 `price_records`로, 멱등 키, 공개 뒤 품목·수집 잠금(되돌리기·수집 반려 금지) | T17: **처리**(5.13) |
| 공개 때 확인할 것: 행사 연결·기간, 관측 일시, 품목 규격 ≠ 상품 규격(`spec_mismatch`), 규격 없는 상품의 단위가 기준 단위와 맞는지, 마트별 상품 활성 | T17: **처리**(5.13.2) |
| 확정 매칭 학습(라벨), `review_completed_at`·`originals_delete_after`(반려한 수집의 보관 기한·기존 `REJECTED` 소급 포함) | T17: **처리**(5.13.4·5.13.5) |
| 검수 이력 조회 | T19(5.15) |

## 5.13 공개·검수 완료 (T17, 2026-12-22)

> 상태: 구현(2026-12-22, claude-2). 사용자 결정(TASKS T17): 공개 버튼을 따로 둠, 남은 품목이 있어도 승인 품목은 먼저 공개, 모두 처리해야 검수 완료, 반려한 수집도 30일 보관, 학습은 마트 라벨만. 구현 `app/modules/review/`, migration `20261226090000_t17_publish.sql`(schema 5.8), 테스트 `tests/test_review_rules.py`·`tests/db/test_publish_api.py`·`tests/db/test_t17_migration_upgrade.py`

### 5.13.1 엔드포인트(모두 관리자, `/admin/collections/{collection_id}` 아래)

| 요청 | 본문 | 성공 | 오류 |
|---|---|---|---|
| `POST /items/publish` | `{items: [{item_id, version}], observed_at, starts_on?, ends_on?, promotion_title?, idempotency_key}` 1~500개, 중복 `item_id` 422 | 200 `{items}`(요청한 품목, `item_no` 순, `price_id` 있음) | 404 · 409(아래) · 422 |
| `POST /complete` | `{reject_items: [{item_id, version}]}`(없으면 빈 목록) | 200 추출 상태(5.7.5 모양, `COMPLETED`) | 404 · 409(5.13.5) |

**공개한 품목 = `price_id`가 있는 품목.** 품목 상태는 `APPROVED` 그대로다. 공개 전에는 `reopen`할 수 있고, 공개 뒤에는 수정·되돌리기와 그 수집의 반려가 409 `published`다. 고치려면 그 가격을 정정·철회한다(5.3, BR-008). 정정·철회해도 `price_id`는 처음 공개한 기록이고 잠금은 풀리지 않는다(다시 공개할 수 없다).

### 5.13.2 공개

`APPROVED` 품목마다 가격 기록 1건을 만든다. **전부 만들거나 하나도 만들지 않는다**(출처·행사·마트별 상품·라벨도 함께 되돌린다). 품목 → 가격은 가격 직접 입력(5.3)과 같은 검증·DB 규칙을 지난다.

값의 출처:

- 가격 유형·금액·구매/증정 수·묶음 수량·조건 설명: 승인한 품목 그대로(본문으로 바꿀 수 없다. DB도 이 값들을 비교한다. 조건 설명은 승인 값의 연속 공백을 한 칸으로 바꾸고 앞뒤 공백을 제거하며 빈 값은 null로 본다)
- 규격: 상품 규격을 복사한다. 규격 없는 상품은 API가 품목의 내용량·단위·입수를 복사한다. 공개 트리거는 이 세 값과 품목을 대조하지 않는다. 부분 규격이나 단·망·팩처럼 환산할 수 없는 조합은 확인 화면에서 품목과 상품 규격을 함께 보여 준다
- `observed_at`: **관리자가 확인해 보낸다**(필수). 화면은 문서에서 읽은 값을 미리 채운다. 날짜만 있으면 그날 00:00+09:00으로 채웠다고 표시한다. 근거 이미지와 일괄 적용 날짜를 대조하도록 안내하고 관측 후 7일 초과·종료일 경과 시 경고한다. 정상가를 제외한 기간 적용 건수를 안내한다
- 기간 `starts_on`·`ends_on`(KST 날짜, 마지막 날 포함): 저장은 `[첫날 00:00, 마지막 날의 다음 날 00:00)` KST. `REGULAR`에는 넣지 않는다. `PROMOTION`은 행사로, 나머지 유형은 가격 기간으로 들어간다. 둘 다 없으면 기간 불명
- 행사: `PROMOTION` 품목이 있으면 `promotion_title`·`starts_on`·`ends_on`이 모두 필요하다(없으면 422 `missing`). 기간을 모르는 행사는 만들지 않는다(5.7.4). 같은 수집에서 같은 제목·기간이면 만든 행사를 다시 쓴다. 활성과 비활성이 함께 있으면 활성 행사를 쓰고, **비활성 행사만 있으면 새로 만들지 않고** 422 `["body","promotion_title"]` type `inactive`로 전체를 거부한다(직접 가격 입력 5.3과 같은 규칙, 2026-12-26 점검 S3-3). 그 행사를 다시 활성화하거나 제목·기간을 고쳐 다시 보낸다. 판정할 때 행사 행을 잠가, 비활성화와 겹쳐도 먼저 끝난 쪽을 따른다
- 출처(BR-013): 수집마다 1개(`전단지 2026-12-22 수집` 같은 라벨, 유형·마트는 수집과 같음). 첫 공개 때 만든다
- 마트별 상품: 없으면 만든다

막는 것과 막지 않는 것:

| 막는다 | 응답 | 막지 않는다 |
|---|---|---|
| 이 수집의 품목 아님 · 이미 공개 · 버전 다름 · 승인 전 | 409 `item_not_found`·`published`·`version_mismatch`·`invalid_transition` | 품목에 규격이 없거나 일부만 있음(비교할 수 없음) → 상품 규격을 쓰고 화면이 품목 번호를 알린다 |
| 품목 규격 ≠ 상품 규격(단위를 맞춰 비교: 1 kg = 1000 g) | 409 `spec_mismatch` | 바코드 오류(5.12.4) |
| 규격 없는 상품: 기준 단위와 다른 차원, `ea`인데 입수 ≠ 1 | 409 `incompatible_unit`·`ea_pack` | 문서의 관측 일시·행사 기간과 다른 값을 관리자가 보냄 |
| 마트별 상품·마트·지역·상품·상품군·카테고리 비활성(자동으로 켜지 않는다) | 409 `inactive`(`matched_product_id`) | 라벨을 배우지 못함(5.13.4) |
| 같은 날 같은 내용의 가격이 이미 있음(BR-009) | 409 `duplicate_price` + `existing_price_id`. 같은 요청 안에서 겹치면 `duplicate_in_batch`로 양쪽 품목을 알리고 롤백할 가격 ID는 생략 | |
| 관측 시각이 미래·2020년 전, 행사 정보 없음, 마지막 날 < 첫날, 같은 제목·기간의 행사가 비활성 | 422 `future`·`range`·`missing`·`inactive`(`promotion_title`) | |

409의 `details`는 승인(5.12.4)과 같은 모양 `{loc: ["body","items",<요청 순번>,<필드>], type, item_id}`이다. 앞의 두 줄(승인·버전·규격)에 걸리면 그 이유만, 모두 통과하면 가격 규칙에 걸린 품목 전부를 준다(품목을 고쳐야 알 수 있는 것이 있어 두 번에 나눈다).

### 5.13.3 중복 공개·동시 요청

- 같은 `idempotency_key` + 같은 본문(품목 순서·시각의 오프셋 표기는 무시) → 200, 그 품목들의 지금 상태. 새로 만들지 않는다. 검수 완료 뒤에도 같다. 본문이 다르거나 다른 수집이면 409 `idempotency_mismatch`
- 성공 요청 재시도 외에는 신규 가격만 허용한다. 직접 입력에서 동일한 `publish:<품목 UUID>` 키를 썼다면 값이 같아도 409 `idempotency_mismatch`로 전체를 되돌린다.
- 키가 달라도 한 품목은 한 번만 공개된다: 수집 잠금 뒤 판정 409 `published`, DB는 `price_records_collection_item_id_key`(유일)
- 잠금: 수집 `FOR UPDATE` → 지역 → 마트 → 카테고리 → 상품군 → 상품 → 마트별 상품(상품 id 순) → 행사. 승인(5.12.4)·가격 입력(5.3)과 같은 방향이다
- 응답을 잃으면 같은 키로 다시 보내거나 추출 상태를 다시 읽는다(`price_id`로 알 수 있다)

### 5.13.4 마트 라벨 학습

공개한 품목의 상품명을 그 마트의 `store_products.store_label`로 저장한다(다음 추천의 `store_label` 신호, 5.10). 전체 별칭은 만들지 않는다. **덮어쓰지 않는다**:

| 경우 | 처리 |
|---|---|
| 라벨이 비어 있음 | 저장(앞뒤·연속 공백 정리) |
| 이 상품에 이미 라벨이 있음(같은 이름이든 다른 이름이든) | 그대로 둔다 |
| 같은 마트의 다른 상품이 같은 이름(공백·대소문자·전각 무시)을 쓰고 있음 | 저장하지 않는다. 가격은 공개된다 |
| 한 요청에서 같은 상품에 이름이 여럿 | 먼저 나온 품목(`item_no`)의 이름 |
| 200자 초과·숨은 문자 | 저장하지 않는다 |

다른 상품으로 공개한 같은 마트의 동일 이름이 있으면 다음 추천에서 해당 마트 라벨 신호를 제외한다. 기존 라벨은 지우지 않는다.

충돌해도 공개를 막지 않는 이유: 라벨은 추천 신호일 뿐이고, 어느 쪽이 맞는지는 관리자가 마트별 상품 화면에서 정할 일이다.

### 5.13.5 검수 완료와 보관 기한

- 완료 조건: 모든 품목이 **공개**(`price_id` 있음) 또는 `REJECTED`. 마지막 품목을 처리해도 자동으로 완료되지 않는다(완료는 되돌릴 수 없으므로 관리자가 누른다)
- `reject_items`: 완료와 함께 반려할 남은 품목(`PENDING_REVIEW`·`HELD`) **전부**와 화면이 본 버전. 그 사이 바뀌었거나 빠진 품목이 있으면 아무것도 바꾸지 않고 409: `open_item`(목록에 없는 남은 품목) · `unpublished_item`(승인했지만 공개 전 — 공개하거나 되돌려 반려) · `version_mismatch` · `invalid_transition` · `item_not_found`. 모두 `item_id`가 있다
- 이미 `COMPLETED`면 200(그대로). 완료 뒤에는 품목·수집을 바꿀 수 없다(409 `not_reviewable`)
- `COMPLETED`·`REJECTED`가 되는 순간 DB가 `review_completed_at` = 그 시각, `originals_delete_after` = +30일(30 × 24시간)을 쓴다. 삭제는 5.9절 정리가 한다. 실행 역할은 두 열을 바꿀 수 없다
- 기존 `REJECTED` 수집: 반려 이력(`COLLECTION_REJECT`)의 시각 + 30일로 채운다. 이력이 없으면 migration 시각 + 30일(일찍 지우지 않는다)
- 완료한 수집의 이미지는 중복 판정에 계속 걸린다(같은 전단지를 다시 올려 두 번 공개하지 않게, BR-009)
- 이력: 함께 반려한 품목은 `REJECT`, 수집은 `COLLECTION_COMPLETE`. 공개는 가격 기록(관리자·시각·`collection_item_id`)이 이력이다

### 5.13.6 이 절이 남긴 것

| 항목 | 담당 |
|---|---|
| 이미 있는 행사를 골라 연결하기(지금은 수집마다 새 행사) | 필요할 때 |
| 라벨 충돌 빈도와 학습 누락 표시 필요성 확인 | T20 |
| 500건 일괄 공개 소요 시간과 프록시 15초 제한 대조(미측정) | T20·R01 |

## 5.14 공개 행사 가격 (T21, 2026-12-22 codex-main 확정)

`GET /api/v1/promotions?region=<code>&limit&cursor` — 인증 없음, 읽기 전용, 오류 응답까지 `no-store`. 구현 `app/modules/promotion/`(`offers.py`가 판정), 테스트 `tests/db/test_public_promotions_api.py`

```json
{ "as_of": "2026-12-22T03:00:00Z", "items": [ ... ], "next_cursor": null }
```

항목 = **행사 가격 1건**(행사 1건이 아니다). 회원·카드·묶음·N+M·마감 가격은 행사(`promotions`)에 연결할 수 없는 유형이라(5.3) 행사 단위로는 낼 수 없다. T26 `/promotions/{id}`(행사 단위)와 헷갈리지 않게 id 이름은 `price_id`다.

| 필드 | 뜻 |
|---|---|
| `price_id` · `price_type` · `sale_price` | `REGULAR`는 나오지 않는다. 금액의 뜻은 5.3 유형표(BULK는 묶음 전체, MULTIBUY는 `buy_count`개 값) |
| `unit_price` | `{value, base_quantity, base_unit}` — 서버가 T09 함수로 계산한 상품 실효 기준량당 금액(소수 2자리). 상품 단위가 단·망·팩이면 그 단위 1개당. 환산할 수 없으면 `null` |
| `buy_count` · `free_count` · `conditions` | 조건. `conditions`는 `{description, card_issuer, bundle_quantity, purchase_limit}`, 없는 값은 `null` |
| `valid_from` · `valid_until` | 시작 포함·종료 제외. 행사가는 행사 기간과 기록 기간의 교집합 |
| `display_until` | 이 시각부터 보여 주지 않는다(제외). `valid_until`과, `PROMOTION`이 아닌 유형의 관측 168시간 초과 시점(168시간 정각은 포함이라 그 1µs 뒤) 중 빠른 쪽. 화면은 규칙을 다시 계산하지 않고 이 값으로 가격을 숨기고 다시 조회한다 |
| `observed_at` · `source_type` · `store {id, name}` | 출처(BR-013) |
| `promotion {id, title}` | `PROMOTION`만, 그 밖에는 `null` |
| `product {id, name, brand, origin, category_code, quantity, quantity_unit, pack_count}` | 규격은 **가격 기록의 값** |

- **포함 조건**(모두): 정정·철회되지 않은 기록 · 지역·마트·마트별 상품·상품·상품군·카테고리 활성 · `PROMOTION`은 활성 행사 · 기간의 **양끝을 모두 알고** 기준 시각이 그 안 · `PROMOTION`이 아닌 유형은 관측 168시간 이내(D2). 판정은 5.4 엔진 함수를 그대로 쓴다. 다른 점 하나: 단위 환산만 안 되는 가격(`unit_incompatible`)은 통계에서는 빠지지만 여기서는 `unit_price: null`로 나온다
- **되풀이된 관측**: 같은 마트·상품·유형·기록 규격은 최근 KST 관측일 → 낮은 금액 → id 순으로 1건(D1). `MEMBER`·`CARD`·`BULK`·`MULTIBUY`는 조건과 구매·증정 수까지 같아야 같은 거래로 본다(카드사가 다르면 둘 다 나온다)
- **정렬**: 종료 임박순(`valid_until`, `price_id`). 가격이나 할인 폭의 순위가 아니다. 커서 종류 `promotions`
- **내지 않는 것**: 출처 `label`·행사 설명(관리자 자유 입력), 작성자, 수집·품목 id, 멱등 키, 정상가·할인율. 수집 품목 표는 읽지 않는다(BR-005)
- **오류**: `region` 누락·형식 422, 없거나 비활성인 지역 404(행사가 없는 활성 지역은 200 빈 목록 — 공개 `/stores`와 달리 "미지원"과 "없음"을 구분한다), 깨진 커서 400, DB 장애 503
- 한 지역의 유효한 행사 가격을 모두 읽어 판정한 뒤 자른다. 마트 3~5곳 규모를 전제한다(건수가 크게 늘면 T26·R01에서 다시 본다)

## 5.15 운영 조회: AI 비용·추출 기록·공공 수집 상태·검수 이력 (T19, 2026-12-23 claude-main 확정)

모두 관리자 전용 `GET`, 읽기만 한다. DB 구조·비용 한도·예약·정산 규칙(5.8.4)은 바꾸지 않는다. 키·키 지문·이미지 경로·응답 원문은 싣지 않는다.

| 요청 | 성공 | 오류 |
|---|---|---|
| `GET /admin/ai-usage?month=YYYY-MM` | 200 `AiUsage`(생략하면 이번 KST 달) | 422(형식, 미래 달) |
| `GET /admin/extraction-attempts?outcome=&limit=&cursor=` | 200 `CursorPage<AttemptLog>`(시작 시각·id 최신순) | 400(커서) · 422 |
| `GET /admin/sources/status` | 200 `{items: SourceStatus[]}`(KAMIS·KCA 항상 2건) | — |
| `GET /admin/collections/{id}/review-logs?limit=&cursor=` | 200 `CursorPage<ReviewLog>`(`seq` 최신순) | 400(커서) · 404 |

- **AiUsage**: 기존 `month`·`budget_micro`·`reserved_micro`·`used_micro`에 더한다.
  - `is_current`. 지난달은 그때의 한도를 저장하지 않으므로 `budget_micro`가 null이다(지금 한도를 지난달 것으로 보이지 않는다)
  - `unknown_micro`: 정산했지만 실제 토큰을 몰라 예약액을 사용으로 본 금액. `used_micro`에 이미 들어 있다
  - `models: [{model, settled_calls, pending_calls, released_calls, input_tokens, output_tokens, used_micro, reserved_micro}]`(모델 이름순). 모델 합계는 원장의 `used_micro`·`reserved_micro`와 같아야 한다. 토큰은 아는 호출만 더한다
  - `attempts: {total, called, succeeded, failed, running}`(시도의 `budget_month` 기준, Mock 포함)
  - 기록이 없는 달은 0과 빈 목록이다. 한 스냅샷에서 읽는다
- **AttemptLog**: `{id, collection_id, collection_type, store_name, collection_status, is_current, started_at, finished_at, called, outcome, failure_reason, extraction_model, cost_micro}`. `outcome`은 `PENDING_REVIEW`·`FAILED`, 처리 중은 null. `cost_micro`는 정산한 호출의 합, 정산한 호출이 없으면 null(0원으로 보이지 않는다). `store_name`은 마트의 현재 이름이다. `outcome` 필터는 `PENDING_REVIEW`·`FAILED`·`RUNNING`(outcome null)이고 생략하면 전부, 그 밖의 값은 422다(2026-12-23 claude-main 보충)
- **SourceStatus**: `{source, attribution, enabled, last_success: SyncLog | null, last_attempt: SyncLog | null}`. `enabled`는 서버 설정상 수집 가능 여부다. 지금 `REFERENCE_PROVIDER`의 `origin` 기록만 본다(mock 성공을 live 성공으로 보이지 않는다). 만료 처리는 하지 않는다(읽기만)
- **ReviewLog**: `{id, seq, item_id, item_no, item_name, admin_name, action, before_values, after_values, product_names, created_at}`. `product_names`는 객체 `{상품 id: 현재 이름 | null}`이고, 전/후 값의 `matched_product_id`에 나온 id만 넣는다. `item_name`은 품목의 현재 `product_name`이다. 수집 반려·완료(`COLLECTION_REJECT`·`COLLECTION_COMPLETE`)는 `item_*`가 null(2026-12-23 claude-main 보충)
- T20 평가 도구의 비용은 별도 장부라 여기에 없다. 화면에 밝힌다
- 하지 않는 것: 공공 수집 실행 버튼(T18-F 뒤), 검수 밖 관리자 작업 기록(`audit_logs`), 한도 변경·우회, 자동 새로고침·알림(T38)

## 5.16 공개 상품 검색 (T22, 2026-12-23 claude-main 확정)

`GET /api/v1/products?region=<code>&q=&category=<code>&group=<id>&limit&cursor` — 인증 없음, 읽기 전용, 오류 응답까지 `no-store`. 조건(`q`·`category`·`group`)은 모두 선택이고 함께 주면 모두 만족하는 상품만 낸다.

```json
{ "as_of": "...", "refresh_at": "...", "query_kind": "text", "barcode_issue": null, "items": [ ... ], "next_cursor": null }
```

| 필드 | 뜻 |
|---|---|
| 항목 | `id, name, brand, origin, group_id, group_name, category_code, quantity, quantity_unit, pack_count, regular, on_deal` |
| `regular` | 이 지역의 일반가(`REGULAR`) 요약 `{sale_price, unit_price, quantity, quantity_unit, pack_count, store_count, observed_at, source_type}` 또는 null. 규격 세 필드는 **그 가격 기록의 값**이다. 규격 없는 상품(감자 등)은 기록마다 양이 달라 판매가만으로 싼 값을 말할 수 없으므로, 화면은 "500g 9,502원"처럼 양을 함께 쓰고 "부터"를 붙이지 않는다. 5.4의 EXACT·REGULAR 대표가 중 비교 값이 가장 낮은 1건과 대표가가 있는 마트 수다. 행사가·회원가·카드가 등은 섞지 않는다(BR-007) |
| `on_deal` | 5.14 목록에 이 상품이 있으면 true. 같은 선별 함수를 써서 홈과 어긋나지 않게 한다 |
| `refresh_at` | 이 응답에 쓰인 가격(마트 수에 든 대표가 전부 포함) 중 가장 먼저 표시할 수 없게 되는 시각(5.14 `display_until`과 같은 경계, 일반가는 관측 168시간 뒤). 없으면 null. 화면은 이 시각과 화면 복귀 때 다시 조회한다. 앞으로 시작될 가격의 시각은 알리지 않는다 |
| `query_kind` · `barcode_issue` | `text`·`barcode` · 바코드일 때만 `invalid`(형식·체크 숫자)·`restricted`(매장 내·쿠폰 범위), 그 밖 null |

- **대상**: 상품·상품군·카테고리가 모두 활성. 이 지역에 가격이 없는 상품도 낸다(사용자 결정). 가격 유무 판정은 `regular`가 있거나 `on_deal`이다
- **글자 검색**: 앞뒤 공백을 뺀 1~100자. 공백으로 나눈 낱말을 모두 만족해야 한다. 낱말은 이름·브랜드·별칭·상품군 이름의 비교 키(`app.product_text_key`) 부분 일치, 또는 규격(`1L`·`1000ml`·`1.5kg`·`10개` 등 수량+단위, 환산 후 상품의 낱개 내용량과 같음, `N개`는 입수도 봄)이다. 숫자와 단위 사이의 공백(`2.3 L`)과 천 단위 쉼표(`1,000ml`)를 허용한다. 총량(500g×6 = 3kg)은 보지 않는다. 글자는 문자 그대로 찾는다(`%`·`_`에 특별한 뜻 없음). 같은 상품은 이름과 별칭에 함께 걸려도 1건이다. 빈 `q`는 조건 없음과 같다
- **바코드**: 공백·하이픈을 뺀 값이 8·12·13·14자리 숫자이면 바코드로 찾는다. 규칙은 `/products/barcode/{code}`와 같다(8자리는 EAN-8). 검색 화면은 스캔의 직접 입력과 같은 변환으로 UPC-E 8자리(0으로 시작)를 UPC-A 12자리로 펼쳐 보낸다. 문제가 있어도 200과 빈 목록이며 화면이 상품 이름 검색을 안내한다
- **정렬**: 가격 있는 상품 → 일치 정도(이름 전체 일치 → 이름 앞부분 일치 → 그 밖) → 이름 → id. 가격이 싼 순서가 아니다. 커서 종류 `products`. 쪽 사이에 가격이 바뀌면 순서가 달라질 수 있어 화면은 id로 중복을 뺀다
- **오류**: `region` 누락·형식, `q` 101자 이상 422, 없거나 비활성인 지역 404, 깨진 커서·다른 조건의 커서 400, DB 장애 503. 없거나 비활성인 `category`·`group`은 빈 목록이다
- 오타 허용(`pg_trgm`)은 넣지 않는다. 실제 검색 실패 사례를 본 뒤 다시 정한다. 후보와 가격은 정해진 수의 쿼리로 읽는다(상품마다 추가 쿼리 없음)

## 5.17 공개 상품 가격 비교 (T23, 2026-12-23 사용자 결정 + claude-main 계약)

`GET /api/v1/products/{id}/prices?region=<코드>` · 공개 · 성공과 오류 모두 `no-store`. 상품 이름·규격은 기존 `GET /products/{id}`로 읽는다. 계산은 5.4 엔진 `compare`를 그대로 쓰고 가격 규칙을 새로 만들지 않는다.

| 필드 | 뜻 |
|---|---|
| `as_of` · `refresh_at` | 기준 시각. 응답에 쓰인 현재 가격 중 가장 먼저 표시할 수 없게 되는 시각(없으면 null, 규칙은 5.16과 같음). `past`는 넣지 않는다 |
| `value_kind` · `base_quantity` · `base_unit` | 비교 값의 뜻. 단위가격이면 기준량과 단위, 단·망·팩 1개당이면 기준량 "1"과 그 단위 |
| `groups` | 같은 상품(EXACT)의 가격 묶음. 가격이 있는 묶음만 `REGULAR` → `PROMOTION` → `MEMBER` → `CARD` → `BULK` → `MULTIBUY` → `CLEARANCE` 순서 |
| `past` | 지난 일반가(아래). 통계에 넣지 않는다 |
| `unit` · `similar` | 용량이 다른 상품·비슷한 상품. 각각 `{total, items}`, items는 최대 20개 |

- **groups 항목**: `{bucket, sample, store_count, value, lowest, highest, average, average_sale_price, prices}`. 통계는 5.4의 값이며 1곳이면 `value`만, 2곳 이상이면 최저·최고·평균만 있다. `average_sale_price`는 규격(quantity)이 있는 상품의 REGULAR 묶음에서 마트가 2곳 이상일 때만 마트별 대표 판매가의 평균을 원 단위로 한 번 HALF_UP한 정수 문자열이다. 그 밖에는 null이다. 조건부는 각 가격 유형의 EXACT 기록만 따로 넣어 `compare`의 CONDITIONAL 통계를 쓴다. 묶음끼리 통계를 합치지 않는다(BR-004·007).
- **prices**: 통계 후보 중 마트와 판매 조건(5.14의 구분 기준)이 같은 것끼리 1건. 카드사가 다르면 둘 다 보인다. `representative`는 통계에 쓰인 마트 대표가인지 뜻한다. `REGULAR`는 대표가만 싣는다. `REGULAR` 외의 묶음에는 기간이 유효하지만 비교 값을 낼 수 없는 가격(예: 100g 기준 상품의 1망 행사)도 5.14처럼 싣는다. 이때 `value`는 null, `representative`는 false이고 통계와 마트 수에 넣지 않는다. 그런 가격만 있는 묶음은 `sample`이 `NONE`, `store_count`가 0, 통계가 모두 null이다. 따라서 5.16·5.14에서 행사 중인 상품은 상세에도 그 행사가 보인다. 비교 값(null은 뒤) → 마트 이름 → 가격 id 순.
- **가격 1건**: `{price_id, store_id, store_name, price_type, sale_price, regular_price, discount_rate, value, quantity, quantity_unit, pack_count, buy_count, free_count, conditions, observed_at, freshness, valid_from, valid_until, source_type, representative}`. 규격은 기록의 값이다. buy_count·free_count는 5.14와 같고 MULTIBUY 외에는 null이다. 행사 기간은 행사 기간과 기록 기간의 겹치는 구간이다. 조건의 공개 항목은 5.14와 같다. 출처 메모·작성자·매핑 id·제외 사유는 내보내지 않는다.
- **past**: 관측 168시간이 지났다는 이유로만 통계에서 빠진 `REGULAR` 기록 중 비교 값을 낼 수 없는 기록을 먼저 제외한 뒤 마트별 최신 1건을 고른다. `representative=false`다. 그 마트에 현재 일반가가 있으면 싣지 않는다. 정정·철회·기간 종료·비활성은 제외한다. 관측이 최근인 순. 화면은 "지난 가격 · 재확인 필요"와 확인 날짜를 함께 쓴다.
- **unit·similar 항목**: 5.16 상품 항목의 필드(`regular`·`on_deal` 포함)에 `value`(이 상품의 기준량으로 환산한 일반가 단위가격), `differs`(brand·origin·grade·variety·storage 중 다른 속성, unit은 빈 배열), `comparable`을 더한다. `regular`는 그 상품을 5.16으로 찾았을 때와 같은 값이다. 현재 일반가가 있는 상품만 싣는다. 비교 가능한 상품을 반올림 전 단위가격이 낮은 순으로, 환산할 수 없는 상품(`value` null)을 그 뒤에 둔다. 같으면 이름 → id 순.
- **오류**: region 누락·형식·상품 id 형식 422, 없거나 비활성인 상품·지역 404, 503. 가격이 하나도 없으면 200과 빈 배열이다.
- 쿼리 수는 상품·마트·기록 수와 무관하게 일정하다. DB migration은 없다.

## 5.18 가격 체크 (T25, 2026-12-24 사용자 결정 + claude-main 계약)

`POST /api/v1/price-check` · 공개 · 성공과 오류 모두 `no-store`. 매장에서 본 가격을 같은 상품의 현재 일반가와 비교한다. 저장하지 않고, 입력한 금액과 양을 로그에 남기지 않는다. 판단은 5.4의 `check_price`, 가격 목록은 5.17의 규칙을 그대로 쓴다. 새 가격 규칙과 DB 변경은 없다.

**요청** `{region, product_id, amount, quantity?, quantity_unit?}`

- `amount`: 1~99999999 정수 문자열(1.1절). `quantity`: 0보다 큰 수의 문자열, `quantity_unit`: `g`·`kg`·`mL`·`L`·`ea`. 양과 단위는 함께 보내거나 함께 뺀다. 양은 정수 9자리·소수 3자리까지다(상품 규격과 같음). 모르는 필드는 거부한다.
- 규격이 없는 상품은 양이 필요하다. 규격이 있는 상품은 금액만 보낸다(양을 보내면 5.4대로 단위가격으로 비교한다).

**응답 200**

| 필드 | 뜻 |
|---|---|
| `as_of` · `refresh_at` | 5.17과 같다. 응답에 실은 `prices`·`deals`만 본다 |
| `mode` | `AMOUNT`(원끼리) · `UNIT_PRICE`(기준량당 가격끼리) |
| `value_kind` · `base_quantity` · `base_unit` | 5.17과 같다 |
| `input` | 비교에 쓴 입력값. `AMOUNT`는 입력 금액, `UNIT_PRICE`는 환산한 단위가격 |
| `sample` · `store_count` | 표본 상태와 비교한 마트 수. `prices`의 개수와 같다 |
| `value` | 1곳일 때 그 마트의 값. 그 밖 null |
| `lowest` · `highest` · `average` · `ratio_percent` · `judgement` | 2곳부터. 그 밖 null |
| `difference` | 입력 − 최저. 1곳이면 입력 − 그 가격. 0곳이면 null |
| `prices` | 비교에 쓴 마트별 대표 일반가. 항목은 5.17의 가격 1건, 비교한 값이 낮은 순 → 마트 이름 → 가격 id |
| `deals` | 참고용 행사·조건부 가격. 5.17에서 `REGULAR`를 뺀 묶음의 `prices`를 묶음 순서대로 이은 것. 비교 값에 넣지 않는다 |

금액·차액은 `AMOUNT`면 원 정수, `UNIT_PRICE`면 소수 2자리다. 평균은 항상 소수 2자리, 비율은 소수 1자리다. 0곳이면 200과 `sample: "NONE"`, 빈 `prices`이며 `deals`는 있을 수 있다.

**같은 시각의 같은 자료**: 한 응답의 판단과 `prices`, 같은 기준 시각의 5.17 `REGULAR` 통계는 서로 같아야 한다.

**오류**: 형식 422. 아래 세 가지도 422 `VALIDATION_ERROR`이며 `details[].type`으로 구분한다: `quantity_required`(`["body","quantity"]`), `invalid_quantity`(`["body","quantity"]`), `unit_incompatible`(`["body","quantity_unit"]`). 금액 범위는 `invalid_amount`(`["body","amount"]`). 없거나 비활성인 상품·지역 404, 503. 양에 관한 세 오류는 상품을 읽은 뒤 판단하므로 없는 상품이면 404가 먼저다.

**화면 문구**(사실만 말하고 구매를 권하지 않는다. 사용자 결정)

| 조건 | 제목 |
|---|---|
| `LOWEST`, `difference` < 0 | 최저가보다 싸요 |
| `LOWEST`, `difference` = 0 | 최저가와 같아요 |
| `BELOW_AVERAGE` · `AVERAGE` · `ABOVE_AVERAGE` · `HIGHEST` | 평균보다 싸요 · 평균과 같아요 · 평균보다 비싸요 · 최고가보다 비싸요 |
| 1곳 | 한 곳만 확인됐어요(판단·평균·비율 없음) |
| 0곳 | 비교할 일반가가 없어요 |

늘 "확인된 마트 N곳 기준"을 함께 쓰고, 2곳이면 표본이 적다고 알린다. 판단은 반올림 전 값으로 하므로 비율이 `0.0`인데 `AVERAGE`가 아니면 "0.1% 미만 싸요/비싸요"로 쓴다. 단, 2곳부터 판단이 `LOWEST`이고 비율이 `0.0`이며 `lowest`·`highest`·`input`이 모두 같으면 평균과의 차이는 "같아요"로 쓴다. 판단이 다르거나 비율이 `0.0`이 아니면 값이 같아 보여도 쓰지 않는다(반올림해 같아진 값, T25 리뷰 S2-1). `UNIT_PRICE`에서 `LOWEST`가 아닌데 차액이 `0.00`이면 "0.01원 미만 비싸요"로 쓴다. `LOWEST`이면서 `0.00`이면 0.01원 미만으로 더 싼 경우와 구분할 수 없어 "최저가와 같아요"로 쓴다. 1곳일 때 차액이 `0.00`이면 같은 이유로 "같아요"로 쓴다.

## 5.19 할인·행사·마트 화면 조회 (T26, 2026-12-25 사용자 결정 + claude-main 계약)

모두 공개·읽기 전용이다. 가격 판정은 5.4·5.14를 그대로 쓰고 새 가격 규칙과 DB 변경은 없다. 아래 (1)~(3)은 성공과 오류(404·422·503) 모두 `no-store`다. 기존 `GET /stores`·`/stores/{id}`의 응답과 캐시 헤더는 바꾸지 않는다.

**(1) `GET /api/v1/promotions`에 `store=<마트 id>` 추가**(선택)

- 5.14 목록을 먼저 뽑고 그 마트의 항목만 남긴다. 항목·정렬·커서 모양은 5.14와 같다. `store`를 생략하면 응답이 전과 같다
- 없거나 비활성이거나 다른 지역인 마트는 빈 목록, id 형식 오류는 422. 다른 `store` 조건에서 받은 커서는 400

**(2) `GET /api/v1/promotions/{id}?region=<코드>&limit&cursor`** — 행사 1건과 그 상품

```json
{ "as_of": "...", "promotion": { "id": "...", "title": "...", "valid_from": "...", "valid_until": "...", "store": { "id": "...", "name": "..." } }, "items": [ ... ], "next_cursor": null }
```

- `items`는 같은 기준 시각의 5.14 목록 중 `promotion.id`가 이 행사인 것이다. 항목·정렬도 5.14와 같다. 보여 줄 가격이 없으면 200과 빈 배열이다
- 같은 마트의 같은 상품·규격이 두 행사에 겹치면 5.14가 고른 1건의 행사에만 나온다. 목록과 상세가 같은 가격을 보이게 하려는 것이며, 다른 쪽 행사는 그 상품이 빠지거나 비어 보일 수 있다
- 행사 기간의 **양끝을 모두 알고** 기준 시각이 그 안이어야 한다(시작 포함·종료 제외). 종료·시작 전·기간 모름(한쪽만 아는 경우 포함)·비활성·대체된 행사, 비활성 마트·지역, 다른 지역의 행사, 없는 id는 모두 404이며 서로 구분하지 않는다
- 화면은 `promotion.valid_until`부터 행사 전체를, 각 항목의 `display_until`부터 그 항목을 숨기고 다시 조회한다
- 행사 설명(관리자 자유 입력)과 전단지 이미지는 내지 않는다. 다른 행사의 커서는 400

**(3) `GET /api/v1/stores/{id}/prices?limit&cursor`** — 한 마트의 현재 일반가

```json
{ "as_of": "...", "items": [ { "price_id": "...", "sale_price": "...", "unit_price": { }, "observed_at": "...", "display_until": "...", "source_type": "...", "product": { } } ], "next_cursor": null }
```

- 상품마다 5.4의 EXACT·`REGULAR` 마트 대표가 1건이다. 같은 기준 시각의 5.17 `REGULAR` 묶음에서 이 마트의 가격과 같은 기록이어야 한다. 비교 값을 낼 수 없는 기록과 관측 168시간이 지난 기록은 싣지 않는다
- `unit_price`·`product`(규격은 가격 기록의 값)·`display_until`은 5.14와 같은 뜻이다. 종료가 있는 일반가는 종료와 관측 168시간 초과 시점 중 빠른 쪽이다
- 정렬: 카테고리 `sort_order` → 카테고리 이름 → 상품 이름 → 상품 id. 가격 순위가 아니다
- 없거나 비활성인 마트, 비활성 지역의 마트 404. 가격이 없으면 200과 빈 배열. 다른 마트의 커서는 400

쿼리 수는 상품·기록 수와 무관하게 일정하다. 쪽 사이에 가격이 바뀔 수 있어 화면은 `price_id`로 중복을 뺀다. 할인·행사 목록에서 5.14의 같은 거래가 다른 `price_id`로 이어 오면(쪽 사이의 정정) 보던 만큼을 처음부터 다시 읽는다(T26 리뷰 S3-1).

## 5.20 상품 가격 이력 (T27, 2026-12-25 사용자 결정 + claude-main 계약)

`GET /api/v1/products/{id}/history?region=<코드>&period=3m|1y` · 공개 · 읽기 전용 · 성공과 오류 모두 `no-store`. `period` 기본은 `3m`. 확인한 날의 가격만 싣고 빈 날짜를 채우지 않는다. 비교 값은 5.4의 환산을 그대로 쓰고 새 가격 규칙과 DB 변경은 없다. 공공 참고 시세는 넣지 않는다(T18-F 뒤 별도 경로).

```json
{ "as_of": "...", "period": "3m", "from": "2026-09-26", "to": "2026-12-25",
  "mode": "AMOUNT", "base_quantity": null, "base_unit": null,
  "records": [ { "price_id": "...", "store_id": "...", "store_name": "...", "price_type": "REGULAR", "sale_price": "2980",
    "value": "2980", "on_chart": true, "observed_at": "...", "observed_on": "2026-12-25", "source_type": "...",
    "quantity": "...", "quantity_unit": "...", "pack_count": 1, "buy_count": null, "free_count": null, "conditions": { },
    "valid_from": null, "valid_until": null } ],
  "truncated": false, "latest_before": null }
```

- **기간**: `to`는 기준 시각의 KST 날짜, `from`은 달력으로 3개월 또는 1년 전 같은 날의 다음 날이다. 같은 날이 없으면 그 달의 마지막 날을 쓴다(5월 31일의 3개월 전 = 2월 말일). 양끝 날짜를 포함하고 KST 날짜로 자른다
- **records**: 이 상품 자신(EXACT)의 기록이다. 활성 지역의 활성 마트, 활성 매핑만. 정정은 최신본만, 철회는 제외한다. 관측이 기준 시각보다 5분 넘게 미래이거나 가격·행사의 시작이 기준 시각 뒤인 기록은 싣지 않는다. 끝난 행사 가격과 7일이 지난 일반가는 이력이므로 싣는다. 비활성 행사(대체된 행사 포함)의 행사 가격은 5.4·5.14·5.17처럼 싣지 않는다. 활성 행사의 기간을 모르면 싣고 모르는 끝은 null이다. 모든 가격 유형을 싣고 관측이 최근인 순 → 가격 id 순이다
- **mode**: 규격이 있는 상품은 `AMOUNT`(원), 규격이 없는 상품은 `UNIT_PRICE`(기준량당, 소수 2자리). 5.18의 양을 보내지 않은 비교와 같은 구분이다. `value`는 `REGULAR`에만 있고, 환산할 수 없으면 null이다. 다른 유형은 null이다(그래프와 비교에 섞지 않기 위해)
- **on_chart**: 마트·KST 날짜마다 `value`가 있는 `REGULAR` 중 가장 낮은 1건만 true. 값이 같으면 5.4의 D1처럼 가격 id 순으로 고른다(관측 시각은 보지 않는다). 반올림 전 값으로 고른다. 기간이 끝난 일반가도 그날 확인한 사실이라 후보다. 그래서 오늘 점은 5.17의 현재 대표가와 다를 수 있고, 화면은 점을 현재 가격이라고 부르지 않는다(T27 리뷰 S3-1)
- **truncated**: 최근 500건까지만 싣고, 더 있으면 true다. `on_chart`는 자르기 전에 정한다. 화면은 일부만 보여 준다고 알린다
- **latest_before**: 같은 조건에서 `from`보다 앞선 가장 최근 기록의 KST 날짜. 없으면 null. 빈 화면이 "기록 없음"과 "이 기간에만 없음"을 구분하는 데 쓴다
- `conditions`의 공개 항목, `buy_count`·`free_count`, 행사 기간의 뜻은 5.17과 같다. 끝난 행사도 기간을 싣는다. 출처 메모·작성자·매핑 id·정정 내역은 내보내지 않는다
- **오류**: region 누락·형식, period 값, 상품 id 형식 422. 없거나 비활성인 상품·지역 404, 503. 기록이 없으면 200과 빈 배열
- 쿼리 수는 기록·마트 수와 무관하게 일정하다. SQL은 세션 시간대에 기대지 않고, 날짜 경계는 Python에서 절대 시각으로 계산해 넘긴다(5.4 로더와 같음)

## 5.21 관리자 2단계 인증·로그인 시도 제한 (T05-F, 2026-12-26 사용자 결정 + claude-main 계약)

사용자 결정: 인증 앱(TOTP) 숫자를 **로그인할 때마다** 묻는다. 예비 인증 앱을 하나 더 등록할 수 있고, 모두 잃어버리면 서버 명령으로 초기화한다. 같은 이메일과 접속 위치(IP)에서 **15분에 5번** 틀리면 막는다.

**2단계 인증 검사(API)** — 5절의 관리자 판정에 더한다

| 상황 | status | `code` |
|---|---|---|
| 관리자가 아니거나 비활성 | 403 | `FORBIDDEN`(지금과 같음. 2단계 여부보다 먼저 본다) |
| 활성 관리자인데 토큰의 `aal`이 문자열 `aal2`가 아님(없음·다른 형식 포함) | 403 | `MFA_REQUIRED` |
| 활성 관리자이고 `aal`이 `aal2` | 통과 | |

- `require_admin` 한 곳에서 판단한다. 그래서 `/admin/me`를 포함한 모든 관리자 경로에 적용되며 예외 경로는 없다. 끄는 설정도 두지 않는다
- 인증 앱의 등록·확인·삭제는 웹 서버가 Supabase Auth로 한다. API는 등록 여부를 조회하지 않는다. 웹은 `MFA_REQUIRED`를 받으면 등록된 앱이 있으면 숫자 확인으로, 없으면 등록 화면으로 보낸다
- access token 수명을 3600초에서 **900초**로 줄인다(5절의 로그아웃 뒤 유효 시간도 최대 15분). 오래된 JWKS를 쓰는 상한도 같은 값으로 맞춘다
- `pnpm admin:reset-mfa`: 서버 전용 명령. 관리자 한 명의 인증 앱을 모두 지우고 그 계정의 세션을 끝낸다. 다음 로그인에서 새로 등록한다. 이미 발급된 access token은 최대 15분 유효하므로, 즉시 막으려면 `admin_users.active = false`를 쓴다

**로그인 시도 제한** — 웹 서버만 부르는 내부 경로. 공개 OpenAPI에 싣지 않고, 웹의 같은 출처 프록시도 `/api/v1/internal/*`을 404로 막는다

- 인증: 헤더 `X-Internal-Key` = 서버 환경변수 `INTERNAL_API_KEY`(웹·API 서버에만, 32자 이상, 일정 시간 비교). 틀리거나 없으면 401, API에 설정이 없으면 503
- `POST /api/v1/internal/login-attempts` `{ "purpose": "PASSWORD" | "TOTP", "email": string, "client_ip": string | null }`
  - 200 `{ "allowed": true, "attempt_id": uuid }`: 시도 1건을 **먼저 기록**한다. 동시에 여러 번 눌러도 한도를 넘지 못한다
  - 200 `{ "allowed": false, "retry_after_seconds": int }`: 기록하지 않는다. 막힌 동안의 요청이 대기 시간을 늘리지 않는다
- `POST /api/v1/internal/login-attempts/{attempt_id}/release` → 204: 비밀번호나 숫자가 맞았거나 Auth 장애로 판정하지 못했을 때 그 기록을 지운다. 없는 id도 204
  - 비밀번호가 맞아도 관리자가 아니거나 비활성이면 지우지 않는다. 여러 번 넣어도 막히지 않는 것으로 비밀번호가 맞는지 알 수 없게 한다
  - 남는 위험: 응답 시간은 맞추지 않는다. 비관리자 계정의 맞는 비밀번호는 권한 조회와 세션 종료만큼 늦다(로컬 약 25ms, 2026-12-26 claude-review). 시도마다 기록되고 공개 가입이 없어 받아들인다(claude-main)
- 한도(최근 15분, 목적별로 따로): 이메일+IP 5건, 같은 IP 전체 20건. IP 전체 한도는 이메일을 바꿔 가며 시도하는 것과 웹 서버가 나눠 쓰는 Supabase 한도 소진을 막는다(claude-main 결정)
  - `TOTP`에만 **같은 이메일 전체 30건**을 더한다(위치와 무관, 2026-12-26 사용자 결정). 비밀번호를 아는 사람이 위치를 바꿔 가며 숫자를 추측하는 것을 막는다. `PASSWORD`에는 두지 않는다. 비밀번호를 모르는 사람이 관리자를 막을 수 있기 때문이다
  - 여러 한도에 걸리면 가장 긴 대기 시간을 준다. 위치가 다른 요청이 동시에 와도 이메일 전체 30건을 넘지 않는다
- 성공은 그 시도만 지운다. 앞선 실패는 15분이 지나야 사라진다
- 이메일(앞뒤 공백 제거·소문자)과 IP는 원문으로 저장·기록하지 않고 `INTERNAL_API_KEY`로 만든 HMAC-SHA256만 저장한다. 24시간이 지난 행은 새 시도 때 지운다
- IP: 웹 서버가 `CLIENT_IP_HEADER`에 적힌 헤더 하나에서만 읽는다. 설정이 없거나 IP 형식이 아니면 `null`을 보내고, `null`은 하나의 접속 위치로 센다. 배포 플랫폼이 덮어쓰는 헤더만 지정한다(R01)
- 웹이 이 경로를 부르지 못하면 로그인을 진행하지 않는다
- IP는 IPv4 한 개, IPv6은 /64 단위로 센다. `::ffff:` 형식의 IPv4는 IPv4로 센다. 이메일 소문자는 Supabase와 같이 글자 단위로 바꾼다
- `client_ip`는 필수이고 IP 형식의 문자열이나 null만 받는다. 숫자·불리언을 포함한 다른 값은 422다. `INTERNAL_API_KEY`가 32자보다 짧으면 설정이 없는 것과 같이 503이다
- **Supabase 공개 키를 브라우저에 싣지 않는다.** 로그인은 웹 서버만 하므로 웹의 키 변수를 서버 전용 `SUPABASE_PUBLISHABLE_KEY`로 바꾼다(`NEXT_PUBLIC_` 제거). 키가 있으면 우리 제한을 거치지 않고 Auth를 직접 불러 숫자를 추측할 수 있기 때문이다. 이 키를 다른 앱이나 문서에 공개하지 않는다
- 남은 위험: 그 키와 관리자 비밀번호를 모두 아는 사람은 숫자를 추측할 수 있다. 로컬 Auth는 틀린 숫자를 막지 않았고, 운영은 IP당 분당 15회 한도가 문서에 있다(운영 미확인). 추측을 막는 Supabase MFA 확인 Hook은 문서상 Team·Enterprise 요금제용이다. 여러 IP로 웹 로그인을 두드리면 Supabase의 웹 서버 IP 한도가 찰 수 있다. 둘 다 R01에서 확인한다
- 남은 위험: Auth는 같은 숫자를 유효한 동안(30초 단위) 다시 받아 준다(2026-12-26 claude-review 로컬 확인). 비밀번호와 방금 쓴 숫자를 함께 알아야 하므로 받아들인다(claude-main). 비밀번호를 아는 사람은 이메일 전체 한도로 숫자 확인을 15분씩 막을 수 있다. 그때는 비밀번호를 바꾼다

## 5.22 장바구니 마트별 총액 (T32·T33, 2026-12-28 사용자 결정 + claude-main 계약)

`POST /api/v1/basket-comparison` · 공개 · 성공과 오류 모두 `no-store`. 담은 상품을 한 마트에서 모두 살 때의 총액을 마트별로 계산한다. 저장하지 않고, 담은 상품과 수량을 로그에 남기지 않는다. 장바구니는 브라우저에만 있다. 가격의 유효 판정은 5.4 엔진을 그대로 쓰고 DB 변경은 없다.

**요청** `{region, items: [{product_id, quantity}]}` — items 1~50개, 같은 상품은 한 번만, `quantity`는 1~99 정수(JSON number). 모르는 필드는 거부한다.

```json
{ "as_of": "...", "refresh_at": "...", "item_count": 2,
  "items": [ { "product_id": "...", "status": "OK",
    "product": { "name": "...", "brand": null, "origin": null, "category_code": "...", "quantity": "1000", "quantity_unit": "mL", "pack_count": 1 } } ],
  "stores": [ { "store_id": "...", "store_name": "...", "complete": true, "priced_count": 2, "total": "8770", "lowest": true, "difference": "0",
    "oldest_observed_at": "...",
    "lines": [ { "product_id": "...", "quantity": 2,
      "price": { "price_id": "...", "price_type": "PROMOTION", "sale_price": "2890", "subtotal": "5780", "observed_at": "...", "freshness": "FRESH", "valid_until": "...", "source_type": "..." },
      "past": null,
      "offers": [ { "price_id": "...", "price_type": "MEMBER", "sale_price": "2700", "buy_count": null, "free_count": null, "conditions": { }, "valid_until": null } ] } ] } ],
  "stores_without_prices": 0 }
```

- **items**: 요청 순서. `status`는 `OK` · `UNAVAILABLE`(없거나 비활성인 상품. 둘을 구분하지 않고 404로 만들지 않는다) · `NO_QUANTITY`(규격이 없는 상품. 마트마다 양이 달라 개수로 곱할 수 없다). `UNAVAILABLE`이면 `product`는 null이다. `OK`가 아닌 상품은 모든 마트에서 가격 없음으로 센다. 그래서 하나라도 있으면 `complete`인 마트가 없다
- **price**(합계에 쓰는 가격): 이 상품 자신(EXACT)의, 누구나 담은 수량만큼 살 수 있는 가격 1건. 고르는 순서는 다음과 같다. (a) `REGULAR`·`PROMOTION` 중 5.4에서 통계에 들어가고, 기록의 규격이 상품과 같고, 조건 설명(`conditions.description`)이 없고, `purchase_limit`이 없거나 `quantity` 이상인 것만 남긴다. (b) `PROMOTION`이 있으면 그중 대표가, (c) 없으면 `REGULAR`의 대표가, (d) 그것도 없으면 null. 대표가는 5.4의 규칙(최근 KST 관측일 → 낮은 값 → 가격 id)이다. 그래서 최신 관측이 (a)에서 빠지면 더 오래된 유효한 관측을 쓴다(2026-12-28 사용자, T32 리뷰 S3-1). 일반가가 더 싸도 진행 중인 행사가를 쓴다. 기간이 확정된 진행 중 행사가는 관측 나이를 보지 않는다(5.4 D2). `subtotal` = `sale_price` × `quantity`
- **past**: `price`가 null일 때만. 5.17 `past`와 같은 규칙의 지난 일반가 `{price_id, sale_price, observed_at}` 1건 또는 null. 현재 일반가가 수량 제한 때문에 `offers`에 있으면 5.17처럼 null이다
- **offers**: 합계에 넣지 않은 현재 가격. `MEMBER`·`CARD`·`BULK`·`MULTIBUY`·`CLEARANCE`와, 수량 제한을 넘거나 조건 설명이 있어 쓰지 않은 `REGULAR`·`PROMOTION`. 표시 가능 여부·중복 제거·공개 조건은 5.14·5.17과 같다(`REGULAR`는 5.17처럼 대표가 1건). `REGULAR`·`PROMOTION`은 그렇게 남은 1건을 합계에 쓸 수 없을 때만 싣고, `price`로 쓴 기록은 싣지 않는다. 유형은 5.17 `groups` 순서(`REGULAR` → `PROMOTION` → 나머지), 그 안에서 `sale_price` → 가격 id 순
- **규격이 다른 기록**: 기록의 규격이 상품과 다른 가격은 유형과 관계없이 `price`·`past`·`offers` 어디에도 싣지 않는다. 5.17과 다른 점이다. 이 응답에는 가격마다의 규격이 없어 화면이 다른 양임을 알릴 수 없기 때문이다
- **NO_QUANTITY·UNAVAILABLE 상품의 줄**: `price`·`past`는 null, `offers`는 빈 배열
- **stores**: 요청 지역의 활성 마트 중 `price`·`past`·`offers`가 하나라도 있는 곳. 하나도 없는 활성 마트의 수는 `stores_without_prices`다. `lines`는 항상 요청한 상품 전부를 요청 순서로 싣는다
- **complete·total**: 모든 상품에 `price`가 있으면 `complete`. `total`은 `price`가 있는 상품의 `subtotal` 합이고 `priced_count`가 0이면 null이다. 0원으로 채우지 않는다(BR-006). `oldest_observed_at`은 합계에 쓴 가격의 가장 이른 관측 시각
- **lowest·difference**: `complete`인 마트가 2곳 이상일 때만 계산한다. `difference`는 가장 낮은 `total`과의 차이, `lowest`는 그 값과 같은 모든 마트가 true다. `complete`가 아니거나 1곳뿐이면 `lowest`는 false, `difference`는 null
- **순서**: `complete`인 마트가 먼저이고 `total`이 낮은 순 → 이름 → id. 나머지는 `priced_count`가 많은 순 → 이름 → id이며 부분 합계로 순위를 매기지 않는다
- **refresh_at**: 응답에 실은 `price`·`offers` 중 가장 먼저 쓸 수 없게 되는 시각(5.17과 같은 규칙)과, 담은 상품의 **아직 시작하지 않은 현재 지역 가격이 시작되는 시각** 중 이른 것(R01-A). 시작하면 `price`나 `offers`에 실릴 수 있는 가격만 본다. 둘 다 없으면 null. 시작 전 가격의 내용은 응답에 싣지 않는다
- **오류**: 형식·개수·중복·수량 범위 422(중복은 `["body","items"]`, `duplicate_product`), 없거나 비활성인 지역 404, 503. 가격이 하나도 없으면 200과 빈 `stores`
- 쿼리 수는 상품·마트·기록 수와 무관하게 일정하다. 같은 기준 시각의 5.17과 어긋나면 안 된다: `price`가 `REGULAR`이고 수량 제한에 걸린 일반가가 없으면 그 마트의 `REGULAR` 대표가와 같은 금액이다

## 5.23 공개 계산 경로의 요청 빈도 제한 (R01-A, 2026-12-29 claude-main 계약)

대상은 `POST /api/v1/price-check`와 `POST /api/v1/basket-comparison`이다. 요청 1건의 계산이 무거워 한 사람이 서버를 붙잡지 못하게 한다. 조회(GET)와 관리자 경로는 대상이 아니다.

- **한도**: 접속 위치마다 최근 60초에 **두 경로를 합쳐 60건**. 넘으면 429 `RATE_LIMITED`와 `Retry-After`(1 이상 정수 초). 막힌 요청은 세지 않아 대기 시간이 늘지 않는다
- **세는 때**: 요청 본문 검증과 DB 연결보다 먼저. 422·404가 되는 요청도 센다
- **동시 계산**(2027-01-02 추가): 한도 안의 요청도 서버 프로세스마다 **동시에 2건, 한 위치는 1건**만 계산한다. 자리가 없으면 최대 3초 기다리고, 그래도 없으면 같은 429 `RATE_LIMITED`와 `Retry-After`(기다린 시간과 같은 초)로 답한다. 자리는 빈도를 세고 요청 본문을 다 받은 뒤에 얻으므로, 본문을 보내는 중인 요청은 자리를 쥐지 않는다. 기다리는 동안 스레드와 DB 연결을 쓰지 않는다. 기다리다 막힌 요청도 60건에 센다. 기다리는 사이 연결이 끊긴 요청은 계산하지 않고 자리를 넘긴다. 이미 시작한 계산은 끝까지 돈다
  - 이유: 계산은 파이썬 코드라 여럿이 함께 돌아도 총시간은 줄지 않고, 그동안 다른 조회가 모두 늦어진다
  - 기본값은 한 위치의 몫이 전체보다 작아 한 위치가 몰려도 다른 위치의 자리가 남는다. 위치별 몫이 전체보다 작을 때만 그렇다(전체를 1로 낮추면 모든 위치가 한 줄로 기다린다). 전체 자리는 먼저 온 위치부터 얻고, 한 위치는 그 줄에 자기 몫만큼만 선다
  - 숫자는 API 설정 `COMPUTE_CONCURRENCY`, `COMPUTE_CONCURRENCY_PER_LOCATION`, `COMPUTE_WAIT_SECONDS`에 있다. 배포 서버에서 다시 잰다([DEVELOPMENT](../DEVELOPMENT.md) "가격 체크·장바구니 빈도 제한")
- **접속 위치**: 웹 서버가 `X-Internal-Key`(5.21과 같은 키)와 `X-Client-IP`를 함께 보낸다. API는 키가 맞을 때만 `X-Client-IP`를 믿는다. 정규화는 5.21과 같다(IPv6 /64, `::ffff:`는 IPv4)
  - 키가 맞고 IP가 없거나 형식이 틀리면 "웹의 알 수 없는 위치" 하나로 센다. 로컬이 이 경우다
  - 키가 없거나 틀리거나 API에 설정이 없으면 "직접 호출" 하나로 센다. 오류로 답하지 않는다. 직접 호출이 한도를 채워도 웹 사용자는 막히지 않는다
- **웹 프록시**: 이 두 경로에만 두 헤더를 붙인다. IP는 `CLIENT_IP_HEADER`에서만 읽고, 브라우저가 보낸 같은 이름의 헤더는 버린다. 다른 경로에는 키를 보내지 않는다
- **저장**: API 프로세스 메모리에만 둔다. DB·로그에 IP를 남기지 않는다. 기억하는 위치 수에 상한을 두어 메모리가 끝없이 늘지 않게 한다. 상한에 닿아도 이미 막힌 위치가 풀리거나 새 사용자가 모두 막히지 않게 가장 오래 쓰지 않은 위치부터 지운다
- **화면**: 가격 체크와 장바구니는 429에 "요청이 잠시 많았어요"와 다시 시도할 수 있는 때를 알리고, 저절로 다시 부르지 않는다. 담은 상품과 입력한 값은 그대로 둔다
- 남은 위험: 서버가 여러 대거나 다시 시작하면 한도가 따로 세진다. 위치를 많이 바꾸는 공격은 막지 못한다. 이때도 동시 계산 수는 지켜 다른 조회는 답하지만, 계산 자리는 모자랄 수 있다(배포 플랫폼의 방어를 R01에서 확인). 같은 공유기나 통신사 주소를 쓰는 사람들은 한도를 나눠 쓴다. 장바구니는 수량 변경을 0.4초 모아 부르므로 60건이면 넉넉하다고 본다(실측 아님)

**API 문서 페이지**: `/docs`와 `/openapi.json`은 API 환경변수 `API_DOCS_ENABLED=true`일 때만 연다. 기본값은 꺼짐이고 꺼지면 다른 없는 경로처럼 404다. 저장소의 `openapi.json` 내보내기와 `contract:check`는 이 설정과 무관하다.

## 5.24 관심 상품 조회 (T34, 2026-12-29 사용자 결정 + claude-main 계약)

`POST /api/v1/products/lookup` · 공개 · 성공과 오류 모두 `no-store`. 기기에 저장한 상품들의 지금 이름과 일반가 요약을 한 번에 읽는다. 저장하지 않고, 요청한 상품 id를 로그에 남기지 않는다. 주소에 넣으면 접속 기록에 남으므로 GET 대신 POST를 쓴다. 가격 규칙과 DB 변경은 없다.

**요청** `{region, product_ids: ["..."]}` — 1~50개, 같은 상품은 한 번만. 모르는 필드는 거부한다.

```json
{ "as_of": "...", "refresh_at": "...",
  "items": [ { "product_id": "...", "status": "OK", "product": { } }, { "product_id": "...", "status": "UNAVAILABLE", "product": null } ] }
```

- **items**: 요청 순서, 요청한 상품 전부. `product`는 5.16 검색 항목과 같은 모양이고 같은 기준 시각의 검색 결과와 값이 같다(`regular`·`on_deal` 포함). 같은 함수로 계산한다
- **status**: `OK` · `UNAVAILABLE`(없거나 실효 비활성. 둘을 구분하지 않고 404로 만들지 않는다). 가격이 없는 상품은 `OK`에 `regular: null`이다
- **refresh_at**: 5.16과 같은 규칙. 없으면 null
- **오류**: 형식·개수·중복 422(중복은 `["body","product_ids"]`, `duplicate_product`), 없거나 비활성인 지역 404, 503
- 쿼리 수는 상품·기록 수와 무관하게 일정하다. 5.23의 한도에는 넣지 않는다. 한 요청의 계산이 한도가 없는 5.16보다 무겁지 않아야 한다

관심 마트는 새 API 없이 기존 `GET /stores`로 확인한다. 관심 목록은 브라우저에만 있다.

## 6. 상태 확인

| 경로 | 성공 | 실패 | 확인 범위 |
|---|---|---|---|
| `GET /health/live` | 200 `{"status":"ok"}` | — | 프로세스만. 외부 의존성은 보지 않는다 |
| `GET /health/ready` | 200 `{"status":"ok","checks":{"database":"ok"}}` | 503 `{"status":"unavailable","checks":{"database":"unavailable"}}` | `DATABASE_URL`로 읽기 전용 트랜잭션 `SELECT 1`. 아래 시간 예산 |

- `database` 값: `ok` · `unavailable`(연결·쿼리 실패) · `not_configured`(`DATABASE_URL` 없음, 503).
- 배포 플랫폼이 그대로 읽도록 오류 공통 모양 대신 위 모양을 쓴다. `Cache-Control: no-store`.
- 실패 응답·로그에 연결 문자열을 넣지 않는다(로그에는 예외 종류만).
- **시간 예산**(2026-12-10 사용자 결정으로 단순화): 호출자는 연결+쿼리 전체를 최대 **3초**만 기다리고, 넘으면 503 `unavailable`. 확인 작업 자체는 기다리지도, 강제로 끊지도 않는다.
- 확인 작업을 끝내는 제한은 DB 연결 옵션에만 맡긴다.
  - libpq `connect_timeout` 2초(DSN의 호스트마다)
  - 서버 `statement_timeout` 1초
  - TCP keepalive(2초 유휴 후 1초 간격 2회): 상대 호스트가 사라진 연결을 감지한다.
  - `tcp_user_timeout` 3초: **Linux에서만** 효과가 있다(보낸 데이터의 ACK가 3초 없으면 끊음). macOS·Windows에서는 libpq가 무시한다.
- 확인 작업은 동시에 하나만 돈다(single-flight). 앞선 확인이 남아 있으면 새 연결 없이 바로 503. 잠금은 스레드 시작 실패를 포함한 모든 경로에서 돌려준다.
- 소켓·fd를 직접 다루지 않는다. 같은 프로세스의 다른 연결을 건드릴 수 있어서다(T03 재리뷰 2).
- **남는 위험(2026-12-10 사용자 수용)**: TCP는 살아 있고 PostgreSQL만 응답하지 않으면 확인 작업 1개가 DB 또는 OS가 연결을 끊을 때까지 남고, 그동안 readiness는 503이다. DB가 멈춘 상태이므로 503은 정확한 신호로 본다. 강제 정리 기한은 배포 환경이 정해질 때(R01) 다시 본다(T10에서 claude-main 결정으로 넘김).

## 7. PLAN 3.2 "T03/T10에서 확정" 항목 구분

| 항목 | T03에서 정한 것 | 남긴 것 → 담당 |
|---|---|---|
| 금액 표현 | 1.1절 문자열 형식·금지 입력·출력 형식 (사용자 확정) | 값 종류별 소수 자릿수·반올림 → T09 **처리**(1.1절) |
| 오류 schema | 2절 모양, 기본 code 표, 500 정보 숨김, OpenAPI 선언 | 도메인별 code 목록 → 각 모듈 태스크 |
| HTTP status | 3절 표, 400/409/422 구분 | — |
| 목록 pagination | 커서 방식, `limit`·`cursor`·`next_cursor` 모양, `total` 기본 없음 | 정렬·커서 인코딩 → T06~ |
| timeout | `/health/ready` 호출자 대기 3초·연결 2초·statement 1초·keepalive·tcp_user_timeout(Linux) (6절) | API 요청·DB 쿼리·외부 API timeout, readiness 확인 작업의 강제 정리 기한(남는 위험, 6절) → R01(배포 환경 확정 때. 호스팅·프록시 timeout이 정해져야 값이 나온다, T10 claude-main 결정). AI 작업 timeout → T13 |
| idempotency | 정하지 않음 | 가격 입력·정정·기간 확정은 T08에서 본문 `idempotency_key`로 정함(5.3절). 수집 생성도 같은 방식(T11, 5.5절). 공개도 같은 방식(T17, 5.13.3). 원칙: 새 레코드를 만드는 관리자 POST는 T08과 같은 본문 `idempotency_key` 방식을 기본으로 한다 |
| breaking change | `/api/v1` prefix, 공개한 `code` 의미 불변 | OpenAPI snapshot drift 검사 → T10 **처리**(`packages/api-client/openapi.json` 커밋, `pnpm contract:check`·CI `contract` 잡, [DEVELOPMENT 3절](../DEVELOPMENT.md)). 변경 승인 절차 → T10 **처리**(7.1절) |
| 생성 TS 타입 | — | `packages/api-client`, `pnpm api:generate` → T10 **처리**(openapi-typescript 7.13.0, 웹 사용은 T23부터) |

### 7.1 API 변경 승인 절차 (T10, 2026-12-13 claude-main 결정)

1. **CI `contract` 잡 실패** = API의 OpenAPI가 바뀌었는데 커밋된 생성물(`packages/api-client/openapi.json`·`src/schema.ts`)에 반영되지 않았다는 뜻이다. `pnpm api:generate`로 다시 만들어 API 변경과 같은 커밋에 넣는다([DEVELOPMENT 3절](../DEVELOPMENT.md) "계약·CI")
2. **API 동작에 영향을 주는 모든 PR에서 리뷰어가 breaking 여부를 판정한다.** `openapi.json` diff는 증거로 쓴다. 공개한 오류 `code`의 의미 변경처럼 스냅숏에 보이지 않는 변경도 있으므로, diff가 없다고 판정을 건너뛰지 않는다(T10 리뷰 S3-1). breaking은 다음 중 하나다
   - 경로·메서드 삭제
   - 응답 필드 삭제·타입 변경
   - 요청 필수 필드 추가
   - 열거값 삭제
   - 공개한 오류 `code`의 의미 변경
3. **breaking change 허용 조건**
   - 공개 API(`/api/v1`, 관리자 경로 제외): 사용자 승인 + 새 버전 경로 또는 폐기 예고 기간이 필요하다
   - 관리자 API(`/api/v1/admin`): 같은 PR에서 웹을 함께 고치면 claude-main 승인으로 가능하다
   - 결정은 TASKS의 해당 태스크 메모에 기록한다
