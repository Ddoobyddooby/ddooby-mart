지적 있음

최신 판정(재리뷰 1) **반영 보류 해제**. S1 두 건 해소, S2 후속 수정 필요. 아래 최초 판정은 이력이다.

PR #27 **반영 보류** · 2026-12-20 codex-main 독립 리뷰. feat/T12-web e904ccbbba5e69e3d6a7ebd50da0c75bec386a5c의 3cc2c31·e904ccb 웹 변경만 검토. #28 API 제외. 경로는 apps/web/src 기준. 예외 승인 없음.

## S1-1 서버에서 읽은 유효한 가림 영역이 재저장 때 사라짐

lib/admin/redaction.ts:79-83, lib/admin/redaction-geometry.ts:8,30,35-39. 계약 5.6.2는 양수 크기를 허용한다. 기존 상자 둘 중 하나가 x=.55, y=.31, width=.25, height=.004이면 긴 변 4096px인 세로 사진에서 약 16px 높이의 strip을 가릴 수 있다. 해당 상자는 편집기에는 보이지만 저장 시 드래그 최소 크기 .005 기준에 걸려 제거된다. 다른 한 개가 남아 저장이 허용되고 가림 누락이 생긴다.

직접 실행한 합성 입력에서 parseRedaction → initialEditorState 상자 2개, saveBlocker null, buildPutBody 성공 본문 1개. 현 웹에서 새로 그린 상자에는 최소 크기가 적용되므로 계약상 허용된 기존 데이터로 재현했다. 최소 크기는 새 드래그에만 적용하고 유효한 서버 상자는 보존할 것. 변환 실패는 전체 저장을 막고 안내할 것. 작은 상자와 일반 상자를 함께 불러와 무수정 및 다른 상자 수정 후에도 두 영역이 유지되는 테스트 필요.

## S1-2 사진이 표시되지 않아도 가림 완료 요청 가능

components/admin/collections/redaction-editor.tsx:106-110,155-158,182,219-229,257. display GET만 지연·실패시키고 미처리 영수증을 열면 이미지 로드 상태와 무관하게 ‘가릴 정보 없음’을 체크하거나 가운데 상자를 추가해 저장할 수 있다. PUT이 성공하면 검수 화면에서 사진을 볼 수 없는 상태로 가림 완료 처리가 가능하다. 자동 저장은 없고 사용자 조작이 필요하다. 현재 이미지 로드 성공과 유효 크기를 확인하기 전에는 편집·확인·PUT을 차단하고 실패 안내와 재시도를 제공할 것. 로드 전·실패·복구 시 PUT 호출 수 검증 필요.

## S2-1 해제 확인이 다른 버전으로 넘어감

components/admin/collections/redaction-editor.tsx:43,106-125,129-136,257-284. A에서 해제 확인을 연 채 다른 탭이 B를 저장한 뒤 현재 탭의 저장을 누르면 409가 된다. 다시 불러온 뒤 기존 확인 버튼을 누르면 B의 id로 DELETE한다. 잠금 중 자동 요청은 없지만 A에 대해 열었던 확인이 B에 적용된다. 리듀서에서 saving → conflict → editing(B) → deleting(B) 확인. 확인 대상 id를 고정하고 저장·충돌·재조회 시 확인을 닫아 새 확인 없이는 B를 삭제할 수 없도록 검증할 것.

## S2-2 미저장 작업과 진행 중 잠금이 사진 전환에서 소실

components/admin/collections/redaction-editor.tsx:51-60,267, redaction-gallery.tsx:38,64-72,87-90, app/admin/collections/[id]/page.tsx:48. A에 그린 뒤 닫기 또는 B 가리기를 누르면 경고 없이 A가 사라진다. beforeunload는 문서 내 전환을 보호하지 않는다. 저장 중에도 B로 이동 후 A를 다시 열 수 있어 이전 응답이 갤러리만 갱신하고 새 편집기는 오래된 base를 유지할 수 있다. dirty 이탈 확인과 busy 전환 차단을 상위에서 관리하고 목록 이동·뒤로 가기까지 검증할 것.

## S3 키보드 안내 및 포커스

