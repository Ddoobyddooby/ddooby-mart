# T34 관심 상품·마트 독립 리뷰 결과 (claude-review)

대상: feat/T34-favorites 0bcfdf9 (기준 main 7d27d86, PR #67). 리뷰 worktree `ddooby-mart-auditfix-review`(detach). 저장소에 커밋·수정하지 않았다.

## 판정
- **조건부 통과. 반영 보류 없음.** 높은 심각도의 기능 결함, 데이터 손상, 가격 계산 오류, 보안 문제는 찾지 못했다
- 배포 전에 고치기를 권하는 것: 지적 1(중간). 고치면 재리뷰는 해당 파일만 보면 된다

## 지적

### 1. [중간] 마트 탭 목록이 스크립트가 붙기 전에는 보이지 않고, 스크립트가 실패하면 끝까지 보이지 않는다
- 위치: `apps/web/src/features/stores/store-list.tsx` — `top === null`이면 `<ul>`에 `invisible [@media(scripting:none)]:visible`
- 내용: 서버가 그린 마트 목록이 hydration과 저장소 읽기(최대 1초)가 끝날 때까지 `visibility: hidden`이다. 브라우저가 스크립트를 쓸 수 있는데 번들을 늦게 받거나 받지 못하면 목록이 숨겨진 채로 남는다. `visibility: hidden`이라 화면 낭독기에도 목록이 없다. main에서는 HTML이 오면 바로 보였다
- 재현:
  - (a) 스크립트 실패: dev 서버를 `127.0.0.1:3022`로 열면 Next dev가 교차 출처 dev 자원을 막아 hydration이 일어나지 않는다. `/stores?region=review`에서 `main ul`의 계산된 `visibility`가 `hidden`, 자식 3개. 화면에는 마트가 하나도 보이지 않는다(청크 로드 실패와 같은 상태)
  - (b) 느린 연결(운영 빌드 3023, CDP 지연 300ms·50KB/s, 캐시 끔): `main ul`이 약 3.0초에 생겼지만 7.6초까지 `hidden`이었다. 약 4.5초 동안 빈 화면
- 해제 조건이 아니라 권장: 스크립트와 무관하게 일정 시간 뒤 보이게 하는 CSS 대비(예: 1초 지연 `animation`으로 `visibility: visible`), 또는 처음부터 이름순으로 보이고 관심 마트를 정할 때 한 번만 바꾸기. 어느 쪽이든 "스크립트가 실패해도 목록이 보인다"를 확인

### 2. [낮음] 화면 동작을 막는 테스트가 없다
- 추가 테스트는 순수 함수와 저장소뿐이다(favorites·favorite-store·favorite-prices). 아래는 브라우저에서 내가 확인했지만 회귀를 막는 자동 테스트가 없다
  - 조회 실패 때 "가격 확인 불가"(useFavoritePrices의 priceOf가 error → unknown). 이것을 `none`으로 바꿔도 테스트는 통과한다(코드 읽기 기준. 컴포넌트 테스트가 없다)
  - 마트 탭의 대기·1초 시한·순서 고정, FavoriteMark가 순서·최저 표시를 바꾸지 않음
- 결함 주입에서 살아남은 2건(영향 낮음):
  - W5 `parseFavoritePrices`의 `o.product_id !== id` 검사 제거 → 통과. 가격이 있는 항목은 `item.id !== id` 검사가 같은 것을 잡으므로 실제 위험은 `UNAVAILABLE` 둘의 자리 바뀜뿐이다
  - W11 `createFavoriteFeed`의 `elapsed() < result.ttl` 제거 → 통과. 이 조건은 이름 갱신(describe)만 막는다. 가격 표시는 price-feed의 기한 처리가 따로 막는다(가격 노출 위험 없음)

## 중점별 확인
1. 저장
   - list-store.ts는 옛 basket-store 로직을 제네릭으로 옮긴 것과 같다(대조함). basket-store 테스트 9개 통과, 결함 주입 W1(실패를 done으로)·W2(실패 되돌림 생략)를 basket·favorite 테스트가 모두 잡았다
   - BasketList의 되돌리기 위치 계산(`position <`)·초점 이동이 옛 코드와 같다
   - 관심 목록: 50·20 한도(W7 잡음), 손상된 값 버림·개수 제한(W8 잡음), 되돌리기 자리(W3 잡음), 이름 갱신(W15 잡음), 가격 미저장(W12 잡음)
   - 브라우저: 가운데 상품 빼기 → 그 자리에 되돌리기 줄, 초점 이동 → 되돌리면 같은 자리·하트로 초점 복귀, 가격 유지. 두 탭: 다른 탭에서 빼기·다시 저장이 바로 반영
2. API
   - 5.24와 5.16의 값 일치: 같은 `_RegionPrices.summarize`로 계산. 검색 쪽 리팩터는 옛 계산(on_deal, regular, refresh_at)과 같음을 대조
   - 5.16 응답 무변경: contract:check 통과(OpenAPI·생성 타입이 HEAD와 같음). 검색 테스트 통과
   - id 로그·오류: 오류 문구에 id 없음, 422 detail은 loc·msg·type만(입력값 없음), 로그 테스트가 결함 A5를 잡음. 프록시·SW는 본문을 남기지 않고 SW는 POST를 다루지 않는다
   - no-store: 성공·오류 모두(A4 잡음). curl로 200 `cache-control: no-store` 확인
   - 조건부 가격 섞임·다른 지역·7일 경계·refresh_at(요청한 상품만, A1·A8 잡음)·비활성은 없음과 같음(A3 잡음)·지역 404(A9 잡음)
   - 비용: 쿼리 4개(지역·상품·일반가·행사). 행사 쿼리는 검색과 같은 지역 전체 선별이고 일반가는 요청한 ≤50개만이라 한도 없는 5.16 검색(무조건 검색 시 지역 전체 후보)보다 무겁지 않다. 5.23 한도 밖에 두는 것이 계약과 맞다
3. 화면(dev 3022, 운영 빌드 3023, 390·320px)
   - 다른 지역(dasan-jigeum): 세 상품 모두 "최근 가격 없음", 리뷰동 가격이 보이지 않음. 관심 마트는 "이 지역에 저장한 마트가 없어요" + "다른 지역에 1곳"
   - 조회 실패(lookup 차단): 관심 목록·홈 모두 "가격 확인 불가" + "가격을 불러오지 못했어요 / 다시 시도". "없음"이라고 하지 않음
   - 관심 마트: 상품 상세 마트별 가격 순서 다솜 900(최저)·가람 1,000·나래 1,050(관심 마트 하트) 그대로. 마트 탭은 나래마트가 맨 위
   - 오프라인(페이지에서 연결 끊김): 이름만, 금액 없음(`\d원` 없음), 오프라인 안내. 다시 연결되면 가격 다시 읽음
   - 320px: 상품·마트·홈·장바구니·설정·관심 목록 모두 가로 넘침 0
   - 설정: "관심 목록(상품 3개 · 마트 1곳)…" 표시
4. 결함 주입: API 12건 모두 잡힘, 웹 15건 중 13건 잡힘(살아남은 2건은 지적 2)

## 실행한 검증 (0bcfdf9)
- 웹: vitest 73파일 1287개 통과, typecheck·lint 통과
- API: ruff check·format, pyright 0 오류, pytest(격리 DB 59322) 2878 passed·441 skipped(TEST_SUPABASE_* 없는 Storage·Auth 검사. T34와 무관)
- contract:check 통과
- 결함 주입: 웹 15건(src/lib/consumer 테스트), API 12건(lookup·검색 DB 테스트). 매번 파일 원복, 작업 트리 변경 없음
- 브라우저: ego-browser, 격리 스택(DB 59322, API 8022, 웹 dev 3022·운영 빌드 3023). 공유 DB 54322, 3000·8000, 3012·8012, "t25 price check" 공간은 건드리지 않았다. 띄운 서버·DB·브라우저 공간은 모두 정리했다

## 미확인
- 서비스 워커가 주는 오프라인 화면의 `/favorites`(FavoritesView)·다른 화면의 "관심 … 보기" 입구: CDP 오프라인이 이 브라우저에서 SW의 fetch에는 적용되지 않아 실제 오프라인 화면을 띄우지 못했다. 코드만 읽었다
- 실기기(Android/iOS)·설치 PWA, CI
- docs/design/T34-favorites 캡처 23장은 하나하나 대조하지 않았다
- 저장이 막힌 브라우저(temporary) 화면 문구는 단위 테스트로만 확인


---

# T34 재리뷰 1회차 결과 (claude-review)

대상: feat/T34-favorites 234669e (0bcfdf9..234669e, 커밋 195b832). 바뀐 7개 파일만 봤다. 저장소에 커밋·수정하지 않았다.

## 판정
- **통과. 반영 보류 없음.** 지적 1·2 해결. 새 지적 없음

## 지적 1 (마트 탭 목록 숨김): 해결
운영 빌드(`next build` → `next start` 3023)에서 rAF마다 `main ul`의 계산된 visibility와 줄 순서를 기록했다. 관심 마트는 나래마트(이름순 둘째)

| 경우 | 기록 |
|---|---|
| 보통 연결 | 37ms 숨김(이름순) → 336ms 보임: 나래♥·가람·다솜. 이름순이 보인 적 없음 |
| 청크 차단(`_next/static/chunks/*.js` 막음, SW 없음) | 49ms 숨김 → **1403ms 보임: 가람·나래·다솜(이름순)**, 그대로 유지 |
| 스크립트 늦게 옴(청크마다 4초 지연, 마지막 청크 8.1s) | 4ms 숨김 → **1086ms 보임(이름순)** → 8085ms hydration 뒤에도 순서 그대로 가람·나래♥·다솜(하트만 붙음). 첫 줄 링크 바뀌지 않음 |
| 화면 전환(홈 → 마트 탭) | 428ms 숨김 → 452ms 보임: 나래♥ 맨 위. 이름순이 보이지 않음 |

- 빌드 CSS: `animate-[appear_0s_1s_backwards]{animation:0s 1s backwards appear}`, `@keyframes appear{0%{visibility:hidden}}` 확인. 줄임 동작(reduced-motion)으로 animation을 끄는 전역 규칙이 없어 관심 마트를 올리는 동작이 사라지는 경우도 없다
- 코드: useLayoutEffect가 `state`가 바뀔 때 계산된 visibility로 "이미 보였는지"를 보고 fixTop이 한 번만 정한다. hydration이 1초 뒤면 server snapshot(loading) 첫 실행에서 shown=true라 빈 집합으로 고정된다. 위 기록과 맞다
- 참고(지적 아님): CDP의 느린 연결 흉내는 이 브라우저에서 캐시·SW를 우회하지 못해 무효였다. 그래서 "느린 연결"은 청크를 4초씩 늦추는 로컬 프록시(3024, SW 막음, HTML의 청크 주소에 캐시 우회 표시)로 재현했다

## 지적 2 (테스트 공백): 해결
- 결함 주입 6건 모두 잡힘: W5(product_id 순서 검사 제거), priceIn error→none, unreadable→unavailable, fixTop 보인 뒤 재정렬·두 번 정함·읽는 중에 정함
- W11을 그대로 두는 판단은 동의한다(이름 갱신만 막음)
- 효과 연결(useLayoutEffect·CSS)은 여전히 컴포넌트 테스트가 없지만 위 브라우저 기록으로 확인했다. 남은 지적으로 두지 않는다

## 바뀐 파일 회귀
- use-favorite-prices: priceIn 분리 뒤에도 관심 목록이 정상 가격("900원부터·행사 중"), 조회 차단 시 "가격 확인 불가 + 가격을 불러오지 못했어요", 오프라인에서 금액 없음
- 웹 vitest 73파일 1290개 통과, tsc·eslint 종료 0, next build 종료 0

## 실행한 검증
- 위 표와 회귀 확인. 격리 스택(DB 59322, API 8022, 운영 빌드 3023, 지연 프록시 3024). 공유 DB 54322, 3000·8000, 3012·8012, "t25 price check"는 건드리지 않았다. 띄운 서버·프록시·DB·브라우저 공간 모두 정리

## 미확인
- 실제 느린 모바일망·실기기
- 1회차의 미확인(SW 오프라인 화면의 /favorites, CI, 캡처 대조)은 그대로

