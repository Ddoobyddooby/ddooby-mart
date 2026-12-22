# T15 · AI가 읽은 상품명을 어느 상품에 붙여야 할까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0008](../adr/0008-matching-recommendation.md)

- 2026-12-22 · claude-main 작성 · 구현 claude-2 · 브랜치 `feat/T15-product-matching`(208e3a8 → 37f57fe → 291715d)
- 관련: [SPEC](../../SPEC.md) BR-001·BR-005 · TASKS T15 사용자 결정·claude-main 확정 · [계약 5.10절](../api/contract.md) · QA 원문 [codex-review](../../.codex-out/T15-review.md)
- 이제 관리자는 검수 대기(`PENDING_REVIEW`) 수집의 추출 후보마다 기존 상품 추천을 받는다(`GET /admin/collections/{id}/matches`). 확실한 경우에만 1순위를 미리 선택하고, 바코드·규격 충돌이나 비활성 상품만 맞는 경우는 보류로 표시한다. 아직 안 되는 것: 검수 화면(T16), 확정 매칭을 라벨·별칭으로 저장(T17), 짧은 이름의 정밀도와 대량 카탈로그 성능(T22).

## 1. 목적과 동작 흐름

완료 기준은 "바코드·문자열·속성 기반 추천, 충돌 보류"를 사용자 결정대로 구현하고, 오매칭 독립 리뷰를 통과하는 것이다.

대표 입력: 품목 "신라면 120g×5", 바코드 8801043…, 불확실 표시 없음.

1. **조회** — 수집이 `PENDING_REVIEW`가 아니면 409 `not_reviewable`. REPEATABLE READ 읽기 전용 한 스냅샷에서 SELECT 4회(수집, 품목, 신호 UNION, 상품 상세). 품목 수와 무관하게 쿼리 수가 같다(`unnest` 배열).
2. **신호** — 바코드(GTIN, 형식 오류·매장 내 번호는 제외) → 그 수집 마트의 `store_label` 키 → 상품 이름·별칭 키 → 이름 키 부분 일치. 키는 DB `app.product_text_key`.
3. **판정**(DB 없는 순수 함수 `decide`) — 규격을 축별로 비교(환산 수량, 입수)하고 보류 3종을 전체 후보로 판정한 뒤, 미리 선택 조건을 모두 만족할 때만 `PRESELECTED`. 후보는 최대 5개, 순서는 결정적.

읽을 코드:
- [`matching/rules.py`](../../apps/api/app/modules/matching/rules.py) — `barcode_gtin`, `compare_spec`, `decide`
- [`matching/repository.py`](../../apps/api/app/modules/matching/repository.py) — 신호 UNION 쿼리
- [`matching/service.py`](../../apps/api/app/modules/matching/service.py) — 스냅샷 조회와 응답 조립
- 테스트 [`tests/test_matching_rules.py`](../../apps/api/tests/test_matching_rules.py)(순수 65건), [`tests/db/test_matching_api.py`](../../apps/api/tests/db/test_matching_api.py)(DB 6함수)

## 2. 실제로 막힌 지점과 해결 과정

| 증상 | 원인·증거 | 수정 | 회귀 테스트 |
|---|---|---|---|
| CI api-db 1건 실패(208e3a8): 별칭 품목 신호가 `["alias","partial"]` | 테스트 데이터 겹침 — 품목명 "…델타별칭"이 상품명 "…델타"를 포함해 부분 일치도 참. SQL은 의도대로 | 88f6dd3 기대값 수정(코드 무변경) | CI run 50938695598, 2330 passed |
| **S1 반영 보류**: 추출기가 수량·바코드·상품명을 불확실로 표시해도 미리 선택(codex-review 1차) | 조회 SQL이 `uncertain_fields`를 가져오지 않아 확실한 품목과 같은 입력이 됨. 지시서에 신뢰도 정보를 입력으로 적지 않은 PM 누락도 원인 | 37f57fe — 규격·대조 상품명·1순위 바코드가 불확실하면 미리 선택 차단 | `test_uncertain_fields_block_preselection` |
| **S2**: 바코드+이름은 A, 같은 마트 라벨은 B인데 A 미리 선택 | 미리 선택 조건이 "1순위 계층에 다른 상품 없음"만 봄 | 37f57fe — 다른 활성 상품에 실효 활성 같은 마트 라벨 + 규격 MATCH가 있으면 `CANDIDATES` | `test_rival_store_label_blocks_preselection` |
| **재리뷰 1 S2**: 수량만 불확실해도 확실한 입수 5 vs 1 차이가 사라져 보류 대신 후보 | 1차 수정이 규격 3필드 중 하나라도 불확실하면 전체를 UNKNOWN으로 낮춤 — 미리 선택 차단에 필요한 것보다 넓었음 | 291715d — 축별 비교(확실한 축이 다르면 MISMATCH) | 순수 사례 (a)(b)(c), CI run 50946320581, 2359 passed |

