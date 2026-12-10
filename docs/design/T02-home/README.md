# T02 홈 시안 — 채택안 B (가격 목록 중심)

> 원본: Codex 디자이너 `.codex-out/T02-image.md`, `.codex-out/T02-design/` (2026-12-10 KST, 기준 `347b893`, SPEC §3–6, 세로 390×844 px).
> 사용자가 **B안**을 골랐다(2026-12-10). A안(특가 한 상품 중심)은 채택하지 않아 여기에 넣지 않았다.
> 다른 PC에서도 기준 시안을 볼 수 있게 T02(claude-1)에서 B안·공통 상태만 복사했다.

| 이미지 | 시안 의도 |
| --- | --- |
| [B. 가격 목록 중심](B-price-list.png) | 상단 카테고리로 바로 이동할 수 있고, 오늘 특가 세 건의 금액을 오른쪽에 맞춰 빠르게 훑을 수 있다. 행마다 규격과 출처가 따라온다. 목록 상단의 기준일은 목록 전체에 적용한다. |
| [미지원 지역 상태](state-unsupported-region.png) | 공통 상태 예시. 본문에 `데이터 없음`과 `지역 다시 선택`을 표시한다. 예시에서는 현재 지역의 특가와 최근 조회 목록을 숨긴다. |

다산동 지금지구를 기본 지역으로 표시한다. 상단에 지역 변경과 설정, 하단에 홈 / 가격비교 / 가격 체크 / 할인 / 마트를 배치했다. 탭 의미는 아이콘과 라벨로 전하고 홈 선택 상태에는 굵은 라벨과 상단선을 사용했다. 접근성 레이블은 지역·설정 같은 아이콘 조작에 적용할 기준이며, 정적 PNG에서 키보드·스크린리더 동작은 검증할 수 없다.

## 가격 예시

화면의 상품·마트·전단지·가격은 시안을 위한 **가상 데이터**다.

- 국산 신선 특란 10개입의 행사 가격은 3,990원이고, 출처는 지금마루마트 전단지, 기준일은 2026.12.10이다.
- 지금지구의 확인된 3곳에서 동일 상품·규격을 기준일에 각각 4,590원, 4,990원, 5,390원에 관측했다고 가정했다. 일반 판매가 산술평균 4,990원 대비 `(4,990 − 3,990) / 4,990 × 100 ≈ 20.04%` → 시안 표기 `일반 판매가 평균 대비 20% 저렴`, `확인된 3곳`. 정수 반올림은 시안 표기 결정이다. 구현에서는 이 비율을 서버 계산값으로 받는다고 보고 목 데이터에 `"20"`으로 둔다(웹은 계산하지 않음).
- 햇양파와 흰우유는 가상 전단지 가격과 출처만 표시한다. 비교 결과는 첫 상품에만 있다.

## 서체·아이콘 출처

- 서체: Pretendard Variable 1.3.9, SIL Open Font License 1.1 — [라이선스](https://github.com/orioncactus/pretendard/blob/v1.3.9/LICENSE). 구현은 npm `pretendard@1.3.9`의 dynamic-subset CSS를 번들에 포함해 self-host한다(외부 CDN 없음).
- 아이콘: Lucide(시안은 `lucide-static` 0.468.0, 구현은 `lucide-react`). Lucide 아이콘 ISC, Feather 유래 아이콘 MIT — [라이선스](https://github.com/lucide-icons/lucide/blob/0.468.0/LICENSE). 사용 이름: `map-pin`, `settings-2`, `search`, `chevron-down`, `chevron-right`, `house`, `arrow-left-right`, `scan-barcode`, `tag`, `store`, `carrot`, `beef`, `milk`, `wheat`, `egg`, `arrow-down`.

## 구현 스크린샷 (T02, `impl/`)

2026-12-10 `pnpm web:dev`(포트 3001)에서 ego lite 브라우저로 캡처. 리뷰 반영 후 `home-390`, `unsupported-region-390` 다시 캡처(빈 상태 제목 y≈260, 시안 y≈267).

| 파일 | 화면 |
| --- | --- |
| [impl/home-390.png](impl/home-390.png) | 홈 390×844 — B안 비교용 |
| [impl/unsupported-region-390.png](impl/unsupported-region-390.png) | `/?region=unsupported-example` 미지원 지역 빈 상태 |
| [impl/events-390.png](impl/events-390.png) | 할인 탭(자리 표시), 선택 탭 표시 |
| [impl/search-focus-390.png](impl/search-focus-390.png) | Tab 키로 검색창 포커스 — 포커스 링 |
| [impl/home-1280.png](impl/home-1280.png) | PC 폭 1280 — 가운데 480px 열로 깨지지 않는지 확인 |
| [impl/focus-last-recent-390x810.png](impl/focus-last-recent-390x810.png) | 리뷰 S2 수정: 390×810에서 Tab만으로 마지막 최근 조회 행에 도달, 행과 포커스 링이 하단 탭 위에 보임 |
| [impl/focus-last-recent-390x844.png](impl/focus-last-recent-390x844.png) | 같은 확인, 390×844 |
| [impl/long-price-320.png](impl/long-price-320.png) | 리뷰 S2 수정: 320px에서 최대 길이(40자리) 금액이 쉼표 뒤에서 줄바꿈, 가로 넘침 없음 (DOM에 값을 대입해 확인) |
