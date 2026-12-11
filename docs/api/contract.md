# API 계약 초안 (T03)

> 상태: 2026-12-10 T03 초안 · 작성 claude-2 · 근거 [PLAN 3.2절](../PLAN.md) · 구현 `apps/api/app/core/`
> 이 문서는 **모든 엔드포인트에 공통인 규칙**만 다룬다. 엔드포인트별 요청·응답은 OpenAPI(`/openapi.json`)가 기준이다.
> 7절 표에서 "T10"으로 남긴 항목은 아직 정하지 않았다.

## 1. 기본

| 항목 | 규칙 | 상태 |
|---|---|---|
| 버전 | 도메인 API는 `/api/v1` 아래. 상태 확인은 버전 밖 `/health/*` | T03 확정 |
| 형식 | 요청·응답 본문은 JSON(`application/json; charset=utf-8`). 업로드(T11)는 별도 | T03 확정 |
| 필드 이름 | `snake_case`. TS 타입은 OpenAPI에서 생성(T10)하므로 클라이언트에서 다시 바꾸지 않는다 | T03 제안 |
| 시각 | ISO 8601, 시간대 포함(예: `2026-12-10T09:00:00+09:00`). 날짜만 필요하면 `YYYY-MM-DD` | T03 제안 |
| 금액·단가·비율 | JSON에서는 **숫자만 담은 문자열**. 저장·계산은 KRW 정수/Decimal 그대로. 형식은 1.1절 | **확정(2026-12-10 사용자)**, 소수 자릿수는 T09 |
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
- 소수 자릿수(단가 몇 자리, 비율 몇 자리, 반올림 방식)는 값 종류별로 **T09**에서 정한다. 그 전까지 타입은 받은 자릿수를 그대로 유지하고 반올림하지 않는다.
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
| `details` | 필드 단위 오류. 주로 422. 없으면 `[]` |
| `request_id` | 응답 헤더 `X-Request-ID`와 같다 |

- **5xx 응답의 `message`는 항상 status별 기본 문구**다. `HTTPException(500, detail=...)`의 detail, `AppError` 5xx의 message·details는 응답에 싣지 않는다(내부 문자열이 섞일 수 있음). `AppError` 5xx의 `code`는 **등록된 공개 코드**(아래 표)일 때만 유지하고, 등록되지 않은 값은 형식이 맞아도 상태별 기본 코드로 바꾼다. 로그에도 등록된 코드만 남긴다(미등록이면 `code_registered=False`와 대체 코드). 4xx `AppError`의 `code`는 형식(`[A-Z][A-Z0-9_]{0,63}`)만 본다.
- 5xx에서 전달하는 헤더는 `Retry-After`뿐이고, 값이 **지연 초(정수, 최대 10자리)** 또는 **IMF-fixdate HTTP 날짜**(`Wed, 21 Oct 2026 07:28:00 GMT`)일 때만 서버가 검증한 값으로 다시 만들어 보낸다. 그 외 값은 버린다.

| 5xx 공개 코드 | status | 뜻 |
|---|---|---|
| `INTERNAL_ERROR` | 500 (기타 5xx 기본) | 서버 내부 오류 |
| `SERVICE_UNAVAILABLE` | 503 기본 | 일시 장애 |
| `DATABASE_UNAVAILABLE` | 503 | DB 장애를 모듈 경계에서 바꾼 것 |

새 5xx 코드는 이 표에 적고 `app.core.errors.register_error_codes()`로 등록한다.
- 예상할 수 있는 의존성 오류(DB·외부 API 장애)는 각 모듈의 경계에서 잡아, 고정 문구의 `AppError`(예: `503 DATABASE_UNAVAILABLE`)로 바꾼다.
- 처리되지 않은 예외는 공통 500으로 답하고, **로그에는 허용 정보만** 남긴다: 요청 ID, 예외 클래스, 메서드, 경로 템플릿(실제 경로 값 아님), 코드 위치(파일:줄 함수). 예외 메시지·args·스택의 값은 남기지 않는다. 예외를 서버(Uvicorn)로 다시 던지지 않으므로 Uvicorn의 스택 로그도 생기지 않는다.
- 미들웨어 순서(바깥 → 안쪽): 요청 ID → CORS → 미처리 예외 → 라우터. 허용 출처의 500에도 CORS 헤더가 붙어 브라우저가 오류 본문을 읽을 수 있다.
- 도메인 오류는 `AppError(status, code, message)`로 던져 더 구체적인 `code`를 쓴다(예: `409 PRICE_ALREADY_REVOKED`). 도메인 코드는 각 모듈 태스크(T06~)에서 추가하고 이 문서 3절 표에 적는다.
- OpenAPI에서는 모든 경로에 422·500을 `ErrorResponse`로 선언한다(FastAPI 기본 `HTTPValidationError` 대체).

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
| 413 | `PAYLOAD_TOO_LARGE` | 업로드 크기 초과 (T11) |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | 업로드 형식 불가 (T11) |
| 422 | `VALIDATION_ERROR` | 요청 본문·쿼리·경로 값 검증 실패(타입, 범위, 필수값) |
| 429 | `RATE_LIMITED` | 빈도 제한 (PLAN 3.3, 구현 시점 미정) |
| 500 | `INTERNAL_ERROR` | 처리되지 않은 서버 오류 |
| 503 | `SERVICE_UNAVAILABLE` | 의존성(DB·외부 API) 일시 장애 |

