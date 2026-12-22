# 작업 인계

[인계 절차](WORKFLOW.md) 3.2절 · [태스크 현황](TASKS.md) · [실행 환경](DEVELOPMENT.md) · [회고 목록](learning/README.md)

진행 중인 태스크별로 아래 구역을 한 개씩 유지한다. 비어 있는 값은 `확인 필요`, 해당 사항이 없으면 `없음`으로 구분한다. 이 문서만으로 다른 PC의 작업 중단이나 Git 전송을 판단하지 않는다.

## T14 · 구현과 재검증 종료, 사용자 병합 승인 대기

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-21 23:00 KST · codex-main |
| 인수 | 21:07 KST claude-main → codex-main. 사용자 확인으로 이전 PC 미전송 작업 없음. 추후 발견해도 현재 작업 우선 |
| 작업 환경 | macOS · ddooby-mart / ddooby-mart-claude-2 · AI_PROVIDER=mock. T14b 전용 격리 스택은 볼륨을 유지하고 정지. 공유 DB 변경 없음 |
| 작업 기준 | main `cbea4ef` · T14a #32 병합. T14b [PR #37](https://github.com/Ddoobyddooby/ddooby-mart/pull/37) · `feat/T14b-storage-cleanup` 구현 `f3c3cde`, 수정 `87671f5`, 문서 `51e2b95` |
| 담당 | PM codex-main · 구현 claude-2 · codex-review와 claude-review 재리뷰 1 모두 통과. 구현 재배정 불필요 |
| 검증 | [수정 CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50815451428) 4잡 성공, API 2,288건 통과. PM pnpm check 웹 523건 통과. [문서 추가 후 CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50816853005)는 PR 최신 결과 참조 |
| 로컬 전용 변경 | 제품 코드·리뷰 미전송분 없음. .env는 Git 제외 |
| 회고·ADR | #35 T14a 회고·ADR-0006, #37 [T14b 회고](https://github.com/Ddoobyddooby/ddooby-mart/blob/51e2b95/docs/learning/T14b-storage-cleanup.md)·[ADR-0007](https://github.com/Ddoobyddooby/ddooby-mart/blob/51e2b95/docs/adr/0007-image-retention.md) |

### 다음 행동

- #36은 인계 절차, #37은 구현과 결과 기록이다. 두 PR의 실제 병합 상태와 최신 CI를 확인한다. 병합·배포 승인은 별도다.
- T16·T17은 검수 완료 시각과 기한 설정, 잠금 경합, 기한 후 가림 변경 차단을 확인한다. T16 재시도·되돌리기는 `current_attempt_id`를 보낸다.
- R01에서 전용 버킷, 호스팅 Storage 응답, 대량 목록과 요청 제한, 자동 실행 여부를 확인한다. 현재는 관리자 수동 실행만 지원한다.

## T17 · 공개 구현 시작 전

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-22 · claude-main |
| 세트 | A(PM claude-main · 구현 claude-2 · 리뷰 codex-review, claude-review 듀얼 예정) |
| 작업 기준 | main(T16 병합 e7b1d09 이후). 구현 브랜치 `feat/T17-publish`(claude-2 worktree에서 로컬 커밋 → claude-main이 push) |
| 결정 | 사용자 결정 4건과 claude-main 확인은 [TASKS](TASKS.md) T17 항목 |

### 다음 행동

1. claude-2 컨텍스트 정리(compact) 후 T17 구현 지시. 지시 요점은 TASKS T17 결정 메모와 [계약 5.12.6](api/contract.md) 넘김 표.
2. 1단계(migration·공개 API·계약 5.13) → CI → 2단계(화면) → 듀얼 리뷰 → 회고·ADR(0011~) → 사용자 승인 병합. 그다음 T20.
