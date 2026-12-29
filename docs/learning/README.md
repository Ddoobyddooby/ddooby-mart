# ddooby-mart 개발 회고

[태스크 현황](../TASKS.md) · [설계](../PLAN.md) · [작성 절차](../WORKFLOW.md) · [새 회고](TEMPLATE.md)

2026-12-21 · codex-main 소급 정리 · [기준 커밋 e148952](https://github.com/Ddoobyddooby/ddooby-mart/tree/e14895282aa10fca5152fc074a07f00d08f28097). 개발 날짜와 구현 담당은 각 문서에 따로 적었다. QA 결과는 당시 보고서의 기록이며 실습은 독자가 확인할 예시다. 이후 바뀐 역할 이름은 당시 기록을 따른다.

## 먼저 따라갈 세 가지 흐름

- 환경과 요청 처리 — T01 → T03 → T05 → T06 → T10. HTTP 성공 응답을 보내도 되는 시점을 확인한다.
- 마트 가격 한 건 — T04 → T07 → T08 → T09 → T02. 상품을 연결하고 가격을 고쳐 비교한 뒤 화면에서 표시하는 책임을 구분한다. T02의 데이터는 예시다.
- 영수증 한 장 — T11 → T12 → T13 → T14a. 누가 올린 어느 버전이 외부로 전송되며 어디까지 자동화했는지 확인한다.

## 태스크별 질문

| 작업 | 회고 | 기술 결정 |
|---|---|---|
| T01 | [앱 키가 왜 로컬 DB 관리 화면에 전달됐을까?](T01-workspace.md) | [ADR-0001](../adr/0001-nextjs-fastapi.md) |
| T02 | [하단 탭이 입력 포커스를 가리면 어디를 고칠까?](T02-home.md) | [ADR-0001](../adr/0001-nextjs-fastapi.md) · [ADR-0003](../adr/0003-price-comparison.md) |
| T03 | [DB가 멈췄는데 서버는 왜 200을 반환할까?](T03-readiness.md) | [ADR-0001](../adr/0001-nextjs-fastapi.md) |
| T04 | [정정 이력의 과거 의미를 어떻게 보존할까?](T04-integrity.md) | [ADR-0002](../adr/0002-price-history.md) |
| T05 | [로그인한 사용자가 관리자 API에서 거부되는 이유](T05-admin-auth.md) | [ADR-0001](../adr/0001-nextjs-fastapi.md) |
| T06 | [저장 성공을 알렸는데 왜 마트가 사라졌을까?](T06-catalog.md) | [ADR-0002](../adr/0002-price-history.md) |
| T07 | [두 마트가 쓰는 같은 바코드는 같은 상품일까?](T07-products.md) | [ADR-0002](../adr/0002-price-history.md) · [ADR-0003](../adr/0003-price-comparison.md) |
| T08 | [같은 가격을 다시 보냈을 때 새 이력을 남길까?](T08-price-history.md) | [ADR-0002](../adr/0002-price-history.md) · [ADR-0003](../adr/0003-price-comparison.md) |
| T09 | [2+1과 일반 판매가를 어떻게 공정하게 비교할까?](T09-comparison.md) | [ADR-0002](../adr/0002-price-history.md) · [ADR-0003](../adr/0003-price-comparison.md) |
| T10 | [내 PC에서만 OpenAPI 파일이 바뀌는 이유](T10-api-contract.md) | [ADR-0001](../adr/0001-nextjs-fastapi.md) |
| T11 | [다른 탭에서 올린 영수증이 왜 확정됐을까?](T11-image-upload.md) | [ADR-0004](../adr/0004-image-boundary.md) |
| T12 | [검은 상자로 덮은 영수증에서 무엇이 남을까?](T12-redaction.md) | [ADR-0004](../adr/0004-image-boundary.md) · [ADR-0005](../adr/0005-ai-extraction.md) |
| T13 | [형식이 맞는 AI 응답도 왜 공개할 수 없을까?](T13-ai-extraction.md) | [ADR-0004](../adr/0004-image-boundary.md) · [ADR-0005](../adr/0005-ai-extraction.md) |
| T14a | [실패한 AI 추출을 다시 돌려도 돈과 결과가 꼬이지 않으려면?](T14a-extraction-recovery.md) | [ADR-0005](../adr/0005-ai-extraction.md) · [ADR-0006](../adr/0006-ai-budget-reservation.md) |
| T14b | [삭제 요청을 보낸 뒤 어떤 이미지를 410으로 표시할까?](T14b-storage-cleanup.md) | [ADR-0007](../adr/0007-image-retention.md) |
| T15 | [AI가 읽은 상품명을 어느 상품에 붙여야 할까?](T15-product-matching.md) | [ADR-0008](../adr/0008-matching-recommendation.md) |
| T16 | [체크해 둔 품목이 남이 고친 값으로 승인되지 않으려면?](T16-review-screen.md) | [ADR-0010](../adr/0010-review-confirmation.md) |
| T17 | [가격이 있는데도 왜 공개를 거부해야 할까?](T17-publish.md) | [ADR-0011](../adr/0011-published-item.md) · [ADR-0012](../adr/0012-review-retention.md) |
| T18 | [외부 가격 수집에 실패하면 어떤 날짜를 보여 줄까?](T18-reference-prices.md) | [ADR-0009](../adr/0009-reference-prices.md) |
| T19 | [비용이 $0.00으로 보이면 정말 쓰지 않은 걸까?](T19-operations.md) | 없음(ADR-0006 조회) |
| T21 | [뒤로 갔을 때도 이 가격이 유효할까?](T21-consumer-home.md) | [ADR-0013](../adr/0013-consumer-offers.md) |
| T22 | ["9,502원부터"인데 왜 6,000원짜리가 있을까?](T22-product-search.md) | [ADR-0014](../adr/0014-product-search.md) |
| T23 | [홈에서 본 행사가 왜 상세에는 없을까?](T23-product-prices.md) | [ADR-0015](../adr/0015-product-price-comparison.md) |
| T24 | [카메라를 켜는 것보다 끄는 것이 왜 어려울까?](T24-barcode-scan.md) | [ADR-0016](../adr/0016-barcode-scan.md) |
| T25 | ["평균보다 비싸요"와 "같아요"가 왜 한 화면에 나왔을까?](T25-price-check.md) | 없음(ADR-0015 계산 재사용) |
| T26 | [끝난 행사는 언제 화면에서 사라져야 할까?](T26-events-stores.md) | 없음(ADR-0013 재사용) |
| T22-F | [닫으려고 누른 Esc가 왜 목록을 다시 열었을까?](T22-F-recent-searches.md) | 없음(화면 전용) |
| T27 | [가격 이력의 오늘 점은 왜 현재가와 다를 수 있을까?](T27-price-history.md) | 없음(ADR-0015 계산 재사용) |
| T29 | [저장한 가격은 언제부터 "지난 가격"일까?](T29-pwa-offline.md) | 없음(PLAN의 캐시 방침) |
| T05-F | [비밀번호가 맞았는데 왜 실패로 셀까?](T05-F-admin-mfa.md) | [ADR-0017](../adr/0017-admin-mfa-login-limit.md) |
| T31-A | [통과한 테스트는 정말 무언가를 확인했을까?](T31-A-admin-e2e.md) | 없음(테스트 도구) |
| A01 | [꺼 둔 행사가 왜 공개할 때 되살아났을까?](A01-code-audit.md) | 없음(기존 규칙 적용) |
| A02 | [비밀값 0건은 정말 안전하다는 뜻일까?](A02-public-repository.md) | 없음(저장소 설정) |
| T32·T33 | [가장 싼 가격을 더하면 가장 싼 장보기일까?](T32-basket.md) | [0015](../adr/0015-product-price-comparison.md)(기존 규칙 적용) |
| R01-A | [접속 주소로 세는데, 그 주소는 누가 알려 줄까?](R01A-hardening.md) | 없음(계약 5.23) |
| T34 | [하트를 눌렀을 뿐인데, 왜 목록이 사라졌을까?](T34-favorites.md) | 없음(계약 5.24) |

Q01의 조건부 통과와 Q01-F 후속 판정은 [통합 QA](../../.codex-out/Q01-review.md)와 [후속 검증](../../.codex-out/Q01F-review.md)에서 확인한다. 이후 태스크는 TASKS에 연결할 때 이 목록도 갱신한다.
