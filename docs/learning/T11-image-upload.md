# T11 · 다른 탭에서 올린 영수증이 왜 확정됐을까?

[회고 목록](README.md) · [TASKS](../TASKS.md) · [ADR-0004](../adr/0004-image-boundary.md)

- [당시 결정·검증 메모](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/docs/TASKS.md#L114) · [관련 SPEC](../../SPEC.md) F-07 · F-09
- 당시 작업 기록 2026-12-14 · claude-1·claude-2
- [PR #24](https://github.com/Ddoobyddooby/ddooby-mart/pull/24) · [PR #25](https://github.com/Ddoobyddooby/ddooby-mart/pull/25) · [PR #26](https://github.com/Ddoobyddooby/ddooby-mart/pull/26) · [QA 원문](../../.codex-out/T11-review.md)
- 2026-12-21 codex-main 소급 정리. 아래 수치와 판정은 당시 기록이다. 코드 링크는 후속 변경을 포함한 `e148952` 기준이다.

## 1. 동작 흐름과 읽을 코드

브라우저가 장당 15MB 이하 이미지 1~10장을 서명 URL로 비공개 버킷에 직접 올린다. 서버는 각 장의 실제 디코드·크기·해시를 검증하고 보기용 사본을 만든다. 개별 verify와 수집 전체 finalize를 구분한다.

- [`apps/api/app/modules/collection/service.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/collection/service.py)
- [`apps/api/app/modules/collection/images.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/app/modules/collection/images.py)
- [`apps/api/tests/db/test_collection_api.py`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_collection_api.py)

## 2. 무엇이 문제였나

늦은 검증이 확정본을 삭제하고 이어 올리기가 막히는 문제가 있었다. `attempt_id` 도입 후에도 생성 재시도로 다른 화면 사진이 확정될 수 있었다. 이제 이 화면이 해당 시도에서 PUT 성공을 본 장만 자동 처리하고 나머지는 관리자 선택을 받는다.

## 3. 어떤 기준으로 선택했나

사용자는 HEIC를 포함한 네 형식과 원본 보관 기간을 정하고 디코더 교체에 따른 라이선스 위험을 수용했다. 개발팀은 5천만 픽셀 제한과 검증 동시 2건·디코딩 1건을 적용했다.

**사후 해설** — 파일 크기가 같아도 디코딩 메모리는 픽셀 수에 좌우된다. SHA-256은 같은 바이트인지, 시도 ID는 지금 승인하려는 작업인지 판별한다. 하나를 다른 하나의 대용으로 쓸 수 없다.

## 4. 검증 결과와 남은 위험

듀얼 재리뷰 3 통과. API 1,687건·웹 438건. 50MP JPEG 약 0.4GB, RGBA PNG 약 0.6GB로 기록됐다. 운영 메모리·Safari·휴대폰 카메라는 별도 확인한다.

**회귀 테스트 읽기** — [`test_stale_duplicate_rejection_keeps_verified_original`](https://github.com/Ddoobyddooby/ddooby-mart/blob/e14895282aa10fca5152fc074a07f00d08f28097/apps/api/tests/db/test_collection_api.py#L1102). 다른 검증에서 이미 확정한 원본이 뒤늦은 중복 거부 처리로 사라지지 않아야 한다.

## 5. 직접 확인하기

`test_collection_api.py`에서 attempt와 verify를 찾아 탭 A 요청이 탭 B 교체 뒤 도착하는 순서를 그린다. 늦은 A가 B의 파일을 지우거나 자동 승인하면 실패다.
