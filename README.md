# ddooby-mart

동네마트의 가격과 할인 정보를 비교하여 합리적인 장보기를 돕는 PWA. 초기 권역은 다산동 지금지구, 동네마트·식자재마트 3~5곳이다.

상태: 구현 진행 중. 최신 완료 여부와 미확인 범위는 [TASKS](docs/TASKS.md)에서 확인한다.

## 기술
Next.js/TypeScript + FastAPI/Python, Supabase PostgreSQL/Auth/Storage, OpenAI 문서 추출, Monorepo. Vercel 및 Render(후보). 최초 MVP v0.3.

## 기준 문서
- [SPEC](SPEC.md): 제품 범위 및 수용 기준
- [PLAN](docs/PLAN.md): 아키텍처와 검증
- [HANDOFF](docs/HANDOFF.md): PC·세션·PM 전환 시 먼저 확인할 진행 상태와 다음 작업
- [TASKS](docs/TASKS.md): 실행 계획
- [WORKFLOW](docs/WORKFLOW.md): 협업과 QA
- [CLAUDE](CLAUDE.md), [AGENTS](AGENTS.md): 역할 지침
- [개발 회고](docs/learning/README.md): 태스크별 구현 흐름·결함·기술 결정·실습
- [ADR](docs/adr/0001-nextjs-fastapi.md): 아키텍처 결정
- [DEVELOPMENT](docs/DEVELOPMENT.md): 개발 환경과 확정 명령

## 개발 시작
도구·설치·실행 명령은 [DEVELOPMENT](docs/DEVELOPMENT.md) (T01, 2026-12-10 macOS 확인). 요약: `corepack enable pnpm` → `pnpm install` → `pnpm db:start`. 환경변수는 [.env.example](.env.example)만 Git에 두고 비밀 키는 넣지 않는다. 테스트 DB는 운영과 격리한다.

## 협업
GitHub Flow, 기능 브랜치 및 독립 worktree, API First. claude-main이 설계/통합(codex-main 권한 대행), claude-1/2 구현, codex-review 독립 QA(claude-review 대행·듀얼 리뷰), codex-design 시안, 사용자가 제품·디자인·위험 수용을 결정한다. main 직접 커밋 금지, 승인된 반영만 수행한다.

## 라이선스와 기여
Copyright © 2026 Ddoobyddooby. All rights reserved. 포트폴리오로 열람할 수 있게 공개한 저장소이며, 별도 허락 없이 복제·수정·배포·상업적 이용을 허용하지 않는다. GitHub 이용약관이 허용하는 보기와 fork는 예외다. 글꼴과 라이브러리 등 제3자 구성 요소는 각자의 라이선스를 따른다.

외부 PR은 받지 않는다. 보안 문제는 공개 Issue에 적지 말고 이 저장소 Security 탭의 비공개 신고로 알려 주기 바란다.
