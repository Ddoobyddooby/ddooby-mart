통과

# T11 독립 듀얼 리뷰

- API·DB·Storage PR #24 `4ed7bd0499c1f6b344ccced61b11b09be8a7af0d`, 기준 main `7f9d98b`. 웹 PR #25 `4ed7bd0..3d86ea3b2e3e61492241f2eece1a1c54bd623ac8`.
- 판정은 **반영 보류**. 아래 S1의 해제 조건을 충족한 고정 커밋에서 재검증한다. claude-review 산출물을 열지 않은 상태에서 판정했다.

## API·DB·Storage

### S1-1. HEIC 디코더가 알려진 메모리 손상 영향 버전을 로드한다

- 근거는 `apps/api/pyproject.toml:9`, `apps/api/app/modules/collection/images.py:21`, `:114`, `:128`. 잠금 파일의 `pi-heif 1.4.0`을 설치하고 `pi_heif.libheif_info()`가 **libheif 1.23.0 / libde265 1.1.0**을 반환하는 것을 직접 확인했다. libheif 권고는 1.22.0–1.23.1을 CVE-2026-84383 영향 범위로 명시하며 1.23.2에서 해당 결함을 수정했다. HEIC를 올린 관리자가 verify하면 프로세스 안에서 네이티브 디코드를 실행한다. 입력은 외부에서 받은 HEIC일 수 있으며 픽셀 상한·디코드 직렬화는 라이브러리 내 메모리 손상을 해결하지 않는다. pi-heif 1.4.0은 유지보수가 종료된 최종 릴리스다. [패키지 릴리스](https://github.com/bigcat88/pillow_heif/releases/tag/v1.4.0) · [패키지 저장소](https://github.com/bigcat88/pillow_heif) · [CVE-2026-84383 영향 및 수정 버전](https://security-tracker.debian.org/tracker/CVE-2026-84383)
- 해제 조건은 보안 수정이 반영되고 유지보수되는 디코더를 잠금 파일에 고정하고 배포 대상 아키텍처의 실제 libheif 버전을 확인하는 것이다. 정상 HEIC, 회전, 한도, 메타데이터, 거부 응답을 회귀 검증한다. Pillow는 13.0.0을 고정하고 JPEG 관련 보안 수정이 포함된 릴리스 공지와 대조했다. [Pillow 13.0.0 릴리스](https://github.com/python-pillow/Pillow/releases/tag/13.0.0)

### S1-2. 늦게 끝난 verify가 이미 확정한 이미지의 파생본을 삭제한다

- `apps/api/app/modules/collection/service.py:300`, `:332`, `:345`, `:370`, `apps/api/app/modules/collection/repository.py:174`. 같은 슬롯의 verify 두 건이 PENDING을 읽는다. 먼저 끝난 요청이 파생본을 저장하고 슬롯을 VERIFIED로 만든 뒤 finalize가 UPLOADED를 커밋한다. 늦은 요청은 같은 경로에 파생본을 쓴 후 UPLOADED를 보고 취소 처리 분기를 탄다. DB가 참조하는 파생본을 지우고 409를 낸다. 계약 5.5.5의 동시 verify 멱등 약속과 충돌한다.
- 일반 JPEG 1장과 두 verify 사이의 순서만 고정한 격리 테스트(Storage v1.90.1과 프로젝트 고정 v1.106.5)에서 먼저 끝난 verify 200, finalize 200, 직후 display 200을 확인했다. 늦은 요청 완료 후 **verify 409, display 404**였다. 이후 재검증은 VERIFIED를 반환하는 경로에서 끝나 재생성할 수 없다.
- 해제 조건은 잠금을 잡고 읽은 현재 슬롯·수집 상태에 따라 멱등 성공과 정리를 결정하고 DB가 참조 중인 경로의 삭제를 막는 것이다. 같은 슬롯 verify 두 건과 finalize 경합에서 둘 다 200이고 display 바이트가 남는 회귀 테스트를 추가한다. 취소 경합에서 고아 파생본을 치우는 기존 검증도 유지한다.

### S1-3. 파일 PUT 후 verify가 끊긴 슬롯은 서명 발급 단계에서 이어 올리기가 멈춘다

- `apps/api/app/modules/collection/service.py:229`, `:237`, `apps/api/app/modules/collection/storage.py:101`, `apps/web/src/lib/admin/upload-machine.ts:120`, `:319`, `:362`. 이미 원본이 있는 PENDING 슬롯에 upload-url을 부르면 Storage가 같은 경로에 업로드 서명 발급을 거절한다. 기존 키로 생성 재시도해도 PENDING 슬롯에 URL을 다시 발급하는 단계가 같다. 브라우저는 새 URL을 받아야 PUT·verify로 진행해서 이 단계에서 멈춘다.
- 격리 브라우저에서 일반 JPEG를 PUT한 직후 verify가 시작되지 않은 상태로 상세를 열었다. 파일 선택 후 upload-url 503, 슬롯 PENDING 유지, 화면은 ‘올리지 못했어요’와 ‘다시 올리기’를 표시했다. 정상 전단지 신규 업로드는 같은 환경에서 완료됐다. 프로젝트 고정 Storage v1.106.5의 API 격리 재검증은 upload-url 503, 같은 키 create 503, 직접 verify 200을 반환했다.
- 해제 조건은 이미 올라간 파일을 확인하는 경로를 제공하고, 관리자가 기존 원본을 확인할지 새 파일로 바꿀지 구별하게 만드는 것이다. 브라우저 재진입과 같은 키 생성 재시도에서 PUT 성공·verify 전, verify 응답 소실, 객체 없음의 세 경계를 확인한다. 재선택한 파일과 서버가 검증·확정한 파일이 같아야 한다.

### S2-1. 통합 테스트가 공유 Storage 포트로 요청을 보낸다

- `apps/api/tests/db/test_collection_api.py:755`. `TEST_SUPABASE_URL`만 격리 포트로 지정해도 이 테스트의 서명 URL은 localhost:54321로 고정된다. 첫 독립 실행에서 공유 Storage에 789B 테스트 JPEG 한 개가 올라갔다. Storage 로그의 요청 경로와 시각을 격리 측 서명·조회 요청과 대조했고 해당 ID의 공유 수집 행과 이미지 행은 각각 0건이었다. 테스트 객체 하나를 Storage API로 삭제해 200과 해당 객체 0건을 확인했다.
- 브라우저용 URL도 테스트 인스턴스의 설정으로 산출하고, 테스트 클라이언트가 격리 환경 바깥으로 요청하지 않도록 검증한다.

### S2-2. Storage 스트림 오류 경로에서 닫기와 오류 매핑이 일관되지 않다

- `apps/api/app/modules/collection/storage.py:69`, `:167`, `apps/api/app/modules/collection/router.py:225`. Open에서 헤더가 HTTP 400이면 `_not_found()`가 본문을 읽는다. 이때 읽기 오류·타임아웃은 현재 try 범위 바깥에서 발생해 연결을 명시적으로 닫지 않고 503으로 변환되지 않는다. 본문을 읽는 중 연결이 끊기면 HTTP 헤더가 이미 전송됐을 수 있다. Starlette의 ASGI 2.4 분기는 send 오류 시 background 실행 전에 종료하며, 청크 이터레이터의 finally는 이터레이터를 종료해야 실행된다.
- 헤더 및 오류 본문 파싱까지 하나의 소유권 범위로 관리한다. 정상 완료·중간 연결 종료·Storage 오류 본문 읽기 실패 각각에서 응답과 클라이언트를 닫았는지 계측한다. 읽기 20초는 각 읽기의 대기 시간이다. 디코드 대기와 스트리밍 전체 수명은 별도 제한이 없다. 호스팅의 시간·동시 연결·메모리 한도는 확인 필요.

### S2-3. DB 제약의 열 조합과 중복 제외 조건이 문서보다 느슨하다

- `supabase/migrations/20261214090000_t11_collections.sql:104`, `:112`, `:126`, `:181`, `:212`. VERIFIED의 필수 열 검사에 height가 없다. width가 있고 height가 null이면 픽셀 CHECK가 UNKNOWN이라 PostgreSQL에서 허용된다. 격리 PostgreSQL에서 이 조건식이 UNKNOWN을 내는 것을 확인했다. 중복 제외는 실제 수집의 CANCELLED 여부가 아니라 갱신 가능한 released_at을 신뢰한다. 현재 API의 정상 verify는 두 크기를 쓰고 cancel은 두 테이블을 한 트랜잭션에서 바꾼다. DB 제약은 이후 단계에서 추가할 저장 경로의 불일치를 걸러내지 못한다.
- width·height 동시 존재 및 픽셀 범위를 강제하고, 중복 해제가 취소 전이와 같은 DB 규칙을 따르도록 보강한다. 향후 T14·T16의 중복 해제 결정과 충돌하지 않도록 전이 단위로 검증한다.

### S3-1. cancel의 Storage 설정 누락 503이 OpenAPI에 없다

- `apps/api/app/modules/collection/router.py:167`, `apps/api/app/modules/collection/storage.py:186`, `docs/api/contract.md:610`. 취소도 Storage 의존성을 먼저 받기 때문에 URL·비밀 키가 없으면 핸들러에 진입하기 전에 503 STORAGE_UNAVAILABLE이 된다. OpenAPI에는 이 오류가 선언돼 있지 않다. Storage가 설정돼 있다가 삭제만 실패한 경우에는 200으로 취소가 유지된다.
- 설정 누락과 DB 커밋 뒤 객체 삭제 실패를 계약과 OpenAPI에 반영하고 각각 회귀 검증한다.

## 웹

### S2-4. 이어 올리기·개별 재시도에서 동시 2장 제한이 적용되지 않는다

- `apps/web/src/lib/admin/upload-machine.ts:254`, `:387`, `:397`. 동시 제한은 runSlots 호출마다 새 대기열로 계산한다. 3장 이상이 남은 상세 화면에서 서로 다른 슬롯의 파일을 차례로 고르면 각각 runSlots([position])를 실행해 동시 2장 한도를 넘을 수 있다. 취소 후 기존 큐가 살아 있고 취소 실패로 빠르게 복구되면 새 신호를 쓰는 슬롯도 생길 수 있다. 업로드 단계별 테스트는 있지만 컨트롤러 전체 대기열을 검증하지 않는다.
- 슬롯을 하나의 대기열에 넣고 현재 작업 세대와 AbortSignal을 공유한다. 3개 이상 개별 선택과 취소 실패 후 재시도에서 최대 동시 2개와 슬롯별 단일 처리를 확인한다.

### S2-5. 취소가 곧 삭제 완료라고 표시한다

- `apps/web/src/app/admin/collections/[id]/page.tsx:65`, `apps/api/app/modules/collection/service.py:257`, `:394`. Storage 삭제가 실패해도 200 CANCELLED를 반환하고 후속 정리가 남는다. 상세는 이 경우에도 ‘사진을 지웠어요’라고 표시한다. 개인정보가 들어 있는 원본의 삭제 완료 여부를 사용자에게 잘못 전달한다.
- 취소 완료 상태를 표시하고 실제 삭제 완료 문구는 삭제 결과를 확인할 수 있을 때 사용한다. 기존 삭제 실패·재시도 테스트에 대응하는 화면 상태를 검증한다.

## 검증 기록

- 프로젝트 고정 Supabase CLI 3.6.0·Storage v1.106.5에서 `CI_FORBID_SKIPS=1`로 기존 API **1649건 통과, skip 0**. 하드코딩된 테스트 한 건은 테스트 러너에서 해당 PUT의 목적지만 격리 주소로 연결했다. 첫 실행에서 누락된 docs·OpenAPI 스냅숏을 고정 커밋으로 복원한 뒤 전 범위를 다시 실행했다. 이 과정에서 발견한 공유 버킷 테스트 객체 1건은 S2-1에 기록한 대로 삭제했다.
- 독립 추가 확인은 3건이다. 검증·확정 경합과 이어 올리기는 두 회귀 기대가 실패했다. 신규 인증 행렬은 9개 T11 API 동작 × 토큰 없음·publishable·일반 로그인·비활성 관리자 조합의 **401/403 36건**과 실제 활성 관리자 원본/파생본 **200 2건**을 확인했다. 활성 관리자가 받은 원본 바이트는 업로드 바이트와 같았다.
- 격리 환경 정리 전 Auth 사용자·관리자·수집 행·수집 버킷 객체가 각각 0개였다.

- 원본·파생본 보호는 공통 관리자 의존성, `app` 스키마 RLS·열 권한, 비공개 버킷과 대상 버킷을 허용하는 일반 역할 정책의 부재로 구성된다. 기존 Storage 권한 테스트는 키 없음, publishable key, 일반 로그인 사용자의 목록/읽기/쓰기/서명 발급 거부를 확인했다. 브라우저 로그아웃 뒤 같은 출처 원본 endpoint는 401을 반환했다. 운영 Storage의 실제 정책·로그와 서명 만료는 확인 필요. [Supabase 비공개 버킷](https://supabase.com/docs/guides/storage/buckets/fundamentals) · [서명 업로드 URL](https://supabase.com/docs/reference/javascript/storage-from-createsigneduploadurl)
- 원본은 업로드 바이트를 유지하고 파생본은 새 RGB 버퍼로 다시 저장한다. 기존 정상 이미지/회전/GPS 테스트를 확인했다. EXIF·GPS 원본 보존은 사용자 결정이며 ICC는 계약에서 허용하는 예외다. 외부 AI 전송 전 마스킹은 T12, 24시간 만료·미참조·취소 객체 및 검수 후 30일 삭제 실행은 T14 범위다.
- API 정적 검사 Ruff·포맷·Pyright 통과. OpenAPI JSON과 TypeScript를 격리 복제본에서 재생성해 양쪽 SHA-256 일치를 확인했다. 웹 Vitest 408건, ESLint, TypeScript, prod 빌드 통과. 지정 SHA와 연결된 기존 GitHub CI 4개 잡은 PR별 모두 SUCCESS였다. 새 원격 CI를 실행하지 않았다.
- 프록시는 브라우저 Cookie·Authorization 헤더를 버리고 관리자 경로에 서버 세션 토큰만 넣는다. 원본에 쓰는 보호 헤더는 응답 허용 목록으로 전달하며 관리자 캐시는 no-store, 공개 경로에는 세션 조회가 없다. 업스트림 응답 본문은 버퍼링 없이 전달한다. 기존 Vitest에서 헤더 15초 경계·취소 신호 전달을 확인했다. 응답 본문 전체의 읽기 기한은 따로 설정하지 않으며 운영 환경의 연결 종료 전파는 확인 필요.
- Ego Browser에서 390px 신규·업로드 완료 상세, 1280px 이어 올리기 화면에 가로 넘침이 없었다. 관리 화면 CSP nonce가 연속 응답에서 바뀌고 strict-dynamic·no-store를 포함했다. 공개 홈에는 관리자 CSP nonce가 없었다. 390px에서 일반 JPEG의 새 수집 → PUT → verify → finalize → 상세 이미지 렌더링을 확인했다. 원본 요청 200, SHA-256 동일, attachment·private no-store·nosniff·CSP sandbox·CORP same-origin을 확인했다. 해당 상세 DOM에서 파일명과 서명 URL을 찾지 못했다. 접근성은 파일 선택·레이블·상태 텍스트 점검 수준이며 스크린리더, 운영 브라우저·모바일 실기기는 확인 필요.
- 이 리뷰는 기존 방어 테스트, 소스·의존성 검토, 일반 JPEG를 이용한 저장 흐름 확인으로 진행했다. 네이티브 CVE는 설치한 라이브러리 및 공식 권고로 판정했다. 배포 자원 상한, 악성 HEIC·폴리글랏을 통한 우회, 실제 네트워크 중단 시 장시간 자원 정리는 확인 필요.

## 재리뷰 1

지적 있음

2026-12-14 · **PR #24·#25 반영 보류 유지**. API 7f98ad948135e0e44f7903ef5dab635aa14ec4a8, 웹 558c5c7c5c47fffd42a431e6e4475b3db478420b. 두 SHA의 API·마이그레이션은 동일하다. 다른 리뷰 결과를 열지 않고 이전 지적과 수정 경로만 검증했다.

### S1-3 미해제 — 교체 충돌 후 선택하지 않은 원본을 자동 확정

- apps/web/src/lib/admin/upload-machine.ts:455,472-476,500-503,531-534,627-631, apps/api/app/modules/collection/service.py:273-284,372-376,442-443, router.py:177-180. 일반 이어 올리기 세 경계와 단독 replace는 통과했다. verify는 슬롯 ID만 받아 선택한 시도와 현재 파일의 동일성을 확인하지 않는다.
- 한 장 수집에서 A(JPEG) 교체 PUT 후 A 검증의 파생본 저장 직전에 다른 화면 역할의 요청으로 B(PNG) 교체 PUT을 완료했다. 격리 API에서 최초 verify 409 upload_replaced → replace=false 조회 uploaded=true → 재검증 200 → finalize 200, 내려받은 원본은 **B와 바이트 일치, A와 불일치**였다. 같은 응답 순서를 준 웹 컨트롤러는 A를 한 번 PUT하고 verify 2회, finalize 1회 후 done이 됐다. B 사용 동의를 묻지 않는다. upload-machine.test.ts:604-619가 이 재검증을 성공으로 기대한다. 코드상 B가 첫 verify 진입 전에 올라가면 409 없이 현재 B를 검증할 수도 있다.
- 해제 조건은 발급·조회한 시도 식별자를 verify에 연결하고 최초 조회와 최종 잠금 시 대조하는 것이다. 교체 경합에서 진 요청에 승자의 URL을 발급하지 말고, 불일치·출처 불명 PUT 충돌은 자동 확정을 멈추고 다시 선택하도록 한다. 검증 전·도중 교체와 동시 replace에서 다른 원본을 자동 확정하지 않는 API·웹 회귀 검증이 필요하다.

### S2-R1 — 취소가 끝난 뒤 새 업로드 경로가 발급됨

- apps/api/app/modules/collection/service.py:267-284, repository.py:162-174, supabase/migrations/20261214090000_t11_collections.sql:181-191,211-220. replace의 사전 상태 조회와 rotate 사이에 실제 cancel을 완료시켰다. cancel 200 및 objects_deleted=true 뒤 replace 200, 새 URL PUT 200, 상세 CANCELLED, 원본 1개를 확인했다. 과거 URL의 수명과 별개로 취소 후 새 시도가 생성됐다.
- 수집 → 슬롯 순으로 잠그고 UPLOADING·PENDING·예상 시도를 같은 트랜잭션에서 확인한다. 취소가 선행하면 409 not_uploading과 경로 불변, URL 미발급을 검증한다.

### S2-4 부분 해제 — 취소 실패 뒤 대기 중인 장을 재시도할 수 없음

- apps/web/src/lib/admin/upload-machine.ts:369-378,675-685, upload-machine.test.ts:698-721, apps/web/src/components/admin/collections/upload-slots.tsx:95,123-137, new-collection-form.tsx:87-105. 동시 2장 제한과 세대 분리는 통과했다. 신규 3장 중 2장 진행 중 취소 503이면 큐를 비우면서 셋째는 ready로 남는다. 기존 테스트가 직접 부르는 711행 resume()을 빼고 화면에 있는 1·2번 재시도만 하면 [verified, verified, ready]에서 멈췄다. 셋째는 버튼이 없고 자동 확정되지 않는다.
- 취소 실패 때 대기 장을 다시 큐에 넣거나 각 장을 재시도 가능한 실패로 전환한다. 화면에 노출된 동작만으로 동시 2장 이내에서 완료되는지 확인한다.

### S2-5 부분 해제 — 이전 시도 원본이 남아도 삭제 완료로 표시

- apps/api/app/modules/collection/service.py:277-280,503-505, apps/web/src/components/admin/collections/cancel-collection.tsx:76-82. 현재 경로 삭제 실패의 false와 재시도 처리는 통과했다. 정상 JPEG 업로드 후 replace의 옛 원본 삭제만 실패시키고 Storage를 복구하면 cancel **두 번 모두 objects_deleted=true**, 두 번 모두 옛 원본 1개가 남았다. 현재 경로만 지우고 전체 사진 삭제를 안내한다.
- 과거 시도까지 삭제를 확인할 수 없다면 취소·현재 경로 처리만 안내하고 잔여 정리 가능성을 표시한다. 전체 삭제를 보장하려면 수집별 과거 경로까지 추적·정리하고 재시도 결과와 대조한다. T14 고아 정리와 별개로 현재 완료 문구를 검증한다.

### 해제 및 검증 근거

- S1-1 해제. 잠금 설치한 pillow-heif 1.9.0에서 macOS arm64 libheif 1.23.7, libde265 1.1.3 확인. 사용자 휠 위험 수용은 서버 내부 실행 범위다. 배포 환경은 확인 필요.
- S1-2 해제. 늦은 verify·finalize 뒤 display 보존, 중복 거부 경합, 취소·교체 시 파생본 정리 테스트 통과. S2-1 격리 포트 검증, S2-2 스트림 오류·전송 중단 시 닫기, S2-3 크기 쌍·취소 트리거, S3-1 설정 누락 503 및 삭제 실패 응답 해제. verify 세마포어와 디코드 잠금은 각각 획득 뒤 finally로 반환하며 포화·복구 테스트에서 누수를 관찰하지 않았다.
- 직접 실행한 기존 테스트는 웹 Vitest 427건, 격리 Supabase CLI 3.6.0 / Storage v1.106.5의 test_collection_api.py 및 test_collection_storage_stream.py 84건 전부 통과(건너뜀 0). 임시 복제본에서 추가한 API 재현 3건은 위 현상을 확인했고 웹 회귀 기대 2건은 실패했다. 종료 전 수집·이미지·Storage 객체·Auth 사용자 각 0건, 격리 인스턴스와 볼륨 제거 확인. 공유 환경은 사용하지 않았다.
- 이번 회차 실브라우저·전체 API 1679건·원격 CI는 직접 확인하지 않았다. 웹 증거는 컨트롤러 실행과 실제 화면 호출부 대조다. 보류 해제에는 S1-3 해결 및 위 수정 회귀 재검증이 필요하다.

## 재리뷰 2

**지적 있음 · 반영 보류 유지** — API #24 628c2be, 웹 #25 c5fa18b(공통 기준 628c2be). S1-3 부분 해제, S2-R1·S2-4·S2-5 해제. 독립 판정이며 예외 승인 없음.

### S1-3 잔존 — 생성 응답 유실 후 같은 키로 재시도하면 다른 화면의 사진을 자동 확정

- apps/web/src/lib/admin/upload-machine.ts:277-287,300-303,320-331,706-712 및 components/admin/collections/new-collection-form.tsx:78-81. apps/api/app/modules/collection/service.py:200-210,247-251. 선택한 File 객체가 같아도 서버 원본은 바뀔 수 있다. 재요청 응답의 현재 attempt_id를 그대로 신뢰하므로 verify의 대조도 통과한다.
- A가 JPEG 한 장으로 생성을 요청해 서버는 201로 저장했지만 A는 응답을 받지 못한다. B가 목록에서 해당 수집을 열어 PNG로 교체 PUT한 뒤 검증 전 또는 직후에 중단한다. A에서 선택을 바꾸지 않고 다시 시작한다. 격리 API에서 같은 키 재요청은 200이며 전자는 uploaded=true와 B의 시도, 후자는 VERIFIED와 빈 uploads를 반환했다. 웹과 같은 순서로 verify 후 finalize 또는 finalize만 호출하면 200이고 두 경우 모두 원본이 B의 PNG와 바이트 일치했다.
- 별도 임시 Vitest에서 최초 네트워크 오류 후 위 두 응답을 대입했다. A의 PUT은 모두 0회, verify는 각각 1·0회, finalize는 모두 1회로 done에 도달했다. 자동 확정 금지 기대 2건 모두 실패했다. upload-machine.test.ts:426-434,601-614가 현재 자동 완료를 기대한다.
- 해제 조건은 생성 재시도에서도 출처 미확인 uploaded를 자동 검증하지 않고 서버 원본 사용 또는 재선택을 명시적으로 받는 것이다. 이미 VERIFIED라면 로컬 파일 표시를 비우고 서버 사진과 수동 완료 흐름을 사용한다. 두 경우 모두 선택 전 자동 finalize 0회, 미검증 사진은 자동 verify 0회를 회귀 테스트로 고정한다.

### 해제 근거와 한계

- 검증 전·중 교체 및 잠금 경합은 이전 시도로 다른 파일을 검증하지 않았고 진 replace에 URL이 없었다. upload-url 409 already_verified는 서버 사진 표시와 elsewhere로 자동 완료를 막고 두 폼에서 모두 확인된 뒤 완료하기를 제공한다. attempt_id는 repository.py:133,161의 UUID4이며 기존 관리자 API의 시도 대조 값이다. 별도 보안 시험은 수행하지 않았다.
- S2-R1은 취소 선행 시 409와 경로 불변, S2-4는 취소 실패 뒤 대기 장까지 버튼 재시도로 복구되는 테스트를 확인했다. S2-5는 과거 시도 삭제와 목록 실패·잔여 시 false, 재시도 통과. service.py:543-563의 두 수집별 prefix와 migration:94-98의 경로 제약을 대조했고 두 수집 실험에서 취소 대상만 비고 다른 수집 객체 목록은 그대로였다. 삭제 결과는 재조회 시점 기준이다.
- 직접 실행한 기존 웹 434건, 격리 로컬 Supabase의 test_collection_api.py 및 test_collection_storage_stream.py 기존 92건 통과. 임시 API 재현 3건과 웹 기대 실패 2건은 별도다. 정리 전 수집·이미지·객체·Auth 사용자 각 0건, 격리 컨테이너·볼륨 제거 확인. 실브라우저·전체 API·원격 CI는 직접 확인하지 않았다. 제품·테스트 원본 변경 없음.

## 재리뷰 3

**통과 · S1-3 잔존 해제 · codex-main 반영 보류 해제**. 웹 #25 c5fa18b → b7de7908e616a0f2c78fac8767abb513950d492e, API #24 628c2be 변경 없음. 이번 수정에서 추가 회귀를 발견하지 못했다. 예외 승인 없음. 듀얼 최종 판정은 별도다.

- apps/web/src/lib/admin/upload-machine.ts:320–331,459–468,502–505,710–715. 생성 응답 유실 후 A가 같은 키로 다시 요청하면 B의 미검증 원본은 on_server, 검증된 사진은 verified로 남고 둘 다 로컬 파일을 비운다. 한 장짜리 두 경우를 임시 Vitest로 재현해 A의 자동 PUT·verify·finalize가 각각 0회임을 확인했다. 미검증 사진은 관리자가 서버 원본을 선택해 확인한 뒤에도 직접 완료해야 한다. 두 경우 모두 수동 완료 1회 성공. 같은 테스트에서 컨트롤러만 c5fa18b로 되돌리면 두 건 모두 실패했다.
- 같은 파일 390–409,544–592,626,692–702,753–771. 취소 실패 후 이전 세대의 늦은 PUT 200과 재시도 409를 조합하면 성공 기록은 null이고 verify·finalize는 0회다. PUT 201 뒤 verify 도중 취소가 실패하면 기존 시도 기록을 유지해 PUT 총 1회, verify 총 2회, 자동 finalize 1회다. 파일 교체 시 기록 초기화와 정상 새 수집·이어 올리기 자동 완료도 확인했다.
- 화면 연결은 components/admin/collections/new-collection-form.tsx:89–105, upload-slots.tsx:99–153 및 resume-uploader.tsx를 읽어 확인했다. 미검증 시에는 서버 원본 사용·재선택을 제공하며 실제 서버 사진은 검증 후 표시한다.
- 별도 git archive에서 웹 18파일 438건 통과. 임시 사본에서 pnpm의 workspace 의존성 자동 확인 경고가 있어 기존 설치본으로 Vitest를 직접 재실행했고 독립 4건 포함 19파일 442건 통과. API·DB·실브라우저·원격 CI는 이번에 직접 실행하지 않았다. 제품 및 테스트 원본 변경 없음.
