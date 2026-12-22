# 작업 인계

[인계 절차](WORKFLOW.md) 3.2절 · [태스크 현황](TASKS.md) · [실행 환경](DEVELOPMENT.md) · [회고 목록](learning/README.md)

진행 중인 태스크별로 아래 구역을 한 개씩 유지한다. 비어 있는 값은 `확인 필요`, 해당 사항이 없으면 `없음`으로 구분한다. 이 문서만으로 다른 PC의 작업 중단이나 Git 전송을 판단하지 않는다.

## T21 · 세트 B 홈 디자인 종료

- 2026-12-23 KST · PM codex-main · 디자인 codex-design · 구현 claude-1 · 검증 claude-review와 codex-review.
- macOS · 기준 main `3c339c3`. [시안 PR #47](https://github.com/Ddoobyddooby/ddooby-mart/pull/47)에서 [두 후보](../assets/T21-home-src/compare.png)를 비교했고, 2026-12-22 사용자가 구매 조건과 출처를 구분한 [B안](../assets/T21-home-src/B.png)을 선택했다.
- [구현 PR #48](https://github.com/Ddoobyddooby/ddooby-mart/pull/48) · ddooby-mart-claude-1 · `feat/T21-consumer-home`. 구현 `06fa4f9`, 재검증 수정 `133e061`·`bca671e`. 구현을 다시 배정하지 않는다. 시안 원본은 모두 #47에 포함했다.
- 구현 결과·회고·ADR은 #48에서 관리한다. 다음 세션은 두 PR의 실제 상태와 CI를 확인한다. 시안 선택과 병합·배포 승인은 별도다.

## T18-F · 세트 B 기관별 실통신 확인 대기

- 2026-12-22 · PM codex-main. T18 [PR #39](https://github.com/Ddoobyddooby/ddooby-mart/pull/39) 병합 `23c961b`. [회고](learning/T18-reference-prices.md)와 [ADR-0009](adr/0009-reference-prices.md)는 모의 통신과 DB 검증 범위다.
- 두 기관의 발급·승인 상태 확인 필요. 사용자 승인과 서버 키 준비 후 [계약 5.11.5](api/contract.md)에 따라 격리 환경에서 참가격·KAMIS를 모두 검증한다. 키·요청 URL·민감한 원문은 기록하지 않는다.
- T27 착수 전까지 완료한다. T21의 선행 조건은 아니다. 이번 작업에서 실호출하지 않는다.

## T14 · 종료

[인계 절차 #36](https://github.com/Ddoobyddooby/ddooby-mart/pull/36)과 [T14b #37](https://github.com/Ddoobyddooby/ddooby-mart/pull/37)은 각각 `9a84648`·`1f5fc89`로 병합됐다. 이력은 [TASKS T14](TASKS.md), 후속은 [ADR-0007](adr/0007-image-retention.md)에 남긴다.

- R01에서 전용 버킷, 호스팅 Storage 응답, 대량 목록과 요청 제한, 자동 실행 여부를 확인한다. 현재는 관리자 수동 실행만 지원한다.