- 204는 지금은 쓰지 않는다. 삭제 대신 비활성화(PATCH)를 쓰는 SPEC 흐름에 맞춘다.
- 400과 422 구분: **스키마로 판단할 수 있으면 422**, 서버가 값을 해석해 봐야 알 수 있으면 400, 데이터 상태 때문이면 409.

## 4. 목록 pagination

커서 방식. 가격 이력처럼 계속 쌓이는 목록에서 중복·누락을 줄이려는 선택이다.

요청: `GET /api/v1/products?limit=20&cursor=<next_cursor>`

| 파라미터 | 규칙 |
|---|---|
| `limit` | 1~100, 기본 20. 범위 밖은 422 |
| `cursor` | 이전 응답의 `next_cursor`. 최대 1024자(T06 리뷰 2차, 512자에서 올림). 서버가 만든 불투명 값이라 클라이언트가 해석·조립하지 않는다. 길이 초과·해석 실패는 400 |

응답:

```json
{ "items": [ ... ], "next_cursor": "eyJpZCI6..." }
```

- `next_cursor`가 `null`이면 마지막 페이지다.
- `total`은 기본으로 주지 않는다(큰 테이블에서 count 비용). 관리자 목록에 필요하면 그 태스크에서 정한다.
- 정렬은 엔드포인트마다 서버가 고정한다(정렬 키 + `id`로 동점 없음). 클라이언트는 받은 순서대로 표시한다.
- 커서 = base64url(JSON `{"k": <목록 종류>, "v": [발급 시점의 정렬 키…, id]}`), 패딩 없음(T06 리뷰 2차, `app/core/cursor.py`). 표준 keyset이다: 마지막 행의 정렬 키를 발급 시점 값으로 담고 `(정렬 키, id) > (커서 값)`으로 이어 조회한다. 커서가 가리킨 행이 그 뒤 이름이 바뀌거나 없어져도 경계는 그대로다(그 행이 없어도 400이 아니다).
- 목록 종류와 정렬 키: `stores`·`admin-stores`·`admin-regions` = `[이름, id]`, `admin-categories` = `[sort_order, 이름, id]`.
- **길이 상한 1024자 근거**: 커서 문자열 = base64url(UTF-8 JSON), 약 4/3배.
  - 이름은 API 규칙상 정리 후 100자이고 제어 문자(Cc)가 없다. JSON(`ensure_ascii=False`)에서 한 글자는 최대 4바이트(4바이트 문자)이고, 이스케이프가 필요한 `"`·`\`는 2바이트다. 따라서 이름 부분은 최대 400바이트다.
  - 나머지는 `{"k":"admin-categories","v":[9999,"`…`","<uuid 36자>"]}`로 약 77바이트다. 합 약 477바이트이고, base64url로 바꾸면 **약 636자**다(실측: 4바이트 문자 100자 636자, `"`·`\` 100자 370자, 한글 100자 503자).
  - 이름 원문 길이는 DB 정규형 제약(`*_name_canonical`, 원문 1~100자, T06 리뷰 4차)이 보장하므로 DB 직접 입력에도 성립한다. DB가 받는 가장 넓은 문자는 제어 문자(`\u0001` 이스케이프 6바이트)이고 100자여도 903자로 상한 안이다(`test_cursor_bound_holds_for_every_db_storable_character`가 전 문자로 확인).
  - 그래도 발급 커서가 상한을 넘으면 다음 쪽이 400이 될 커서를 내주지 않고 500 `INTERNAL_ERROR`와 로그 `cursor_over_limit kind=… length=…`를 남긴다(이름은 로그에 넣지 않는다).
