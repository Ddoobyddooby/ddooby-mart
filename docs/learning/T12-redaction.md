# T12 · 검은 상자로 덮은 영수증에서 무엇이 남을까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0004](../adr/0004-image-boundary.md) · [ADR-0005](../adr/0005-ai-extraction.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L123) · [관련 SPEC](../../SPEC.md) F-09 · BR-017
- 당시 작업 기록 2026-12-19~20 · claude-1·claude-2
- [PR #27](https://github.com/Ddoobyddooby/ddooby-mart/pull/27) · [PR #28](https://github.com/Ddoobyddooby/ddooby-mart/pull/28) · [QA 원문](../../.codex-out/T12-review.md) · [웹 리뷰](../../.codex-out/T12-web-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

관리자가 결제·구매자 정보를 표시하면 `pixel_rect`가 정규화 좌표를 바깥쪽으로 반올림한다. 검은색을 실제 픽셀에 적용해 저장한다. `load_ai_inputs`가 전체 수집을 검증한 뒤 AI 입력만 반환한다.

- [`apps/api/app/modules/collection/redaction.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/collection/redaction.py)
- [`apps/api/app/modules/collection/ai_input.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/collection/ai_input.py)
- [`apps/api/tests/db/test_redaction_api.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_redaction_api.py)
- [`apps/api/tests/test_collection_redaction.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/test_collection_redaction.py)

## 2. 무엇이 문제였나

가림 후에도 원본 ICC 메타데이터가 남을 수 있었다. 영상 데이터가 없는 JPEG가 검사를 통과하는 문제도 발견됐다. APP2 제거와 구조·디코드 검증을 보완했다. 웹에서는 얇은 상자 소실과 사진 로딩 전 저장을 고쳤다.

## 3. 어떤 기준으로 선택했나

사용자는 영수증 수동 가림을 필수로 정했다. 상자 0개는 개인정보 없음 확인이 있어야 한다. 정상 P3 이미지까지 막는 고정 프로필 제한안은 기각했다. 다른 탭의 편집을 덮어쓰지 않도록 `base_redaction_id`가 다르면 409로 멈춘다.

**사후 해설** — 픽셀, 파일 내부 부가정보, 검수한 버전을 따로 확인해야 한다. 편집 충돌은 최신본을 다시 읽고 사람이 판단해야 하므로 자동 재전송이 위험하다. 가림 누락을 사람이 놓칠 위험은 남는다.

## 4. 검증 결과와 남은 위험

API 1,814건·웹 523건. API 듀얼 재리뷰 2, 웹 재리뷰 3 통과. 후속 수정 뒤 전체 브라우저 흐름과 회전·터치 실기기는 미확인. 전단지·가격표 display 해시 강화는 R01 후보이다.

**회귀 테스트 읽기** — [`test_rotated_original_uses_display_coordinates_and_drops_gps`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_redaction_api.py#L202). 회전 전 원본 좌표와 화면 좌표를 구분한다. 사용자가 본 곳이 가려지고 위치 정보가 빠져야 한다.

## 5. 직접 확인하기

두 장 중 한 장에 가린 본이 없는 영수증을 가정한다. `_choose`와 `load_ai_inputs`를 따라가면 수집 전체가 차단된다. 원본 대체나 정상 한 장만 전송하는 경로가 없어야 한다.
