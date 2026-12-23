# T23 상품 상세·가격 비교 시안
2026-12-23 KST · codex-design · 선택 전 후보

## 선택 기준
- [A 모바일](T23-design/A-base-390.png) · [A 데스크톱](T23-design/A-base-1280.png) — 상단에 일반가 요약을 두고 마트별 일반가, 행사, 조건부, 다른 상품, 지난 기록을 이어 읽는다. 데스크톱은 다른 상품을 오른쪽에 둔다. 탭을 몰라도 모든 가격을 발견할 수 있지만 모바일에서 다른 용량까지 스크롤이 길다.
- [B 모바일](T23-design/B-base-390.png) · [B 데스크톱](T23-design/B-base-1280.png) — 모바일은 일반가, [행사·조건부](T23-design/B-deals-390.png), [다른 상품](T23-design/B-other-390.png)으로 나눈다. 지난 기록은 일반가 맨 아래에 둔다. 데스크톱은 상품 요약, 일반가, 행사를 세 열에 펼친다. 원하는 비교로 빨리 이동할 수 있지만 모바일에서 할인 조건은 탭을 눌러야 보인다.
- **B 추천**. 검색 직후 일반가 3곳을 먼저 비교하고, 다른 용량의 단위가격을 보려면 행사 6건을 지나지 않고 한 번에 이동할 수 있다. 행사만 있는 경우에는 탭 없이 바로 보여 준다.

## 요청 요약과 출처
T21 홈 B의 민트색 헤더, 녹색 구분선, 오른쪽 가격 정렬, T22 검색의 상품 표시를 유지해 두 배치를 제작했다. 일반가에 행사·조건부·다른 상품·지난 가격을 합산하지 않는다. 2,980원, 3,180원, 3,380원의 평균은 3,180원이다. 중량이 다른 양파는 100g당 1,800원, 1,900원, 2,000원 순으로 정렬한다. 판매량과 총액을 함께 적었다.

기준은 ddooby-mart-claude-2의 TASKS T23, API 계약 5.17, SPEC F-03과 BR-003~007·013·014·016, 본 저장소 docs/design/T21-home 및 T22-search 캡처다. 지역·상품·브랜드·점포·관측 기록은 가상 예시다. 내부 assets/T21-home-src에서 SVG와 하단 탐색 스타일, Pretendard 1.3.9 및 OFL 라이선스를 가져와 적용했다. 외부 서비스 이미지와 실데이터는 사용하지 않았다.

## 파일과 재현
모두 [T23-design](T23-design/) 안에 있다. A와 B 각각 아래 8장에 B 탭 2장을 더해 총 18장이다.

| 상태 | A | B |
|---|---|---|
| 일반가 3곳 | A-base-390.png | B-base-390.png |
| 데스크톱 | A-base-1280.png | B-base-1280.png |
| 일반가 1곳 | A-one-390.png | B-one-390.png |
| 행사만 | A-promo-390.png | B-promo-390.png |
| 지난 가격만 | A-past-390.png | B-past-390.png |
| 가격 없음 | A-empty-390.png | B-empty-390.png |
| 규격 없는 양파 | A-fresh-390.png | B-fresh-390.png |
| 긴 상품명 | A-long-320.png | B-long-320.png |
| 추가 탭 | 한 화면에 포함 | B-deals-390.png, B-other-390.png |

원본은 index.html, style.css, detail.js, icons.js, PretendardVariable.woff2, Pretendard-LICENSE.txt다. index.html?v=B&s=base에서 v는 A 또는 B, s는 파일명의 상태다. Chrome과 playwright-core가 있는 환경에서 이 폴더의 node render.cjs로 다시 캡처한다.

Chrome에서 전체 18개 화면의 가로 넘침 없음, 한 곳과 빈 상태 평균 생략, 기본 B 모바일 탭 전환, 표시된 더 보기 클릭 후 네 번째 행 노출을 확인했다. 전체 길이 캡처를 위해 하단 메뉴를 문서 끝에 두었다. 지역 선택과 하단 메뉴는 모양만 제시한다. 실기기와 API 연동은 확인하지 않았다.