- 서명하지 않는다: 값을 바꿔도 시작 위치만 달라지고 필터·권한(활성만 등)은 서버가 매번 적용한다. 커서로 DB 행을 조회하지 않으므로 id 존재 여부도 드러나지 않는다.
- 400 `BAD_REQUEST`: 1024자 초과, base64·JSON이 아님, 키가 `k`·`v` 외에 있음, 다른 목록의 커서, 값 개수·타입 불일치, 문자열의 NUL·짝 없는 서로게이트(U+D800~DFFF)·300자 초과, `sort_order`가 정수 0~9999 밖(bool·실수·문자열 포함), id가 UUID가 아님.
- **목록이 바뀌는 중의 순회**: 페이지 사이에 행이 추가·수정·비활성화되면 행이 중복되거나, 바뀐 행이 빠질 수 있다. 정렬 키가 바뀐 행은 새 위치에서 다시 나오거나(뒤로 이동) 이번 순회에서 빠진다(앞으로 이동). 바뀌지 않은 행은 빠지지 않는다. 그 사이 앞쪽에 추가된 행은 이번 순회에서 보이지 않는다.
- 구현: `app/core/pagination.py`(`page_params`, `CursorPage[T]`), `app/core/listing.py`(`limit + 1`로 다음 페이지 판단).

## 5. 관리자 인증 (T05, 2026-12-11)

- 로그인: Supabase Auth 이메일+비밀번호(사용자 결정). 공개 가입은 꺼져 있다(`auth.enable_signup = false`). 관리자 계정은 서버 전용 스크립트 `pnpm admin:create`로만 만든다(docs/DEVELOPMENT.md 3절). 2단계 인증(TOTP)은 공개 전 별도 작업
- 전달: 웹 서버(Next.js 같은 출처 프록시)가 브라우저 세션의 access token을 `Authorization: Bearer <token>`으로 FastAPI에 넘긴다. 브라우저가 FastAPI를 직접 부르지 않는다
- 관리자 경로(`/api/v1/admin/*`)의 모든 응답(오류 포함)은 `Cache-Control: no-store`

**토큰 검증** (`app/core/security.py`)

| 항목 | 규칙 |
|---|---|
| 서명 키 | `{SUPABASE_URL}/auth/v1/.well-known/jwks.json`. 10분 캐시. 갱신 실패 시 갖고 있던 키를 쓰되 마지막 성공 뒤 1시간(= access token 수명)이 지나면 503. 모르는 `kid`는 키 회전으로 보고 다시 받는다(프로세스 전체에서 30초에 한 번까지). 알려진 동작: 임의 `kid` 요청이 재조회를 먼저 쓰면 실제 키 회전 직후의 새 `kid` 토큰이 최대 30초 401이 될 수 있다 |
| 알고리즘 | `ES256`·`RS256`만. `none`·`HS*`는 헤더만 보고 거부. 헤더 `alg`가 JWKS 키의 `alg`와 달라도 거부 |
| claim | 필수 `exp`·`iat`·`sub`(UUID)·`iss`(= `SUPABASE_JWT_ISSUER`)·`aud`(= `SUPABASE_JWT_AUDIENCE`). `nbf`가 있으면 검사. 시계 오차 30초 허용 |
| 관리자 | `sub` = `app.admin_users.user_id`이고 `active = true`. API 실행 역할(app_api)로 읽기만 한다 |

**상태·코드** — 실패 이유는 응답에 쓰지 않는다. 메시지는 3절 기본 문구, `details`는 빈 배열

| 상황 | status | `code` | 비고 |
|---|---|---|---|
| 헤더 없음, Bearer 아님, 형식 오류, 서명·알고리즘·`iss`·`aud`·만료·`nbf` 실패, 모르는 `kid` | 401 | `UNAUTHORIZED` | `WWW-Authenticate: Bearer`. DB를 조회하지 않는다 |
| 유효한 토큰이지만 `admin_users`에 없음 또는 `active = false` | 403 | `FORBIDDEN` | |
| JWKS를 한 번도 받지 못함 또는 마지막 성공 뒤 1시간 넘게 갱신 실패, 인증 설정(`SUPABASE_URL`·`_JWT_ISSUER`·`_JWT_AUDIENCE`) 없음 | 503 | `SERVICE_UNAVAILABLE` | 토큰 잘못이 아니므로 401로 바꾸지 않는다 |
| 관리자 조회 DB 실패, `DATABASE_URL` 없음 | 503 | `DATABASE_UNAVAILABLE` | |

