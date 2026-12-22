지적 있음

T15 독립 리뷰 · feat/T15-product-matching · 1f5fc89 → 88f6dd3

**반영 보류**. S1 한 건. 추출기가 직접 불확실하다고 표시한 핵심 근거만으로도 미리 선택할 수 있어 사용자 결정인 ‘확실할 때만 미리 선택’을 충족하지 못한다. 예외 승인 없음. T15 자체는 읽기 전용이며 잘못된 공개·저장을 관찰한 것은 아니다.

## S1 · 추출의 불확실 표시를 무시하고 미리 선택

- apps/api/app/modules/matching/repository.py:17-22, service.py:69-76, rules.py:140-148
- 활성 A의 등록 바코드와 상품명, 500 g × 1이 추출값과 같지만 uncertain_fields에 quantity 또는 barcode가 있는 품목을 넣는다. 조회 SQL에서 이 열을 빼므로 확실한 품목과 완전히 같은 입력이 된다. 수량을 확신하지 못해도 MATCH로, 바코드를 확신하지 못해도 유일한 최상위 신호로 사용해 PRESELECTED가 된다. 마트 라벨만 일치하고 product_name이 불확실해도 같다. DB 경로는 정적 분석이다.
- 제안 및 해제 조건. uncertain_fields를 가져와 규격 근거(quantity, quantity_unit, pack_count), 대조한 product_name, 사용한 barcode가 불확실하면 선선택을 차단한다. 기존 HOLD가 없으면 CANDIDATES로 유지한다. 판매가만 불확실한 대조군은 매칭에 영향을 주지 않는다. 각 필드별 단위 및 DB 회귀에서 결정과 preselected_product_id=null을 확인한 뒤 재검증한다.

## S2 · 다른 상품의 같은 마트 라벨이 바코드와 충돌해도 미리 선택

- apps/api/app/modules/matching/rules.py:25-26,125-148, repository.py:33-43
- 순수 함수로 재현했다. A와 B 모두 활성·매핑 활성·500 g × 1일 때 A에 barcode+name, B에 store_label을 주면 A가 PRESELECTED다. 바코드 없이 A에 store_label, B에 name만 주어도 A가 PRESELECTED다. 서로 다른 상품에 같은 이름 키와 라벨 키가 있는 것은 DB에서 허용된다.
- 첫 사례는 A 자체의 이름·규격이 일치하므로 현행 §5.10.4의 barcode_conflict에 해당하지 않는다. B의 마트 라벨도 독립적으로 미리 선택할 만큼 강한 신호인 만큼 **CANDIDATES를 권고**한다. A와 B를 모두 보여 주되 자동으로 하나를 고르지 않는다. 이 사례를 HOLD로 확대하려면 충돌 정의 추가 결정이 필요하다. 두 번째 사례의 일반 이름 일치만으로는 마트 라벨과 같은 강도라고 볼 근거가 없어 기존 순위를 유지할 수 있다.
- 제안. 미리 선택 직전 전체 후보에서 다른 활성 상품의 같은 마트 실효 활성 라벨과 규격 MATCH가 있는지 검사한다. 일치·타 마트·비활성·규격 불일치 대조군을 추가한다. §5.10과 PM 확정 순위에 대한 보완 제안이며 단독 보류 사유는 아니다.

## 나머지 판정

- rules.py:121-149에서 후보 5개 제한 전에 전체로 보류를 판정한다. 바코드 상품과 명시된 이름이 부분 일치뿐이면 barcode_conflict, 모든 규격 불일치는 spec_mismatch_only, 상품 실효 활성 전무는 inactive_only다. 원산지·등급만 다른 유효한 최상위 동점은 CANDIDATES가 맞다. 동점 자체는 보류 사유가 아니다.
- 이름 없음과 바코드 일치만으로는 다른 보류 사유가 없을 때 CANDIDATES다. 비활성 매핑은 미리 선택을 막되 상품 자체의 비활성과 구분한다. 같은 최상위 계층에 비활성이 섞여도 미리 선택하지 않는 판단은 보수적으로 타당하다. 매핑이 아예 없는 경우는 계약상 허용된다.
- rules.py:75-101에서 동일 단·망·팩은 같은 표기 수량과 입수만 비교한다. 다른 비환산 단위 혼합이나 0 이하 수량·입수는 UNKNOWN이다. 중량 동일성을 보증하지 않는다. 환산 가능 차원 불일치와 환산량은 같아도 입수가 다른 경우는 MISMATCH다. service.py:43-51의 409 not_reviewable은 계약과 일치한다.
- T07·T08 대조를 위해 product/service.py:222-225, product/repository.py:29-47, store_product/repository.py:11-12, price/service.py:213-223을 확인했다. clean_barcode → to_gtin, 제한·형식 오류 제외, app.product_text_key, 상품 및 매핑의 실효 활성 조건이 일치한다. 라벨 신호와 매핑 상세 모두 수집 store_id로 제한한다. 불확실 필드의 실제 정의는 extraction/output.py에서 확인했다.
- service.py:39-90과 repository.py:11-76에서 REPEATABLE READ READ ONLY, 정상 경로 데이터 SELECT 4회, item_no 순서와 상품 UUID 최종 정렬을 확인했다. 입력마다 SQL을 반복하지 않는다. 1~2자 부분 일치는 단독으로 미리 선택되지 않아 T22에서 정밀도·성능을 다뤄도 된다. 단, 전체 후보를 가져온 뒤 자르므로 조회 비용은 고정되지 않는다. 짧은 이름이 만드는 부분 일치가 전부 비활성 또는 규격 불일치이면 HOLD도 가능하다.

