# 작업 인계

[인계 절차](WORKFLOW.md) 3.2절 · [태스크 현황](TASKS.md) · [실행 환경](DEVELOPMENT.md) · [회고 목록](learning/README.md)

진행 중인 태스크별로 아래 구역을 한 개씩 유지한다. 비어 있는 값은 `확인 필요`, 해당 사항이 없으면 `없음`으로 구분한다. 이 문서만으로 다른 PC의 작업 중단이나 Git 전송을 판단하지 않는다.

## T14 · AI 추출 안정화와 이미지 보관 정책

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-21 17:56 KST · codex-main, 원격 main 기준으로 초기 작성 |
| 상태 | T14 미완료. T14a 병합, T14b 실제 착수 여부 확인 필요 |
| 작업 환경 | 이전 PC·OS·worktree·포트 확인 필요 |
| 담당 | TASKS상 구현 담당 claude-2. 현재 PM과 인수 예정자 확인 필요 |
| 작업 기준 | [main 기준 aa90b95](https://github.com/Ddoobyddooby/ddooby-mart/commit/aa90b9529c31ceca48c7e13389cb40c7c373e042) · T14a `feat/T14a-extraction-recovery` 검증 커밋 `ebd3b9b` · [PR #32](https://github.com/Ddoobyddooby/ddooby-mart/pull/32) 병합. T14b 브랜치·커밋 확인 필요 |
| 로컬 전용 변경 | 다른 PC의 미커밋·미전송 작업과 담당 탭 중단 여부는 확인 필요 |
| 검증 | T14a [CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50743990513) 4개 잡 성공 기록. 실제 대체 모델·재시도 과금과 배포 프록시 제한 미확인 |
| QA | T14a [독립 리뷰](../.codex-out/T14a-review.md)·[듀얼 리뷰](../.claude-out/T14a-review.md) 통과 기록. T14b 판정 확인 필요 |
| 회고·ADR | T01~T13 [회고 반영](https://github.com/Ddoobyddooby/ddooby-mart/pull/34). T14 회고·관련 ADR은 완료 전 확인 |

### 이어서 할 일

- 이전 PM과 T14b 담당자의 작업 여부를 먼저 확인하고 최신 브랜치·PR·로컬 변경을 대조한다. 이 문서는 새 구현 지시가 아니다.
- 남은 범위는 [TASKS](TASKS.md)의 T14b 저장소 정리다. [사전 테스트 전략](../.codex-out/T14-test-plan.md)의 만료 경계·고아 객체·반복 실행 항목과 T14a의 `expire_stale(conn, None)` 인계 내용을 확인한다.
- 결정 대기 — 정리 자동 실행 여부는 배포 단계에서 검토한다. 현재 계획은 관리자 수동 실행이다. T16 재시도·되돌리기에는 `current_attempt_id`가 필요하다.
- 인수 확인 — 확인 필요. 최초 작성으로 PM이 변경되거나 작업이 중지되지는 않는다.
