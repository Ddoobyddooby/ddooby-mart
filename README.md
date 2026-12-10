# ddooby-mart

동네마트의 가격과 할인 정보를 비교하여 합리적인 장보기를 돕는 PWA. 초기 권역은 다산동 지금지구, 동네마트·식자재마트 3~5곳이다.

상태: STEP 01~07 기획 확정, 구현 시작 전 문서 초안. 실제 저장소 코드 및 명령은 claude-main이 확인한다.

## 기술
Next.js/TypeScript + FastAPI/Python, Supabase PostgreSQL/Auth/Storage, OpenAI 문서 추출, Monorepo. Vercel 및 Render(후보). 최초 MVP v0.3.

## 기준 문서
- [SPEC](SPEC.md): 제품 범위 및 수용 기준
- [PLAN](docs/PLAN.md): 아키텍처와 검증
- [TASKS](docs/TASKS.md): 실행 계획
- [WORKFLOW](docs/WORKFLOW.md): 협업과 QA
- [CLAUDE](CLAUDE.md), [AGENTS](AGENTS.md): 역할 지침
- [ADR](docs/adr/0001-nextjs-fastapi.md): 아키텍처 결정

## 개발 시작
claude-main이 T01부터 실제 저장소와 대조하고 개발 환경을 구성한다. Node LTS/pnpm, Python/uv, Docker/Supabase CLI 필요. 설치·실행 명령은 PLAN 5절 후보이며 아직 구현 및 실행을 검증하지 않았다. 환경변수 예시는 초기 설정에서 생성하며 비밀 키를 Git에 넣지 않는다. 테스트 DB는 운영과 격리한다.

## 협업
GitHub Flow, 기능 브랜치 및 독립 worktree, API First. claude-main이 설계/통합, claude-1/2 구현, Codex-main 독립 QA, 사용자가 제품·디자인·위험 수용을 결정한다. main 직접 커밋 금지, 승인된 반영만 수행한다.
