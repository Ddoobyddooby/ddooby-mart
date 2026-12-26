통과 — 반영 보류 없음. S1·S2·S3 없음, 사소한 것(nit) 4건과 이전부터 있던 것 1건. 모두 후속으로 처리해도 된다

# 전체 점검 수정 독립 리뷰 — claude-review (2026-12-26)

- **대상:** `fix/audit-2026-12-26` 80d9ebf..f4cff20 (PR #62). 기준은 `.claude-out/audit-2026-12-26.md`의 S3-3~S3-6과 nit
- **환경:** 전용 detached worktree `ddooby-mart-auditfix-review`(f4cff20). 격리 스택 `ddooby-mart-auditfix`(Kong 59321, DB 59322), API 8004, 웹 3004(`next build` 뒤 `next start`). 포트 3001·8002·543xx·546xx와 다른 탭의 worktree는 쓰지 않았다. 확인이 끝난 뒤 내가 띄운 서버와 스택은 내렸다
- **역할:** 코드를 고치거나 커밋하지 않았다. 탐침 테스트 `apps/api/tests/db/test_zz_review_probe.py`는 리뷰 worktree에만 있고 커밋하지 않았다. config.jsonc의 포트도 그 worktree 안에서만 바꿨다
- **외부 호출:** GitHub(`gh`로 PR 검사와 로그 조회)만 했다

## 실행 근거

| 항목 | 결과 |
|---|---|
| API 전체(로컬 격리 스택, 변수 4개 + `CI=true` + `CI_FORBID_SKIPS=1`) | **3087 통과, 건너뜀 0**, 실패 0 (319초) |
| PR #62 CI(f4cff20) | web·api-static·contract·api-db 모두 통과. api-db 로그: `CI_FORBID_SKIPS: 1`, **3087 passed**, 건너뜀 0 (361초). 로컬 실행과 수가 같다 |
| 탐침 3건(커밋 안 함) | 3 통과(아래 1절) |
| 브라우저(ego) + curl | 아래 1·2절 |

## 1. 비활성화한 행사 (S3-3) — 문제 없음

코드: `review/repository.py` `collection_promotion`은 이제 활성 조건 없이 같은 출처·제목·기간의 행사를 `FOR SHARE`로 모두 읽는다. 활성 행사가 있으면 그중 가장 먼저 만든 것을 쓰고, 비활성만 있으면 None을 돌려준다. 그러면 `service.publish`가 422 `["body","promotion_title"]` `inactive`를 낸다.

- **활성과 비활성이 섞인 경우:** 나중에 만든 활성 행사를 쓴다. 테스트 `test_inactive_promotion_is_not_recreated` 마지막 단락이 고정한다. 활성이 둘 이상이면 이전처럼 `created_at, id`로 가장 먼저 만든 것을 고른다(바뀐 것 없음)
- **공개와 비활성화가 겹칠 때(FOR SHARE):**
  - 비활성화가 먼저 잡고 커밋하면 422, 롤백하면 공개된다. `test_publish_waits_for_promotion_deactivation[True/False]`가 `pg_blocking_pids`로 실제로 기다렸는지까지 본다
  - 공개가 먼저 잡으면 관리 API의 비활성화(`PATCH`, `lock_promotion(for_update=True)`)가 공개 커밋을 기다린다. 탐침 `test_probe_publish_blocks_deactivation`으로 확인했다
  - 교착: 행사 수정은 행사 행 하나만 잠근다. 공개는 잠금 순서의 맨 끝에서 행사를 잠그므로 순환이 생기지 않는다(`app/db/locks.py`의 순서와 같다). `FOR SHARE`는 UPDATE 권한이 필요한데, `app_api`는 행사 수정 때문에 이미 UPDATE 권한이 있다. 실제 로그인 역할로 도는 테스트가 통과했다
- **공개와 이름 변경이 겹칠 때:** 탐침 `test_probe_concurrent_rename_commit`으로 확인했다. 공개는 이름 변경 커밋을 기다린 뒤 다시 판정한다(PostgreSQL의 재확인). 바뀐 행은 조건에서 빠지므로 옛 이름으로 새 활성 행사를 만든다. 순서대로 실행한 경우(이름을 먼저 바꾸고 공개)와 같은 결과이고, contract의 "먼저 끝난 쪽을 따른다"와도 맞는다. 저장소 테스트에는 이 경우가 없다(아래 nit 아님, 참고)
- **나눠 공개:** 첫 공개로 만든 행사를 두 번째 공개가 다시 쓴다. 비활성화 → 422 → 다시 활성화 → 같은 요청(같은 멱등 키)이 그 행사에 붙는다. 저장소 테스트와 브라우저에서 모두 확인했다. 422는 멱등 기록을 남기지 않아 같은 키를 다시 쓸 수 있다
- **전체 거부와 되돌림(출처·라벨 포함):** 422는 `conn.transaction()` 안에서 출처 확보, 마트별 상품 생성, 가격 삽입, 라벨 학습보다 먼저 난다. 탐침 `test_probe_api_deactivation_rolls_back_mapping_source_label`(관리 API로 비활성화)로 확인한 것:
  - 함께 보낸 정상가 품목(매핑이 없던 델타)의 마트별 상품이 만들어지지 않는다
  - 출처 수와 마트 라벨이 그대로다
  - 공개 가격이 늘지 않는다
- **검수 화면 안내와 해결 가능성(브라우저, mock 추출):**
  1. 전단지 수집(2장)을 올려 mock으로 추출했다. 품목 2개를 행사가와 리뷰 라면으로 고친 뒤 1번을 "리뷰 연말 행사"(12/24~12/31)로 공개했다
  2. 행사 관리에서 그 행사를 비활성화했다
  3. 2번을 같은 이름·기간으로 공개하니 행사 이름 칸 바로 아래에 "이 수집에서 만든 같은 이름·기간의 행사가 비활성이에요. 행사 관리에서 다시 활성화하거나 이름과 기간을 확인해 주세요"가 나왔다(`aria-invalid=true`, `aria-describedby` 연결). 상단에는 "저장하지 못했어요. 표시한 칸을 확인해 주세요."가 나왔다. 가격은 1건 그대로였고 새 행사는 생기지 않았다
  4. `/admin/promotions?active=inactive`에서 행사를 찾을 수 있었다. 목록에 제목과 출처 라벨 "전단지 2026-12-26 수집"이 보여 어느 수집의 행사인지 알 수 있다
  5. 다시 활성화한 뒤 2번을 공개하니 성공했고, 두 가격의 `promotion_id`가 같았다

## 2. noindex (S3-4) — 필요한 화면에만 있다

curl로 HTTP 상태와 서버 HTML을 보고, 브라우저로 JS 실행 뒤 DOM을 봤다. 일반 UA, Googlebot, bingbot을 썼다.

| 화면 | 상태 | noindex |
|---|---|---|
| 있는 상품·마트·행사(정상) | 200 | **없음** |
| 없는 상품(UUID·형식 오류), 없는 마트(UUID·형식 오류) | 200 | 있음(서버 HTML) |
| 비활성화했거나 없는 행사 `/events/{id}` | 200 | 서버 HTML에는 없고, 브라우저 조회 뒤 `<head>`에 붙음 |
| API를 내린 상태(조회 실패)의 상품·마트·행사 | 200, "불러오지 못했어요" | **없음** |
| `/search` | 200 | 없음 |
| `/nope`(진짜 없는 경로) | 404 | 있음(head) |

"404 대신 noindex만"은 claude-main 결정이라 따로 다루지 않았다. 위치에 대한 관찰은 nit 1에 적었다.

## 3. 건너뛰기와 CI 전용 상한 (S3-5·S3-6) — CI 검사가 약해지지 않았다

- `test_zz_declared_responses`는 DB·Storage·Auth 변수 4개 중 하나라도 없으면 건너뛴다
  - CI api-db는 변수 4개를 모두 넣고 `CI_FORBID_SKIPS=1`로 돈다. 그래서 이 검사가 건너뛰면 잡 자체가 실패한다
  - PR 로그는 3087 통과, 건너뜀 0이다. 로컬에서 변수 4개를 넣은 실행도 같은 3087이고 이 검사가 통과했다. 따라서 CI에서도 이 검사가 실행됐다
- 속도 상한(`check_speed`)과 `clean_stats`의 단언은 `CI=true`일 때만 강제한다
  - GitHub Actions는 모든 단계에 `CI=true`를 넣는다. 로컬에서 `CI=true`로 돌린 전체 실행에서 속도 테스트 5건이 모두 통과했다(격리 스택, 다른 부하 거의 없음)
  - 로그에는 단언이 실행됐다는 흔적이 남지 않는다. 통과하면 pytest가 출력을 숨기기 때문이다 → nit 2
  - 쿼리 수(`CountingConn`)와 결과 단언은 로컬에서도 그대로 남는다
- `test_thousand_products_speed`는 소유자 연결(`mdb`)로 바뀌었다(ANALYZE를 하려고) → nit 3

## 4. KST 이동과 메서드 목록 — 동작 변화 없음

- `lib/admin/kst.ts` → `lib/kst.ts`는 내용 그대로 이름만 바꿨다(diff 0줄). import 33곳이 모두 바뀌었고 소스·테스트·문서에 옛 경로가 남지 않았다(`.codex-out` 과거 기록만 남음). web CI(lint·typecheck·test·build)가 통과했다
- 프록시 `SAFE_METHODS`에서 OPTIONS를 뺐다
  - 핸들러는 `ALLOWED_METHODS` 검사를 먼저 하므로 OPTIONS는 바꾸기 전에도 후에도 405다
  - curl: OPTIONS 405 `allow: GET, HEAD, POST, PUT, PATCH, DELETE`
- API CORS `allow_methods`: OPTIONS를 빼고 HEAD·PUT을 더했다
  - 사전 요청(preflight)은 미들웨어가 직접 받으므로 OPTIONS가 목록에 없어도 된다
  - `test_cors_preflight_allows_configured_origin_only`가 새 목록을 고정한다
  - 기본 `cors_allowed_origins`가 비어 있어 지금 배포에는 영향이 없다
- `CollectionCreatedBody`·`CollectionPageBody` 삭제와 `load_comparison_input`·`group_output` 주석은 동작과 무관하다

## 사소한 것(nit)

1. **상품·마트의 noindex가 서버 HTML의 `<head>`가 아니라 body에 있다**
   - 일반 UA와 Googlebot: Next 16의 스트리밍 메타데이터가 `<title>`·description도 body의 같은 자리에 넣는다. noindex는 그 바로 옆이라 Next가 제 메타데이터를 다루는 방식과 같다. JS 실행 뒤에도 body에 남는다(행사는 브라우저가 head로 옮긴다)
   - HTML만 읽는 봇(bingbot UA): Next가 메타데이터를 head에 넣는다. 상품의 noindex는 head에 들어갔지만 **마트의 noindex는 늦게 오는 덩어리(`S:1`) 안 body에 남았다**
   - 제안: 상품·마트는 `generateMetadata`에서 `robots: { index: false }`를 돌려준다. 두 화면의 `generateMetadata`는 이미 `cache`된 `loadProduct`·`loadStore`를 불러 API 조회가 늘지 않는다. 다만 마트의 "다른 지역이라 없음"까지 맞추려면 지역 상태도 읽어야 한다
   - Google이 body의 robots 메타를 따르는지는 확인하지 못했다(미확인)
2. **속도 상한이 암묵적인 `CI=true`에 기대고, 실행 흔적이 로그에 없다**
   - api-db 단계 `env`에 명시적인 변수를 두면(예: `CI: "true"` 또는 전용 변수) 워크플로만 읽고도 강제 여부를 알 수 있다
   - 또는 `CI_FORBID_SKIPS=1`일 때 `CI`가 없으면 실패하게 한다
3. **`test_thousand_products_speed`가 API 역할 대신 소유자 연결로 잰다**
   - 소유자는 RLS를 건너뛴다. 지금 정책은 모두 `app_api_all ... using (true)`라 실행 계획은 같다
   - 나중에 조건이 있는 정책이 생기면 이 테스트는 그 비용을 보지 못한다. 주석에 이 한계를 한 줄 적어 두면 좋다
4. **비활성 행사 422가 어느 행사인지 알려 주지 않는다**
   - 비활성 필터와 출처 라벨로 찾을 수 있다는 것은 확인했다(1절)
   - `details`에 행사 id를 넣고 검수 화면에서 행사 상세로 링크하면 한 번에 간다. 행사 계약을 바꾸지 않는다는 방침이 있으니 후속 판단으로 둔다

## 이전부터 있던 것

- HEAD는 프록시·CORS 목록(이번에 "API와 같다" 주석을 달았다)에 있다. 그런데 FastAPI GET 경로는 HEAD를 받지 않아, API를 직접 불러도 프록시를 거쳐도 405다. 이번 변경 전에도 같았다(80d9ebf의 `ALLOWED_METHODS`에 이미 HEAD가 있다). 목록에서 빼거나 API가 HEAD를 받게 할지 정하면 된다

## 확인하지 못한 것

- Google·Bing이 body에 있는 robots 메타를 색인에서 따르는지(nit 1)
- CI에서 `check_speed`의 단언 분기가 실제로 돌았는지. 로그로는 증명할 수 없고, GitHub가 `CI=true`를 넣는다는 문서상의 사실에 기댄다
- 공개 패널에서 오류가 난 뒤의 키보드 초점. 숨은 창에서 `requestSubmit`으로 실행해서 초점이 body로 갔는데, 실제 키보드 사용과 같은지 판단할 수 없어 결론을 내지 않았다
