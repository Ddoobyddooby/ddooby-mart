# T21 소비자 홈 후보
2026-12-22 KST · docs/T21-home-design · 3c339c3 · 선택 전 시안

## 요청과 의도
T02 채택 B의 그린 지역·설정 영역, 검색, 네 카테고리, 오늘 특가 목록, 최근 조회와 5탭을 유지했다. A는 오른쪽 총액과 단위가격을 정렬하고 조건·출처·기간을 한 줄로 모아 최근 두 건까지 첫 화면에 보여 준다. B는 조건과 행사 기간 아래에 출처를 명시하고 최근 조회는 스크롤로 본다. 데스크톱은 A를 두 열로 펼쳤다.

## 파일
모두 assets/T21-home-src/ 아래에 있다.

- compare.png (874×936) 두 안 비교
- A.png, B.png (390×844) 첫 화면. A-full.png, B-full.png는 탭을 콘텐츠 끝으로 옮긴 전체 보기
- region.png → region-other.png → unsupported.png (각 390×844) 기본 선택, 미지원 예시동 선택, 데이터 없음과 재선택
- empty.png (390×844) 지원 지역에서 특가와 최근 조회가 모두 빈 상태
- desktop.png (1280×900)
- index.html 직접 작성한 HTML/CSS/JS 및 인라인 SVG. 쿼리 ?A, ?B, ?region, ?region-other, ?unsupported, ?empty로 열기
- PretendardVariable.woff2 및 Pretendard-LICENSE.txt (npm pretendard 1.3.9, SIL OFL 1.1)
- render.cjs 로컬 재현용. 이 폴더에서 mkdir -p .tools 후 npm install --prefix .tools --ignore-scripts playwright-core@1.58.2 실행 후 node render.cjs 실행. 설치된 Chrome 필요

## 출처와 검증
프로젝트 docs/design/T02-home의 README, B-price-list, impl/home-390 및 apps/web/src/mocks/home.ts 기반 합성 예시. 상품·마트·기간·전단지·조건은 실제 판매 정보가 아니다. 2026.12.22 기준 표시 기간은 마지막 날 포함 예시. 특란 3,990원/10개, 회원 양파 2,490원/kg, 묶음 우유 3,960원/1,800mL 기준 각각 399원/개, 249원/100g, 220원/100mL. 일반·조건부 가격을 문구로 구별하고 최저가·마트 간 순위·할인율 추정은 생략했다.

Chrome 159.0.8154.113에서 320×844 및 390×844 각 6화면, 1280×900 홈 1화면 확인. 가로 넘침, 요소 내부 1px 초과 넘침, 너비 또는 높이 44 CSS px 미만 버튼 각 0건. 끝까지 스크롤하면 A/B 최근 조회 아래와 고정 탭 사이 약 22px. 지역 버튼 → 예시동 선택 → 미지원 → 지역 다시 선택 → 지금지구 → A 경로 클릭 확인. 지역 선택 외 버튼은 시각 예시다. 실제 API·저장·기기·스크린리더·긴 실데이터·확대 환경은 확인 필요.
