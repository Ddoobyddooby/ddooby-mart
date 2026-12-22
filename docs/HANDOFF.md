# 작업 인계

[인계 절차](WORKFLOW.md) 3.2절 · [태스크 현황](TASKS.md) · [실행 환경](DEVELOPMENT.md) · [회고 목록](learning/README.md)

진행 중인 태스크별로 아래 구역을 한 개씩 유지한다. 비어 있는 값은 `확인 필요`, 해당 사항이 없으면 `없음`으로 구분한다. 이 문서만으로 다른 PC의 작업 중단이나 Git 전송을 판단하지 않는다.

## T21 · 세트 B 소비자 홈

| 확인 항목 | 최신 상태 |
|---|---|
| 마지막 갱신 | 2026-12-22 21:25 KST · codex-main |
| 담당 | PM codex-main · 디자인 codex-design · 구현 claude-1 · 독립 리뷰 claude-review |
| 기준과 환경 | macOS · main `3c339c3` · PM 전용 ddooby-mart-t21-pm · `docs/T21-home-design` |
| 상태 | [T02 홈 B안](design/T02-home/README.md)을 바탕으로 [시안 A·B](../assets/T21-home-src/compare.png) 제작 완료. 2026-12-22 사용자 [B안](../assets/T21-home-src/B.png) 선택. 구현 배정 |
| 로컬 전용 | ddooby-mart-claude-1 · `feat/T21-consumer-home`을 main `3c339c3`에서 분기. [PR #47](https://github.com/Ddoobyddooby/ddooby-mart/pull/47)은 인계·시안 전용 |
| 검증·QA | Q01·Q01-F 완료. T21 화면 검증·독립 리뷰·회고는 구현 후 진행 |
| 다음 행동 | [TASKS T21](TASKS.md)의 공개 API 계약부터 확정한 뒤 구현·격리 검증과 독립 리뷰를 진행한다. 세트 A의 T20과 공유 문서 변경은 양쪽 구역을 보존한다 |

## T18-F · 세트 B 기관별 실통신 확인 대기

- 2026-12-22 · PM codex-main. T18 [PR #39](https://github.com/Ddoobyddooby/ddooby-mart/pull/39) 병합 `23c961b`. [회고](learning/T18-reference-prices.md)와 [ADR-0009](adr/0009-reference-prices.md)는 모의 통신과 DB 검증 범위다.
- 두 기관의 발급·승인 상태 확인 필요. 사용자 승인과 서버 키 준비 후 [계약 5.11.5](api/contract.md)에 따라 격리 환경에서 참가격·KAMIS를 모두 검증한다. 키·요청 URL·민감한 원문은 기록하지 않는다.
- T27 착수 전까지 완료한다. T21의 선행 조건은 아니다. 이번 작업에서 실호출하지 않는다.

## T14 · 종료

[인계 절차 #36](https://github.com/Ddoobyddooby/ddooby-mart/pull/36)과 [T14b #37](https://github.com/Ddoobyddooby/ddooby-mart/pull/37)은 각각 `9a84648`·`1f5fc89`로 병합됐다. 이력은 [TASKS T14](TASKS.md), 후속은 [ADR-0007](adr/0007-image-retention.md)에 남긴다.

- R01에서 전용 버킷, 호스팅 Storage 응답, 대량 목록과 요청 제한, 자동 실행 여부를 확인한다. 현재는 관리자 수동 실행만 지원한다.
