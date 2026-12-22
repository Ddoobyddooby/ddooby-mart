# T18 · 외부 가격 수집에 실패하면 어떤 날짜를 보여 줄까?

- 2026-12-22 · PM·작성 codex-main · 구현 claude-1 · 독립 리뷰 claude-review · 구현 `d668463`
- [T18 진행 중](../TASKS.md) · [F-06·BR-010](../../SPEC.md) · [PLAN](../PLAN.md) · [계약 5.10](../api/contract.md) · [ADR-0008](../adr/0008-reference-prices.md)

관리자는 참가격·KAMIS 자료 수집을 요청하고 저장된 시세와 실행 기록을 조회할 수 있다. 실제 기관 계정으로 수집 가능한지는 확인 필요하다. 소비자 상품 화면 연결은 T27 범위다.

## 1. 목적과 동작 흐름

관리자가 KAMIS 수집을 요청하면 [라우터](../../apps/api/app/modules/reference/router.py)가 관리자 권한을 검사한다. [sync](../../apps/api/app/modules/reference/service.py)는 요청과 설정을 확인하고 실행 기록을 만든다. DB 연결을 반납한 뒤 [KAMIS 어댑터](../../apps/api/app/modules/reference/kamis.py)를 호출한다. 저장 단계에서 품목·가격과 성공 기록을 한 번에 확정한다. 기관 응답이 잘못되면 실패 사유를 기록하고 기존 가격의 조사일을 유지한다.

## 2. 실제로 막힌 지점과 해결 과정

참가격 요약 안내에서 가격 행의 XML 구조와 호출 경로를 찾지 못해 구현을 멈췄다. [공식 상세 페이지](https://www.data.go.kr/data/15158701/openapi.do)에 포함된 Swagger의 경로와 응답 정의를 확인해 [XML 처리](../../apps/api/app/modules/reference/kca.py)에 반영했다. 모의 응답은 [어댑터 테스트](../../apps/api/tests/test_reference_adapters.py)로 검사했다. 실제 응답의 정상 코드와 단위는 아직 확인하지 못했다.

Windows에서 OpenAPI 내보내기 하위 프로세스 테스트가 실패했다. 구현 담당은 기준 커밋에서도 재현했다고 보고했다. 직접 내보내기와 계약 비교는 통과했다. 로컬 실패 원인은 확인 필요하다.

첫 DB 실행에서 [공통 계약 테스트](../../apps/api/tests/db/test_contract.py) 두 건이 실패했다. source_sync_logs의 requested_by를 선두에 둔 인덱스가 없었고 source_sync_logs와 reference_prices에 created_at 기본값이 없었다. SQL 구문 검사는 기존 DB의 공통 규칙까지 검증하지 않는다. 구현 담당에게 기존 검사를 유지하고 이관 스크립트를 수정하도록 요청했다.

## 3. 결정이 필요했던 순간

- 사용자 결정은 T18의 담당자와 T15 작업 분리다. 참고 시세를 지역 통계에서 제외하는 규칙은 기존 BR-010에 따른다.
- PM은 상품을 자동 연결하지 않고 출처 품목을 독립 저장하도록 정했다. 모의·실자료의 구분과 비용은 [ADR-0008](../adr/0008-reference-prices.md)에 남겼다.
- 구현 담당은 부류별 조회의 날짜 해석 문제를 피하기 위해 행마다 조사일을 제공하는 [최근일자 조회](https://www.kamis.or.kr/customer/reference/openapi_list.do?action=detail&boardno=6)를 선택했다.
- 수집을 시작한 뒤 외부 오류가 나면 관리자에게 실행 기록과 실패 사유를 함께 보여 주려고 HTTP 502 대신 200과 FAILED를 반환한다. T39 스케줄러는 응답 본문의 상태까지 확인해야 한다.

## 4. 검증과 남은 위험

- Windows · d668463 · PM의 pnpm check 통과. 웹 523건, 운영 빌드, API 정적 검사, 생성 계약 일치.
- 구현 담당의 로컬 pytest 결과는 812건 통과, 1,621건 건너뜀, 내보내기 12건 제외. DB 실행 환경이 없어 [권한·동시성·롤백 테스트](../../apps/api/tests/db/test_reference_api.py)는 CI에서 실행했다.
- [구현 CI](https://github.com/Ddoobyddooby/ddooby-mart/actions/runs/50944928004)에서 웹·API 정적 검사·계약은 통과했다. api-db는 2,443건 통과, 공통 계약 2건 실패로 반영 보류다. 수정 후 재검증과 독립 리뷰 판정이 필요하다.
- T18 PM·구현 담당은 실제 계정 권한, 이용 조건, 관측 범위와 단위, 오류·할인 필드 및 HTTPS 응답을 확인해야 한다. 실호출은 하지 않았다. T27 담당은 상품 연결과 빈 상태를, T39 담당은 장애 후 재실행을 검증한다.

## 5. 다음에 활용할 지식

[부분 유일 인덱스](../../supabase/migrations/20261224090000_t18_reference_prices.sql)는 실행 중인 행에만 중복 제한을 건다. 두 요청이 동시에 사전 조회를 통과해도 DB가 같은 출처·모드의 두 번째 실행을 막는다. [서비스의 _start](../../apps/api/app/modules/reference/service.py)는 해당 충돌을 409로 변환한다.

격리된 테스트 DB에서 첫 모의 응답을 지연시키고 같은 출처에 다시 요청해 보자. 두 번째 요청은 409이고 첫 실행이 끝나면 다시 수집할 수 있어야 한다. 이 제약은 유지하되 다음 연동에서는 구현 전에 응답 명세와 계정별 실제 응답을 먼저 대조한다.
