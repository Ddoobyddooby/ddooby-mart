"""가격 비교 계산 (T09). 계약: docs/api/contract.md 5.4절.

프레임워크 독립 순수 모듈이다. `model`·`units`·`engine`·`price_check`·`output`은 DB·FastAPI를
import하지 않는다(테스트 `test_comparison_import_boundary`). DB에서 입력을 읽는 것은 `loader`
(읽기 전용)이며 이 패키지의 `__init__`은 loader를 import하지 않는다.

같은 입력 + 같은 기준 시각(now)이면 같은 결과다(BR-015). 계산 함수는 now를 인자로 받고 시계를
읽지 않으며, 입력 순서와 무관하다. 내부 계산은 `fractions.Fraction`(정확한 유리수)이고 반올림은
출력 직전(`output`) 한 번만 한다.
"""