**`GET /api/v1/admin/me`** — 현재 관리자

```json
{ "user_id": "6f1c…", "display_name": "운영자" }
```

**관리자 경로 규칙**
- 모든 관리자 엔드포인트는 `app/modules/admin/router.py`의 `admin_api`(라우터 단위 `require_admin`)에 붙인다. 엔드포인트 인자만으로 인증하지 않는다. 테스트가 `/api/v1/admin` 아래 모든 경로를 토큰 없이 불러 401을 확인한다(리뷰 S2-1)
- 관리자 GET은 부수 효과가 없어야 한다(쿠키가 `SameSite=Lax`라 다른 사이트의 최상위 이동 GET에도 세션이 실린다). 변경은 POST·PATCH로
- 로그아웃은 refresh token을 끊지만 이미 발급된 access token은 `exp`(최대 1시간)까지 API에서 통과한다. **즉시 차단은 `app.admin_users.active = false`**(다음 요청부터 403)

- `display_name`은 `string | null`(DB가 NULL이면 null, 2026-12-11 claude-main 결정). 웹은 null이면 "관리자"로 표시
- 로그: 거부 분류(`auth_rejected reason=…`, `admin_forbidden`)와 요청 ID만. 토큰·claim 값·사용자 ID는 남기지 않는다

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

**오류** — 제약 이름 → HTTP 매핑은 `app/db/integrity.py` 한 곳(T07·T08이 항목을 더한다). 등록되지 않은 제약 위반은 500으로 둔다

| 상황 | status · code | `details[].loc` |
|---|---|---|
| 지역·카테고리 코드 중복 | 409 `CONFLICT` | `["body","code"]` |
| 같은 지역 마트 이름 중복(비활성 포함, 대소문자·공백·NFC 차이 무시) | 409 `CONFLICT` | `["body","name"]` |
| 형식·범위·불변 필드 | 422 `VALIDATION_ERROR` | `["body","<필드>"]` |
| 없는·비활성 `region_id`로 마트 생성 | 422 `VALIDATION_ERROR` | `["body","region_id"]` |
| 없는 id | 404 `NOT_FOUND` | — |
| 깨진 커서 | 400 `BAD_REQUEST` | — |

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
- **남는 위험(2026-12-10 사용자 수용)**: TCP는 살아 있고 PostgreSQL만 응답하지 않으면 확인 작업 1개가 DB 또는 OS가 연결을 끊을 때까지 남고, 그동안 readiness는 503이다. DB가 멈춘 상태이므로 503은 정확한 신호로 본다. 강제 정리 기한은 T10 timeout 정책에서 다시 본다.

## 7. PLAN 3.2 "T03/T10에서 확정" 항목 구분

| 항목 | T03에서 정한 것 | 남긴 것 → 담당 |
|---|---|---|
| 금액 표현 | 1.1절 문자열 형식·금지 입력·출력 형식 (사용자 확정) | 값 종류별 소수 자릿수·반올림 → T09 |
| 오류 schema | 2절 모양, 기본 code 표, 500 정보 숨김, OpenAPI 선언 | 도메인별 code 목록 → 각 모듈 태스크 |
| HTTP status | 3절 표, 400/409/422 구분 | — |
| 목록 pagination | 커서 방식, `limit`·`cursor`·`next_cursor` 모양, `total` 기본 없음 | 정렬·커서 인코딩 → T06~ |
| timeout | `/health/ready` 호출자 대기 3초·연결 2초·statement 1초·keepalive·tcp_user_timeout(Linux) (6절) | API 요청·DB 쿼리·외부 API timeout → T10(배포 환경과 함께), readiness 확인 작업의 강제 정리 기한(남는 위험, 6절) → T10, AI 작업 timeout → T13 |
| idempotency | 정하지 않음 | 관리자 POST(가격 등록, 공개, bulk-publish)의 `Idempotency-Key` 필요 여부 → T10 |
| breaking change | `/api/v1` prefix, 공개한 `code` 의미 불변 | OpenAPI snapshot drift 검사·변경 승인 절차 → T10 |
| 생성 TS 타입 | — | `packages/api-client`, `pnpm api:generate` → T10 |