components/admin/collections/redaction-editor.tsx:89-103,194-211. 상자 목록의 보조 설명에 y와 높이가 없어 위아래 이동·높이 변경 결과를 알기 어렵다. 마지막 행 삭제 후 포커스 이동 처리도 없다. 네 값과 변경을 읽어 주고 삭제 후 인접 행 또는 추가 버튼으로 포커스를 옮길 것.

## 검증과 해제 조건

- 지정 워크트리에서 vitest run --no-cache 대상 6파일 101개, 웹 전체 21파일 489개 통과. 별도로 실제 TS 모듈을 메모리에서 변환해 위 합성 입력 및 상태 전이 실행. 나머지 UI 경로는 소스 추적이다.
- 회전 적용 display 기준 client 좌표와 동일 뷰포트 rect 사용, 경계 자르기·0 크기·50개 제한, 포인터 캡처·취소, 가릴 항목 안내, 0개 확인, 영수증 해제 경고, 서버 이미지별 ai_ready 집계 확인. 409 mismatch는 재조회 전 잠금, 자동 재시도 없음. 연결 유실 시 결과 확인 안내가 있으나 실패로 단정하는 문구는 결과 불명으로 바꾸는 편이 정확하다.
- 변경 경로에 좌표·바이트를 로그·URL·localStorage·오류 보고로 내보내는 호출을 찾지 못함. 스트리밍 확인을 위해 기존 lib/api-proxy-handler.ts:104-112까지 추적. redacted 테스트에서 첫 청크·no-store·nosniff·CSP sandbox 확인. CORP는 같은 처리 경로의 공통 테스트에서 확인했고 redacted 전용 단언 추가 권장.
- 실제 브라우저 배율·회전·스크롤·터치·보조기기, 운영 오류 수집·원격 저장소·실제 AI 전송은 확인 필요. S1 두 건 수정과 명시한 회귀 검증 후 독립 재리뷰로 보류 해제 판단. S2·S3 처리 결과도 함께 공유 요청.

## 재리뷰 1

지적 있음 · **반영 보류 해제** · 2026-12-20 codex-main. PR #27 e904ccb → 96ca3eddfbab4ae644e98189b3351a20a64bf610 웹 11파일. #28 API 제외. S0·S1 잔여 확인 없음. 예외 승인 없음. 아래 UI 경로는 components/admin/collections 기준.

### 이전 지적과 검증

- S1-1 해소. 두 커밋의 실제 TS 모듈을 메모리에서 실행했다. 일반 상자와 높이 .004 상자를 함께 파싱해 무수정 및 일반 상자만 이동 후 본문을 비교하니 이전은 각각 1개, 수정본은 각각 2개였다. redaction-editor-actions.test.ts:53-58은 PUT 본문 두 개와 base를 검사하므로 이전 누락을 잡는다. redaction.test.ts:50-58은 변환 실패 시 전체 차단도 검사한다. 다른 상자 이동 후 보존은 직접 검증한 사례로 자동화 권장.
- S1-2 해소. 로드 전 noPii 시도 후 saveBlocker가 이전 null에서 image로 바뀌었다. 이미 유효한 상자 두 개가 있는 상태로 performSave를 호출해 loading·failed·ready 순서로 PUT 누적 0·0·1회 확인. redaction-editor-state.test.ts:13-21은 추가·확인 차단과 차단 사유를 검사한다. actions.test.ts:39-51의 빈 상자 사례만으로는 noPii가 거절돼 need_confirm으로도 통과할 수 있으므로 기존 상자 사례 추가 권장. 화면의 자연 크기 검사·재시도 연결은 소스 확인.
- S2-1 해소. 확인 대상 id 불일치 및 A 확인 → 저장 409 → B 재조회 → DELETE 0회 테스트 확인. S2-2 부분 해소. 일반 전환은 보호하나 아래 우회 경로가 있다.
- S3 코드상 해소. 네 값 낭독·삭제 후 행 또는 추가 버튼 초점 연결 확인. 실제 보조기기 확인 필요.

### 잔여 및 수정 과정에서 발견한 S2

