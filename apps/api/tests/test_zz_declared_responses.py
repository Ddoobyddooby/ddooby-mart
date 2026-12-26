"""관리자 경로의 선언한 오류 status ↔ 테스트에서 실제로 관찰한 status 대조 (Q01-F 확장).

tests/observed_responses.py가 세션 동안 앱이 낸 (메서드, 경로, status)를 모은다. 이 파일은
tests/conftest.py가 수집이 모두 끝난 뒤(pytest_collection_finish: --ff·--nf 재정렬 이후) 맨 끝으로
옮긴다. 기준은 커밋된 packages/api-client/openapi.json이다(contract:check가 앱과 같음을 보장한다).

- 관찰 ⊆ 선언: 테스트에서 관리자 경로가 낸 4xx는 그 동작에 선언돼 있어야 한다. 어떤 실행에서도 검사
- 선언 ⊆ 관찰: 경로별로 선언한 400·404·409(공통 401·403·422·500·503 제외)는 어떤 테스트에서든
  한 번 이상 관찰돼야 한다. 전체 실행 + DB·Storage·Auth 테스트 + 다른 테스트가 모두 끝난 뒤일 때만
  의미가 있어 그 외에는 건너뛴다. CI api-db 잡은 CI_FORBID_SKIPS=1이라 건너뛰면 실패한다
한계: 테스트가 만든 상황만 본다(테스트가 없는 오류 경로는 "관찰 ⊆ 선언"으로 잡히지 않는다).
그 보완이 반대 방향이다. 공개 경로는 대상이 아니다.
"""

import os

import pytest

from tests import observed_responses as obs

# 하나라도 없으면 건너뛰는 테스트가 있어, 그 테스트만 내는 status가 "관찰 안 됨"으로 남는다
_NEEDED = (
    "TEST_DATABASE_URL",
    "TEST_SUPABASE_URL",
    "TEST_SUPABASE_PUBLISHABLE_KEY",
    "TEST_SUPABASE_SECRET_KEY",
)


def test_observed_admin_errors_are_declared() -> None:
    spec = obs.snapshot()
    found = obs.undeclared(spec, obs.admin_observations(spec))
    assert found == [], "테스트에서 관찰했지만 OpenAPI에 선언하지 않은 오류 status"


def test_declared_admin_errors_are_observed(request: pytest.FixtureRequest) -> None:
    missing = [name for name in _NEEDED if not os.environ.get(name)]
    if obs.narrowed() or missing:
        pytest.skip(f"DB·Storage·Auth를 켠 전체 실행에서만 검사한다. 없는 변수: {missing}")
    here = request.node.path
    others = {item.nodeid for item in request.session.items if item.path != here}
    pending = others - obs.finished()
    if pending:  # 재정렬 플러그인 등으로 이 테스트가 먼저 돌면 미관찰로 오판한다(Q01-F S3-1)
        pytest.skip(f"아직 끝나지 않은 테스트 {len(pending)}건이 있어 판정하지 않는다")
    spec = obs.snapshot()
    found = obs.unobserved(spec, obs.admin_observations(spec))
    assert found == [], "선언했지만 어떤 테스트에서도 관찰하지 않은 오류 status"
