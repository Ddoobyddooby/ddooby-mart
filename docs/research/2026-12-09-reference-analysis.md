# 레퍼런스 분석: 동네마트 · Vivino (2026-12-09)

각 항목에 **관찰**(파일·응답에서 직접 본 것)과 **추정**(판단)을 구분해 적는다.

## 1. 동네마트 (https://dongnemart.com/)

분석 범위: 첫 페이지 HTML, `/main.js?v=168`, 공개 JSON 3개를 받아 읽음. 로그인 기능 · 서버 코드는 보지 않음.

### 가격 데이터

- **관찰** `/data/chamga-<시도>.json` — 한국소비자원 **참가격** 자료. 상품 번호 → 표준 상품명
  (예: `"224": "서울우유 흰우유(1L)"`) 과 마트별 가격. 서울 자료 기준일 `2026-11-20`.
- **관찰** `/data/basket-deals.json` — 마트별 이번 주 행사 상품.
  행 형식 `[마트코드, 상품명, 행사가, 정가, 날짜]` (예: `["hp","꽃보다 오징어 160g",12950,25900,""]`, `hp`=홈플러스).
- **관찰** `/data/near.json` — 마트 브랜드 목록(코드, 이름, 색, 분류, 로고).
- **관찰** 첫 화면 HTML에 "쿠팡보다 싼 상품 6개 · 최대 41% 저렴"이 미리 그려져 있고, 하단에 쿠팡 파트너스 고지가 있다.
- **추정** 쿠팡 가격은 서버에서 쿠팡 파트너스 API로 받아 미리 계산한다. 컬리 가격은 다루지 않는다.

### 상품 이름 맞추기 (`chgMatch`)

- **관찰** 품목 이름에서 괄호를 지우고 2자 이상 낱말로 나눈 뒤, 낱말이 가장 많이 겹치는 참가격 상품을 고른다.
  같으면 이름이 짧은 상품. 겹친 낱말이 절반 미만이면 "못 찾음".
- **관찰** '장보기 최저가': 내 목록 품목을 참가격 상품에 맞추고, 시·도(+구) 마트마다 합계를 내서
  "많이 있는 곳 → 합계 싼 곳" 순으로 5곳을 보여준다.
- **시사점** 용량 단위(g, L, 개입) 환산이 없다. 우리 앱은 용량을 따로 파싱해 단위 가격으로 비교해야 한다.

### 수익 모델 (관찰)

구글 애드센스 자동 광고 + 쿠팡 파트너스 제휴 링크.

## 2. Vivino (Android `vivino.web.app` 2026.49.0)

분석 범위: 연결된 폰(SM-A166L)에서 APK 4개(base + arm64 · ko · xxhdpi split)를 받아
파일 목록과 DEX 문자열을 읽음. **디컴파일은 하지 않음** (REA JADX 미설정).
암호화된 모델 파일은 받지도 풀지도 않았다.

### 인식 구성

- **관찰** 네이티브 라이브러리: `libbarhopper_v3.so`(ML Kit 바코드), `libtask_vision_jni.so`,
  `libtensorflowlite_jni.so`, `libtensorflowlite_gpu_jni.so`(TFLite + GPU).
- **관찰** APK 안 모델: `mlkit_barcode_models/*`, `mlkit_odt_localizer/*`(물체 위치 잡기).
  ML Kit 글자 인식(text-recognition) 의존성.
- **관찰** 실행 중 내려받는 자체 모델 주소:
  `images.vivino.com/android/label_detection_fp32.tflite.enc`(라벨 찾기),
  `images.vivino.com/android/shelf_label_yolo.tflite.enc`(**진열대 가격표** 찾기, YOLO).
- **관찰** API 호스트 `https://api.vivino.com/v/9.x.x/...`.
- **추정** 라벨 위치 찾기 · 가격표 찾기 · 글자 읽기는 기기에서 하고, "어떤 와인인지" 매칭은 서버에서 한다. (미확인 — 디컴파일 필요)

### 화면 흐름 (리소스 이름으로 본 것)

- `activity_vivino_camera`, `camera_bottom_controls` — 카메라 화면
- 앞 라벨 → 뒤 라벨 추가(`add_wine_back_label*`, `AddOrRetakeBackLabel`)
- 인식 실패 → 검색(`activity_scan_failed_search`)
- 최근 스캔 목록(`fragment_recent_scans`)
- 와인 리스트 통째 스캔(`wine_list_scanner_grouping_threshold_percentage`)

## 3. 우리 앱에 가져올 것

1. 인식은 **바코드 → 사진 인식 → 검색** 순서로 떨어지게.
2. 사진 한 장에서 **상품 + 가격표**를 같이 읽어 마트 가격 입력을 없앤다.
3. 상품명 매칭은 동네마트식 낱말 겹치기로 시작하고 **용량 단위 환산**을 더한다.
4. 최근 스캔 기록을 남긴다.

## 남은 확인 거리

- Vivino 매칭 요청의 형태(이미지 업로드 vs 특징값) — REA JADX 설정 후 디컴파일로 확인 가능
- 쿠팡 파트너스 API 사용 승인 조건
- 참가격 공공데이터 API의 갱신 주기와 품목 범위
