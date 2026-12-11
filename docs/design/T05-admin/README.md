# T05 관리자 로그인 화면 (웹)

시안 없음. T02 B안의 색·글꼴·shadcn 컴포넌트를 그대로 쓴 단순 화면이다. 소비자 하단 탭이 없는 별도 레이아웃(`apps/web/src/app/admin/layout.tsx`).

## 화면과 동작

| 경로 | 상태 | 동작 |
|---|---|---|
| `/admin` | 세션 없음·토큰 거부(API 401) | `/admin/login`으로 이동(원래 경로는 `next`, 내부 `/admin` 경로만 허용) |
| `/admin` | API 403 | "권한 없음" + 다른 계정으로 로그인(로그아웃) · 홈으로 |
| `/admin` | API 200 | "관리자: {display_name}" (null이면 "관리자") |
| `/admin` | API 닿지 않음·계약과 다른 응답 | "관리자 확인 불가" + 다시 시도 |
| `/admin/login` | 이미 관리자 | `next`로 이동 |
| `/admin/login` | 로그인 실패 | 일반 문구 "이메일 또는 비밀번호를 확인해 주세요."(계정 존재 여부 비노출), 429는 잠시 후 안내 |

- 로그인·로그아웃은 서버 액션(Next.js가 Origin 확인). 세션 쿠키는 httpOnly. 브라우저용 Supabase 클라이언트는 쓰지 않는다
- 응답은 `Cache-Control: no-store`, `X-Robots-Tag: noindex, nofollow`, `<meta name="robots" content="noindex, nofollow">`

## 공개 전 점검 (리뷰 S2-2, 2026-12-11 — 코드 수정 없음)

- 로그인은 서버 액션이 Supabase Auth를 부르므로, Supabase의 IP별 로그인 제한(로컬 `auth.rate_limit.sign_in_sign_ups` 5분당 30회)은 **사용자 IP가 아니라 웹 서버 IP**로 센다(추정, 공유 Auth를 막지 않으려고 실측 안 함). 그래서
  - 한 사람이 실패를 반복하면 같은 웹 서버를 거치는 모든 관리자 로그인이 429가 될 수 있다(가용성)
  - 공격자 IP별 제한은 없고, 웹 서버 인스턴스가 늘면 한도도 늘어난다. 2단계 인증 전까지는 이 제한과 비밀번호 12자가 방어의 전부다
- 공개 배포 전에 하나 이상 적용할 후보
  - 앱 수준 제한: 서버 액션에서 배포 플랫폼이 보증하는 클라이언트 IP 헤더와 이메일 기준으로 실패 횟수를 센다
  - Supabase Auth CAPTCHA(`auth.captcha`, `signInWithPassword`의 `captchaToken`)
  - 2단계 인증(TOTP) 일정을 공개 전으로 확정
- 운영 Supabase의 rate limit 기준 IP는 배포 환경에서 확인한다

## 구현 캡처 (`impl/`, 2026-12-11, `next start` + 계약 목 API)

| 파일 | 내용 |
|---|---|
| `login-390.png` · `login-1280.png` | 로그인(세션 없이 `/admin` 접근 → 이동) |
| `login-error-390.png` | 실제 로컬 Supabase Auth에 없는 계정 → 일반 오류 문구, 이메일 유지·비밀번호 비움 |
| `login-focus-email-390.png` | 키보드 Tab 포커스 링 |
| `forbidden-390.png` · `forbidden-1280.png` | API 403 |
| `admin-home-390.png` | API 200 자리 표시 |

목 API는 계약(401 `UNAUTHORIZED`·403 `FORBIDDEN`·200 `{user_id, display_name}`)대로 답하는 저장소 밖 스크립트이고, 403·200 캡처의 세션은 서명 없는 가짜 쿠키다(웹은 토큰을 검증하지 않고 API에 넘기기만 하므로). 실제 FastAPI·관리자 계정 통합 확인은 미확인.

## 통합 확인 캡처 (2026-12-11, 실제 FastAPI `feat/T05-api-admin-auth` 8262157 + 로컬 Supabase Auth)

| 파일 | 내용 |
|---|---|
| `integration-admin-390.png` · `integration-admin-1280.png` | `pnpm admin:create`로 만든 관리자 로그인 → `/admin` "관리자: 이름" |
| `integration-inactive-390.png` | 로그인 상태에서 `admin_users.active=false` 후 새로고침 → 권한 없음 |
| `integration-forbidden-390.png` · `integration-forbidden-1280.png` | Admin API로 만든 비관리자 Auth 사용자 로그인 → 권한 없음 |

테스트 계정·`admin_users` 행·임시 API 로그인 역할은 확인 뒤 지웠다(행 수 0 확인).