공통점: 판정 입력에서 "얼마나 확실한가"를 빼거나 너무 넓게 뭉개면, 사용자 결정 "확실할 때만"과 "규격이 다르면 보류"가 서로를 깎는다. 두 결정을 같은 테스트 표에서 대조해야 했다.

## 3. 결정이 필요했던 순간

**사용자 확정(2026-12-22)** — 규칙 기반만(AI 없음), 확실할 때만 미리 선택, 보류 3종(바코드↔이름·규격 불일치, 규격 다른 후보만, 비활성만), 원산지·등급만 다른 동점은 보류 아님, 학습 저장은 T17. 근거: TASKS T15.

**claude-main 기술 판단**
- 저장하지 않고 조회 때 계산(migration 없음). 카탈로그가 바뀌면 다음 조회에 바로 반영되고 T16 확정 전 상태를 따로 관리하지 않는다.
- `pg_trgm` 대신 기존 상품 검색과 같은 키 부분 일치. 한글이 로캘에 따라 단어 문자로 처리되지 않을 수 있다는 점(`확인 필요`)과 확장 추가 비용 때문이다. 유사 검색은 T22에서 재검토한다.
- 리뷰 S2는 보류로 넓히지 않고 `CANDIDATES`로 처리했다. 보류 정의를 늘리는 것은 사용자 결정이 필요하고, 미리 선택만 막아도 오매칭은 생기지 않는다.
- 구현 탭의 보수적 판단을 채택했다. 바코드 상품에 부분 일치만 있으면 충돌, 품목명 없으면 미리 선택 없음, 수집 마트 매핑이 비활성이면 미리 선택 없음, 비교 불가 단위·빈 값은 UNKNOWN 유지.
- 장기 영향(T16 화면 표시, T17 학습, T22 검색, T40 자동 승인)이 있어 [ADR-0008](../adr/0008-matching-recommendation.md)로 남겼다.

**미결** — 짧은 품목명(1~2자) 부분 일치가 많아지는 문제와 후보를 모두 가져온 뒤 자르는 조회 비용, 이름 키 인덱스(T22).

## 4. 검증과 남은 위험

- 최종 코드 291715d: CI run 50946320581 4잡 성공, api-db **2359 passed**·skip 0. 로컬(Windows) ruff·pyright·pytest 784 passed(DB 테스트는 Docker 없어 CI로만), `contract:check`.
- QA(독립 리뷰, 오매칭): 1차 반영 보류 S1·보완 S2 → 37f57fe → 재리뷰 1 보류 해제·새 S2 → 291715d → 재리뷰 2 **통과**. 원문 [codex-review](../../.codex-out/T15-review.md).
- 미확인: 실제 수집 자료에서의 추천 정확도(T20), 대량 카탈로그 성능, 로컬 DB 테스트.
- 알려진 한계(리뷰 기록): 수량이나 단위가 불확실하면 단위 차원이 달라도 그 차이만으로는 보류하지 않는다. 미리 선택은 되지 않으므로 관리자가 검수한다.
- 넘김: T16은 `decision`·`hold_reasons`·`spec`·`barcode_excluded`를 화면에 보여 주고 확정한다. T17은 확정 매칭을 마트 라벨·별칭으로 저장한다. T22는 짧은 이름·인덱스·유사 검색을 다룬다.

## 5. 다음에 활용할 지식

- **판정을 순수 함수로 분리** — SQL은 신호만 모으고, 미리 선택·보류는 `decide`가 정한다. 리뷰어가 DB 없이 반례를 바로 재현할 수 있었다(S2와 재리뷰 1 S2 모두 순수 함수로 재현). Spring이라면 리포지토리는 조회만, 도메인 서비스의 정적 판정 메서드는 단위 테스트로 검증하는 구조와 같다.
- **신뢰도는 입력의 일부** — 추출 결과의 `uncertain_fields`는 값만큼 중요하다. 값만 넘기면 불확실한 값과 확실한 값을 구분할 수 없다.
- **축별 비교** — 규격은 "환산 수량"과 "입수"라는 독립된 두 축이다. 한 축의 불확실이 다른 축의 확실한 차이를 가리면 안 된다.
- 유지할 점: 리뷰어가 순수 함수로 반례를 만들 수 있게 판정을 분리한 것. 바꿀 점: 지시서에 사용할 입력 열을 적을 때 신뢰도 열(`uncertain_fields`)도 함께 적는다.
- 실습: `test_matching_rules.py`에서 상품 500 g × 1, 품목 500 g × 5 + `{"quantity"}` 불확실 사례를 찾아 `compare_spec` 결과를 예측한다. 예상: 입수 축이 확실히 달라 `MISMATCH`, 단일 후보라면 `barcode_conflict`와 `spec_mismatch_only` 보류.
