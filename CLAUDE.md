# ddooby-mart 작업 규칙

마트 상품 사진 → 인식 → 쿠팡 · 컬리 · 주변 마트 가격 비교 Flutter 앱. 개요는 [README.md](README.md),
정한 것과 열린 질문은 [docs/product-brief.md](docs/product-brief.md).

## 규칙

- **API 키 · 비밀값을 앱 코드에 넣지 않는다.** 쿠팡 파트너스, 이미지 인식 등 키가 필요한 호출은 중계 서버를 거친다.
  이유: APK는 쉽게 풀린다 (Vivino APK에서 API 주소를 문자열로 뽑아낸 것과 같다).
- **컬리 등 공개 API가 없는 몰은 직접 크롤링하지 않는다.** 이유: 이용약관 위반, 공개 · 수익화 단계에서 문제가 된다.
- **레퍼런스(Vivino, 동네마트)는 구조와 흐름만 참고한다.** 코드, 모델 파일, 이미지, 문구를 가져오지 않는다.
- **설계가 확정되기 전에는 앱 코드를 만들지 않는다.** 확정된 설계는 `docs/superpowers/specs/YYYY-MM-DD-<주제>-design.md`.
- 레퍼런스 분석 결과는 `docs/research/` 에 날짜를 붙여 남기고, 관찰과 추정을 구분해 적는다.

## 환경

- Flutter: Homebrew cask (`brew install --cask flutter`).
- Android SDK: `~/Library/Android/sdk` (adb: `platform-tools/adb`). 테스트 폰: Galaxy SM-A166L.
- iOS 빌드는 아직 불가 — 전체 Xcode가 설치되어 있지 않다.
- 레퍼런스 앱 분석은 REA를 쓴다. 분석용 임시 파일은 저장소 밖에 둔다.
