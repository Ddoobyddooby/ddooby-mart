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

## T15 · 매칭 추천 API 구현, CI 재실행·독립 리뷰 대기

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-22 · claude-main |
| 세트 | A(PM claude-main · 구현 claude-2 · 리뷰 codex-review). 다음 순서 T16 → T17 → T20. 세트 B(T18 → T21)는 codex-main 조율 — [TASKS v0.2](TASKS.md) 머리말 |
| 작업 환경 | Windows · `ddooby-mart`(main worktree가 T15 브랜치 체크아웃) / `ddooby-mart-claude-2`(로컬 브랜치 `feat/T15-product-matching-c2`로 작업, push는 claude-main이 대신) · Docker 없음 → DB 테스트는 CI로만 · AI_PROVIDER=mock |
| 작업 기준 | 브랜치 `feat/T15-product-matching`: ab63503 결정 메모 → 208e3a8 구현 → 88f6dd3 테스트 기대값 수정 → 계획 줄 되돌림. PR 아직 없음 |
| 결정 | 사용자 결정·claude-main 확정은 브랜치의 TASKS T15 항목(main에는 병합 때 반영). 요약: 규칙 기반만, 확실할 때만 미리 선택, 보류 3종(바코드↔이름·규격 불일치, 규격 다른 후보만, 비활성만), 학습 저장은 T17, 저장 없는 `GET /admin/collections/{id}/matches`, migration 없음, `pg_trgm` 미사용 |
| 검증 | 208e3a8 [CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50937379072) api-db 1 실패(테스트 데이터 겹침, SQL 정상)·2329 통과, 나머지 3잡 성공. 88f6dd3 [CI 재실행](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50938695598) 결과 확인 필요 |
| QA | codex-review 독립 리뷰(오매칭) 요청 전. 결과 경로 `.codex-out/T15-review.md` |
| 로컬 전용 변경 | 없음(구현 커밋은 모두 원격 브랜치에 있음). 리뷰 요청서 원문은 이 PC 임시 폴더에만 있어 아래 요점으로 대신한다 |
| 회고·ADR | T15 완료 때 `docs/learning/T15-*.md` 작성. ADR은 해당 결정이 여러 태스크에 영향을 주면(예: 매칭 신호 순서) 검토 |

### 다음 행동

1. 88f6dd3 CI가 4잡 성공인지 확인한다. 실패하면 claude-2에 수정 요청.
2. codex-review에 독립 리뷰 요청. 요점: (a) 잘못된 PRESELECTED 경로 — 바코드가 상품 A·A 이름도 일치하는데 같은 마트 `store_label`은 상품 B인 경우 지금은 A를 미리 선택한다. 보류여야 하는지 판단 (b) 보류 3종과 동점 후보(원산지·등급만 다름 → CANDIDATES) (c) 구현 탭의 보수적 판단 6가지: 바코드 상품에 부분 일치만 → barcode_conflict, 품목명 없음+바코드 → CANDIDATES, 수집 마트 매핑 비활성이면 미리 선택 안 함, 1순위 계층 동점에 비활성도 셈, 규격 비교 규칙(환산 불가 단위 섞이면 UNKNOWN, 수량·입수 ≤0 UNKNOWN), 409 `not_reviewable` (d) 바코드 정규화·`app.product_text_key`·다른 마트 라벨 누출 (e) 실효 활성 정의 (f) 결정성·한 스냅샷·쿼리 수 고정, 짧은 품목명 부분 일치 과다는 T22 위험으로 기록 가능한지.
3. 리뷰 통과 후 PR 생성 → 사용자 병합 승인 → T15 회고 작성 → TASKS 체크. 이어서 T16(claude-2, 웹 검수 화면 — 구현 전 codex-design 시안과 사용자 선택 필요).