1. **S2 전환 확인이 저장 잠금을 우회한다.** redaction-gallery.tsx:56-59,69-78. A 편집 → B 전환 확인을 열고 그대로 A 저장 → 응답 전 ‘버리고 옮기기’. 인라인 확인이 남아 busy를 검사하지 않고 switchTo를 호출한다. A를 다시 열면 이전 응답이 갤러리만 바꿀 수 있다. busy 진입 시 확인을 취소하고 최종 전환 시에도 busy를 검사할 것. 지연 PUT 중 확인 버튼으로 전환이 안 되는지 검증 필요.
2. **S2 뒤로 가기 기록 누적 후 이탈 보호가 꺼진다.** use-leave-guard.ts:39-53,57-63. 목록 → 상세 → 편집·저장 → 재편집하면 상세 기록이 원본 포함 3개다. 뒤로 가기 후 기록을 다시 쌓고 ‘나가기’를 누르면 go(-2)가 같은 상세로 이동한다. 이때 active가 유지되면 bypass가 true로 남아 다음 링크·새로고침을 보호하지 못한다. 보호 기록을 식별해 재사용하고 실제 이탈하지 않으면 보호를 복구할 것. 반복 저장과 직접 진입을 포함한 브라우저 검증 필요.
3. **S2 늦은 재조회가 새 편집이나 저장 결과를 덮는다.** redaction-editor.tsx:48,58,86,141,291 및 lib/admin/redaction-editor-actions.ts:57-65. 결과 불명 상태에서 GET을 보류하고 상자 추가 후 PUT 성공(B), 뒤늦게 GET(A) 완료 순서로 실제 액션·리듀서를 실행했다. 편집 중 3개까지 늘었고 저장 직후 B였던 id가 A로 복귀했다. 재조회 중에는 재조회 버튼만 잠긴다. GET도 편집·저장·전환 잠금에 포함하거나 오래된 응답을 갤러리와 편집기 양쪽에서 무시할 것. 지연 응답 순서 테스트 필요. 서버 데이터 손상은 확인되지 않았다.
4. **S2 프록시 연결 유실 시 결과 불명 안내 누락.** lib/admin/redaction.ts:122-126, redaction-editor.tsx:141. 503 출처 확인을 위해 기존 웹 lib/api-proxy-handler.ts:73-92와 lib/admin/collections-client.ts:46-55까지 추적했다. API 요청 뒤 헤더 시간 초과·연결 단절도 503 SERVICE_UNAVAILABLE이 된다. 직접 분류 결과 unavailable로 재조회 버튼이 없다. 미반영이 보장된 코드만 별도 처리하고 그 외 503은 uncertain으로 분류할 것. redaction.test.ts:94-95 중복 사례 하나를 프록시 503으로 교체 권장.

대상 워크트리에서 node_modules/.bin/vitest run --no-cache 웹 22파일 511개 통과. 전환 확인과 이력 보호는 소스 추적이며 관련 자동 테스트를 찾지 못했다. 실제 브라우저·원격 상태·실제 저장/AI 전송은 확인 필요. 제품·테스트 코드 변경 없음.

## 재리뷰 2

지적 있음 · **반영 보류 해제 유지** · 2026-12-20 codex-main. PR #27 96ca3ed → 60280bba9da4a2a592ab243274f21a19531ad1e1 웹 변경 10파일. #28 제외. 이전 재현 경로 4건은 해소됐고 ②에서 별도 경로로 S2 1건이 남는다. 새 S0·S1은 발견하지 못했다.

### S2 앱 링크 이동이 완료되지 않으면 이후 편집도 보호되지 않는다

apps/web/src/components/admin/collections/use-leave-guard.ts:22-31,47,50-57. 미저장 상태에서 목록 링크 → 나가기 → router.push가 지연되거나 취소돼 같은 편집기가 유지됨 → 추가 편집 후 다른 링크 또는 새로고침. bypass가 true인 채로 남는다. dirty가 계속 true면 [active] 효과가 다시 실행되지 않아 다음 이동도 확인 없이 허용한다. 실제 훅을 메모리에서 변환해 router.push가 화면을 바꾸지 않는 모의 환경에서 active=true로 재렌더했다. beforeunload와 링크 click의 preventDefault 호출이 승인 전 각각 true, /list 이동 요청 후 각각 false였다. 실제 Next 라우터에서 이동 취소 빈도는 확인 필요. 앱 내부 router.push는 클릭 가로채기를 다시 거치지 않으므로 지속되는 bypass를 제거하고, 이동이 보류된 상태에서 새 편집 후 두 이벤트가 다시 차단되는지 회귀 검사할 것을 권장한다.

