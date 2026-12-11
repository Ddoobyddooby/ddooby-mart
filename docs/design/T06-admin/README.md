# T06 관리자 지역·마트·카테고리 화면 (웹)

시안 없음. T02 B안 색·글꼴과 T05 관리자 레이아웃을 그대로 쓴다. 계약은 claude-main T06 공통 계약 + 보완(최종, 2026-12-11).

## 화면

| 경로 | 내용 |
|---|---|
| `/admin` | 관리 메뉴(지역·마트·카테고리) 카드. 관리자 화면 공통 탐색(홈·지역·마트·카테고리, 현재 위치 `aria-current`+밑줄) |
| `/admin/regions` | 지역 목록·등록·이름 수정·비활성화/재활성화 |
| `/admin/stores` | 마트 목록(지역 필터 `?region_id=`)·등록(활성 지역만 선택)·이름·주소 수정·비활성화/재활성화 |
| `/admin/categories` | 카테고리 목록·등록·이름·기준량·정렬 수정·비활성화/재활성화 |

- 목록: `?active=true|false` 필터(링크), 서버가 정한 순서 그대로, 커서 '더 보기'(다음 쪽을 이어 붙임)
- 등록·수정은 목록 안에서 펼치는 폼. 수정 폼은 바뀐 필드만 보낸다. 생성 후 바꿀 수 없는 값(코드·마트 지역·기준 단위)은 읽기 전용으로 보여 준다
- 비활성화·재활성화는 브라우저 `confirm()` 대신 행 안의 확인 영역(포커스 이동, Esc로 취소, 닫히면 누른 버튼으로 포커스 복귀). 삭제는 없다
- 상태는 색 외에 글자·아이콘 배지(활성/비활성)와 흐린 제목으로도 표시
- 마트 주소: 공백뿐이면 지움(`address: null`), 등록 때는 생략
- 기준량은 문자열 그대로 주고받고 표시는 `formatDecimal`(천 단위 구분만, 산술 없음) + 단위(g·mL·개)

## 변경 방식 (claude-main 승인 2026-12-11)

서버 액션(`apps/web/src/app/admin/catalog-actions.ts`) → 서버에서 FastAPI 호출.

- 근거: Next.js 서버 액션이 Origin을 확인(CSRF), 토큰이 브라우저 JS에 없음, 필드 오류·진행 상태를 한 방식으로 표시, T05 로그인과 같은 방식
- 호출 규칙은 같은 출처 프록시와 같은 공통 함수(`lib/api-proxy.ts`)를 `lib/admin/api.ts`가 재사용: `/api/v1/admin/*` 경로만(`buildUpstreamUrl`·`isAdminPath`), 토큰은 `upstreamAccessToken`, 헤더 최소 전달(`buildUpstreamHeaders`), `cache: no-store`, `redirect: manual`, 시간 제한
- 서버 액션은 공개 엔드포인트라 자원 이름·id(uuid)·본문을 모두 다시 검증한다(PATCH는 허용 필드만, 변경 불가 필드 거부)

## 오류 표시

| 응답 | 화면 |
|---|---|
| 409 `CONFLICT` (`loc ["body","code"]`·`["body","name"]`) | 해당 필드 옆 문구(마트 이름: "이 지역에 같은 이름의 마트가 있어요(비활성 포함). 지점명으로 구분해 주세요.") |
| 422 `VALIDATION_ERROR` (`loc ["body", 필드]`) | 필드 옆 한국어 문구(API 영어 message는 쓰지 않음). 비활성·없는 지역 → 지역 선택 옆 |
| 필드 없는 409·422, 404 | 폼 위 문구(404: 목록 새로 고침 안내) |
| 401 | 로그인 화면(`next`=그 목록) |
| 403 | 권한 없음 문구(목록 화면은 권한 없음 화면) |
| 네트워크 오류·5xx·계약과 다른 응답 | "지금은 저장할 수 없어요…" |

오류가 나면 첫 오류 필드(없으면 폼 위 문구)로 포커스, 필드를 고치면 그 필드 오류는 바로 지운다.

## 구현 캡처 (`impl/`, 2026-12-11, `next start` + 계약 목 API)

| 파일 | 내용 |
|---|---|
| `admin-home-390.png` · `admin-home-1280.png` | 관리 메뉴 |
| `regions-390.png` · `regions-1280.png` | 지역 목록 |
| `stores-390.png` · `stores-1280.png` | 마트 목록(비활성 배지, 지역 필터) |
| `categories-390.png` · `categories-1280.png` | 카테고리 목록(기준량 표시) |
| `stores-create-error-390.png` · `stores-create-error-1280.png` | 빈 등록 → 필드 오류 |
| `stores-conflict-390.png` | 같은 지역 같은 이름 → 409 필드 오류 |
| `stores-confirm-390.png` | 비활성화 확인 영역 |
| `categories-edit-390.png` · `categories-edit-1280.png` | 수정 폼(코드·기준 단위 읽기 전용) |
| `regions-network-error-390.png` | API 중단 중 저장 → 폼 위 오류 |

목 API는 계약대로 답하는 저장소 밖 스크립트(메모리 저장, 커서·409·422·404)이고 세션은 서명 없는 가짜 쿠키다. 실제 FastAPI(claude-2 T06 API)와의 통합 확인은 미확인 — claude-main 안내에 따라 진행.