## 검증 범위

- 작업 폴더 7519d0a의 apps/api가 88f6dd3과 동일함을 확인했다. apps/api에서 python -B -m pytest -q -p no:cacheprovider tests/test_matching_rules.py 실행 결과 38 passed. 별도 decide 호출 두 건으로 S2 결과를 확인했다.
- git diff --check 1f5fc89 88f6dd3 통과. GitHub Actions 50938695598의 4개 작업 성공을 직접 확인했다. api-db 2330 passed·skip 0은 요청자 보고다. DB 통합 테스트 소스를 대조했으며 로컬 DB·화면·대량 부하는 실행하지 않았다.

## 재리뷰 1
지적 있음

88f6dd3 → 37f57fe → 61e403f. 기존 S1·S2 해소로 **기존 반영 보류 해제**. 새 S2 한 건은 미리 선택이 차단되고 관리자 검수가 유지되므로 추가 보류 없음.

### S2 · 확실한 규격 불일치까지 UNKNOWN으로 사라짐

- apps/api/app/modules/matching/rules.py:121,130,143-148 및 docs/api/contract.md §5.10.3. 계약과 코드는 일치하지만 규격이 다른 후보만 있으면 보류한다는 사용자 결정에 비춰 일괄 UNKNOWN 처리는 일부 경우에만 타당하다.
- 순수 함수로 재현했다. 유일한 활성 후보 A(500 g × 1)에 barcode와 name이 일치한다. 추출 500 g × 5는 HOLD인데 quantity만 불확실하면 입수 5와 1의 차이가 확실해도 CANDIDATES가 된다. 반대로 100 g × 1에서 pack_count만 불확실해도 100 g과 500 g 차이가 사라져 UNKNOWN·CANDIDATES가 된다. 두 경우 모두 미리 선택은 없다.
- 제안. 입수와 환산 수량을 독립적으로 비교한다. 확실한 축 하나라도 다르면 MISMATCH를 유지하고, 확실한 차이가 없으면서 불확실한 축이 있을 때만 UNKNOWN으로 둔다. 위 두 사례는 barcode_conflict와 spec_mismatch_only를 모두 기대한다. 500 g × 5에서 입수만 불확실하면 차이가 불확실한 필드에만 있으므로 현행 CANDIDATES가 맞다. 세 사례를 회귀 테스트와 계약에 추가하도록 권고한다.

### 기존 지적 및 검증

- S1. uncertain_fields 조회부터 판정까지 연결됐다. 규격 3개·상품명·1순위 바코드가 불확실하면 미리 선택을 차단하고 판매가 등 무관한 필드는 영향을 주지 않는다. DB 테스트에서 수량·바코드·상품명과 판매가 대조군을 확인했다.
- S2. 전체 후보에서 다른 활성 상품의 같은 마트 실효 활성 라벨이 규격까지 일치하면 CANDIDATES다. 비활성 매핑·상품, 규격 불일치, 이름만 일치하는 경쟁 후보의 대조군도 확인했다. 짧은 이름의 정밀도·성능은 §5.10.5에 T22로 기록됐다.
- 61e403f에서 python -B -m pytest -q -p no:cacheprovider tests/test_matching_rules.py 56 passed. git diff --check 통과. GitHub Actions 50943480567의 4개 작업 성공을 직접 확인했다. api-db 2350 passed·skip 0은 요청자 보고이며 로컬 DB는 실행하지 않았다.

## 재리뷰 2
통과

61e403f → 566f9fc(수정 291715d). 재리뷰 1 S2 해소. 추가 지적 및 반영 보류 없음.

- apps/api/app/modules/matching/rules.py:76-107,133에서 비교 가능한 규격의 환산 수량과 입수를 나눠 판정한다. 상품 500 g × 1 기준으로 수량이 불확실한 500 g × 5와 입수가 불확실한 100 g × 1은 모두 MISMATCH다. 바코드·이름이 맞는 단일 후보라면 두 보류 사유가 유지된다. 500 g × 5에서 입수만 불확실하면 UNKNOWN이며 세 경우 모두 미리 선택하지 않는다.
- §5.10.3의 비교 전제를 유지하는 판단에 동의한다. 값 누락·0 이하 또는 봉과 g처럼 단위 비교가 불가능한 경우에는 입수가 같은 포장 기준인지 확인할 수 없어 UNKNOWN으로 두고 검수한다. 수량 또는 단위가 불확실하면 환산 수량 전체를 미확인으로 보는 것도 계약과 일치한다. 이때 단위 차원만 달라도 수량이 불확실하면 그 차이만으로 보류하지 않는다는 한계가 있다.
- 566f9fc에서 python -B -m pytest -q -p no:cacheprovider tests/test_matching_rules.py 65 passed. git diff --check 61e403f 566f9fc 통과. DB 테스트의 입수 불일치 검증 추가와 GitHub Actions 50946320581의 4개 작업 성공을 확인했다. api-db 2359 passed·skip 0은 요청자 보고이며 로컬 DB 테스트는 실행하지 않았다.