### 이전 지적 및 테스트

1. 전환 확인 우회 해소. redaction-gallery.tsx:49-65,76에서 busy 시 확인을 닫고 숨기며 최종 switchTo도 재검사한다. redaction-editor.tsx:57-69에서 조회까지 busy로 전달한다. redaction-switch.test.ts는 최종 확인 분기를 포함한 판단 함수만 검증한다. 지연 PUT 중 실제 확인창 제거와 이벤트 연결은 소스 확인이다.
2. 반복 편집 시 이력 누적과 go(-2) 경로 제거 확인. 앱 안 뒤로·앞으로 가기는 합의된 예외로 미저장 작업이 사라질 수 있다. redaction-editor.tsx:302의 미저장 문구는 dirty이면서 진행 중·충돌이 아닐 때만 표시된다. 이력 관련 자동 회귀 검사는 확인하지 못했다.
3. 늦은 조회 덮어쓰기 해소. redaction-editor-actions.test.ts:137-180은 GET을 보류하고 상자 수 유지, 추가 PUT·중복 GET 차단, 응답 id 반영, 실패 후 충돌 잠금과 불명 상태 복귀, 정상 편집 중 조회 거부를 검사한다. 해제 시도는 removing이 null이라 단독으로 잠금을 입증하지 못하나 reducer의 askRemove와 performRemove 모두 editing을 요구한다.
4. 프록시 503 분류 해소. redaction.test.ts:93-105에서 SERVICE_UNAVAILABLE·DATABASE_UNAVAILABLE·코드 없음은 uncertain, STORAGE_UNAVAILABLE은 unavailable, VERIFY_BUSY는 busy로 구분한다. redaction-editor.tsx:137,280-292에서 불명 시 재조회 버튼 연결 확인. 기존 얇은 상자 보존 및 미로드 저장 차단 보강도 actions.test.ts:118-134에서 확인했다.

대상 워크트리 apps/web에서 node_modules/.bin/vitest run --no-cache 직접 실행, 23파일 519개 통과. git diff --check 96ca3ed 60280bb 통과. 실행 전후 대상 워크트리 clean. 실제 브라우저·원격 PR·실제 저장과 AI 전송은 확인 필요. 제품·테스트 코드 변경 없음.

## 재리뷰 3

통과 · **반영 보류 없음** · 2026-12-20 codex-main. PR #27 웹 60280bb → a0703d43ce0460787a306361f152366a547bbe81 변경 3파일. #28 제외. 재리뷰 2 S2 해소. 변경 범위에서 새 결함과 병합 전 필수 조치 없음.

- apps/web/src/components/admin/collections/use-leave-guard.ts:23-39에서 leave는 확인 상태를 비우고 push만 호출한다. leave-guard-core.ts:17-36에서 활성 기간 동안 두 이벤트를 계속 보호하며 클릭 등록·해제 모두 capture를 사용한다.
- 두 커밋의 실제 훅을 메모리에서 변환해 React 상태·효과, DOM과 라우터를 모의했다. 첫 링크 차단 → leave → /admin/collections로 push 1회, 화면 유지 → active=true로 다시 렌더 → 다른 링크와 beforeunload 순으로 실행했다. 두 이벤트의 defaultPrevented는 60280bb에서 false/false, a0703d4에서 true/true였다. 수정본은 두 번째 확인 주소에 ?next=2까지 유지했고 비활성화 후 false/false였다.
- 대상 apps/web에서 node_modules/.bin/vitest run --no-cache 직접 실행 24파일 523개 통과. git diff --check 60280bb a0703d4 통과. 대상 워크트리 실행 전후 clean. 제품·테스트 코드 변경 없음.
- 선택 후속(TASKS 후보)으로 실제 React에서 이동 지연 중 재편집 후 이탈 확인을 자동화할 수 있다. leave-guard-core.test.ts의 push 모의 함수는 훅과 연결되지 않아 훅 자체의 회귀는 잡지 못한다. 실제 브라우저 대화상자·Next 라우팅과 원격 PR 상태는 확인 필요.
