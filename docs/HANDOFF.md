# 작업 인계

[인계 절차](WORKFLOW.md) 3.2절 · [태스크 현황](TASKS.md) · [실행 환경](DEVELOPMENT.md) · [회고 목록](learning/README.md)

진행 중인 태스크별로 아래 구역을 한 개씩 유지한다. 비어 있는 값은 `확인 필요`, 해당 사항이 없으면 `없음`으로 구분한다. 이 문서만으로 다른 PC의 작업 중단이나 Git 전송을 판단하지 않는다.

## 전체 · 다른 PC로 이동 (2026-12-31)

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-31 KST · 인계 claude-main(기존 macOS PC) → 인수 예정 claude-main(다른 PC) |
| 기준 커밋 | main `ac31e6a` + 이 문서를 넣은 PR. main CI 5개 성공 |
| 진행 중 구현 | 없음. 열린 구현 PR, 미전송 커밋, stash 없음. 새 작업은 `origin/main`에서 새 브랜치로 시작한다 |
| 최근 완료 | T32·T33 장바구니([#65](https://github.com/Ddoobyddooby/ddooby-mart/pull/65)), R01-A 배포 전 보강([#66](https://github.com/Ddoobyddooby/ddooby-mart/pull/66)), T34 관심 상품·마트([#67](https://github.com/Ddoobyddooby/ddooby-mart/pull/67)) |
| 리뷰 담당 | 당분간 claude-review(사용자 결정). 구현하거나 조율한 탭은 그 태스크를 리뷰하지 않는다 |

### Git으로 옮겨지지 않는 것 (기존 PC 로컬 전용)

- 로컬 DB: 관리자 계정 1개와 인증 앱 등록, 지역 1개, 카테고리 8개. 마트·상품·가격은 아직 없다. 새 PC에서는 관리자를 새로 만들고 인증 앱을 다시 등록한다.
- `apps/web/.env.local`, `apps/api/.env`: 새 PC에서 새로 만든다. 값은 이 문서, 커밋, 대화에 적지 않는다.
- 두 PC의 로컬 DB는 서로 맞춰지지 않는다. **실제 마트와 가격은 한 PC에서만 입력한다.**

### 새 PC 준비 순서

명령의 근거와 자세한 설명은 [DEVELOPMENT](DEVELOPMENT.md)에 있다.

1. 저장소가 이미 있으면 `git status --short --branch`, `git worktree list`, `git stash list`로 남은 작업부터 확인한다. 남은 작업이 있으면 버리지 말고 사용자에게 묻는다. 그다음 `git switch main`, `git pull --ff-only`.
2. Docker를 켜고 `corepack enable pnpm`, `pnpm install`, `pnpm api:sync`, `pnpm db:start`.
3. 예전 로컬 DB가 남아 있는 PC라면 `pnpm exec supabase migration list --local`로 빠진 migration을 확인하고 `pnpm exec supabase migration up --local`로 적용한다. Auth 설정도 바뀌었으므로 `pnpm db:stop`, `pnpm db:start`로 다시 켠다. `db:reset`은 자료와 계정을 지우므로 사용자 요청 없이 쓰지 않는다.
4. API 로그인 역할을 만들고(DEVELOPMENT 3절 "DB 스키마·역할") [.env.example](../.env.example)로 환경 파일 두 개를 만든다. `INTERNAL_API_KEY`는 32자 이상으로 두 파일에 같게 둔다. 예전 파일의 `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`는 `SUPABASE_PUBLISHABLE_KEY`로 바꾼다.
5. 관리자 계정이 없으면 사용자가 터미널에서 직접 `pnpm admin:create --email <이메일> --display-name <이름>`을 실행한다. 비밀번호는 대화에 적지 않는다.
6. `pnpm web:build` 뒤 서버 두 개를 각각 켠다.
   - `apps/api`에서 `uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000`
   - `apps/web`에서 `pnpm exec next start -H 127.0.0.1 -p 3000`
7. `http://127.0.0.1:8000/health/ready`가 200인지, 홈·`/favorites`·`/admin/login`이 열리는지, 지역 1개와 카테고리 8개가 있는지 확인한다. 이어서 사용자가 관리자 로그인과 인증 앱 등록을 마친다.

2027-01-01 Windows 11 PC에서 claude-main이 이 순서를 마쳤다(관리자 생성과 인증 앱 등록 포함). Windows에서 다른 점은 [DEVELOPMENT 2.1절](DEVELOPMENT.md)에 있다.

### 다음 행동

- 사용자: 전단지나 매장 가격표를 구해 **마트 2곳 이상에 같은 상품의 가격**을 관리자 화면에 입력한다. 입력이 끝나면 함께 가격 비교, 장바구니 합계, 관심 목록, 휴대폰 화면, 로그인한 검수 화면(390px)을 확인한다.
- 사용자 준비물: T28에 쓸 실제 마트 2~3곳의 이름과 주소, T20에 쓸 사진 3장과 OpenAI 키(아래 T20), 참가격·KAMIS 키(아래 T18-F, 선택).
- 순서: T20 2단계 → Q02 → T30. 실제 마트 정보가 있으면 T28은 먼저 할 수 있다. T18-F 뒤에 T27의 공공 시세를 하고, T31 → Q03 → R01로 마친다.
- 자료 없이 먼저 할 수 있는 일(사용자에게 묻고 시작): 소비자 화면 자동 테스트(T31 일부), 좁은 검수 표에서 판매가 숫자가 나뉘는 문제, 8자리 UPC-E 바코드, JavaScript가 꺼졌을 때 불러오는 중 화면에 머무는 문제([T34 회고](learning/T34-favorites.md)).

## T18-F · 세트 B 기관별 실통신 확인 대기

- 2026-12-22 · PM codex-main. T18 [PR #39](https://github.com/Ddoobyddooby/ddooby-mart/pull/39) 병합 `23c961b`. [회고](learning/T18-reference-prices.md)와 [ADR-0009](adr/0009-reference-prices.md)는 모의 통신과 DB 검증 범위다.
- 두 기관의 발급·승인 상태 확인 필요. 사용자 승인과 서버 키 준비 후 [계약 5.11.5](api/contract.md)에 따라 격리 환경에서 참가격·KAMIS를 모두 검증한다. 키·요청 URL·민감한 원문은 기록하지 않는다.
- T27의 공공 참고 시세를 만들기 전까지 완료한다. 가격 이력은 먼저 만든다(2026-12-25 사용자 결정). T21의 선행 조건은 아니다. 이번 작업에서 실호출하지 않는다.

## T14 · 종료

[인계 절차 #36](https://github.com/Ddoobyddooby/ddooby-mart/pull/36)과 [T14b #37](https://github.com/Ddoobyddooby/ddooby-mart/pull/37)은 각각 `9a84648`·`1f5fc89`로 병합됐다. 이력은 [TASKS T14](TASKS.md), 후속은 [ADR-0007](adr/0007-image-retention.md)에 남긴다.

- R01에서 전용 버킷, 호스팅 Storage 응답, 대량 목록과 요청 제한, 자동 실행 여부를 확인한다. 현재는 관리자 수동 실행만 지원한다.

## T20 · 1단계 평가 도구 완료, 사진 3장 시험 준비

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-22 KST · claude-main |
| 작업 환경 | macOS · ddooby-mart-claude-2 · AI_PROVIDER=mock, 이 PC에는 OpenAI 키 없음 |
| 작업 기준 | [PR #49](https://github.com/Ddoobyddooby/ddooby-mart/pull/49) · `feat/T20-evaluation` 구현 `1b4bc43`. 병합 여부와 최신 CI는 PR에서 확인 |
| 담당 | PM claude-main · 구현 claude-2 · 리뷰 codex-review(재리뷰 1은 claude-review 대행, 통과) |
| 로컬 전용 자료 | 평가 폴더 `~/ddooby-mart-eval`(아직 없음). Git에 올리지 않는다. PC를 바꾸면 사용자가 장부를 포함한 최신 폴더 전체를 옮긴다 |
| 미결정 | 마트 사용 허락, 합격 기준(결과를 본 뒤) |

### 다음 행동

- 사용자: 사진 3장(본인 영수증, 허락받은 가격표·전단지), 정답 입력, `apps/api/.env`의 OpenAI 키, 대시보드의 이번 달 사용액 확인.
- claude-main: 정답 검사 → 전송 없는 계산 → 실호출(모델별 1회) → 채점 결과 보고 → 15장 확대 여부 결정 요청.
