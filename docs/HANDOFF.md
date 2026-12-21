# 작업 인계

[인계 절차](WORKFLOW.md) 3.2절 · [태스크 현황](TASKS.md) · [실행 환경](DEVELOPMENT.md) · [회고 목록](learning/README.md)

진행 중인 태스크별로 아래 구역을 한 개씩 유지한다. 비어 있는 값은 `확인 필요`, 해당 사항이 없으면 `없음`으로 구분한다. 이 문서만으로 다른 PC의 작업 중단이나 Git 전송을 판단하지 않는다.

## T14 · AI 추출 안정화와 이미지 보관 정책

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-21 21:07 KST · codex-main 인수 |
| 상태 | T14a 병합 완료. T14b 구현 착수 회신 및 worktree 분기 확인 |
| 작업 환경 | macOS · ddooby-mart (PM 3005/8005), ddooby-mart-claude-2 (3002/8002). Docker 사용 가능, DB는 격리, AI_PROVIDER=mock |
| 담당 | claude-main → codex-main (현재 PM 대행). 구현 claude-2, 듀얼 리뷰 codex-review·claude-review |
| 작업 기준 | main `cbea4ef` (PR #32~35 병합). T14b 로컬 브랜치 `feat/T14b-storage-cleanup`, 구현 커밋 없음 |
| 로컬 전용 변경 | 사용자 확인으로 이전 PC 대기 작업 없음. 뒤늦게 발견해도 현재 작업 우선. 인수 시 세 worktree 변경 없음, 구현 탭은 `a4dcc8e` detached. 로컬 .env는 Git 제외 |
| 검증 | [main CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50765777705) 및 [인계 초안 CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50765542181) 각각 4잡 성공. T14b 검증 전 |
| QA | T14a [독립 리뷰](../.codex-out/T14a-review.md)·[듀얼 리뷰](../.claude-out/T14a-review.md) 통과 기록. T14b 듀얼 검증 전 |
| 회고·ADR | PR #35에서 T14a 회고·ADR-0006 반영. T14b 완료 전 회고와 ADR 필요 여부 확인 |

### 이어서 할 일

- 인수 당시 원격 T14b 브랜치·PR 없음. #36은 인계 문서 전용. 구현은 최신 main에서 분기했다.
- [TASKS](TASKS.md) T14b와 [사전 테스트 전략](../.codex-out/T14-test-plan.md)의 만료 경계·고아 객체·반복 실행을 검증한다. PROCESSING 만료는 `expire_stale(conn, None)`을 사용한다.
- 관리자 수동 실행만 구현한다. 자동 실행과 프록시 제한은 배포 단계에서 확인한다. T16 재시도·되돌리기에는 `current_attempt_id`가 필요하다.
- 병합·배포 승인 없음. 기존 기록의 codex-main은 2026-12-21 역할 변경 전 QA 담당이다.
