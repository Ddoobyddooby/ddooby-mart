재리뷰 3 통과 (웹 `b7de790`·API `628c2be` 그대로: 반영 보류 없음, 새 지적 없음. 참고 1건 — 맨 아래 "재리뷰 3" 절 / 재리뷰 2 통과 `628c2be`·`c5fa18b`)

> 아래 1차 기록의 첫 줄 판정: 지적 있음 (API `4ed7bd0`: 반영 보류 없음 — S2 2건, S3 3건 · 웹 `3d86ea3`: 반영 보류 없음 — S2 1건(API S2-2와 한 흐름), S3 1건 — 맨 아래 "웹" 절)

> API 1차 회신(msg_40ac24619430) 뒤 웹 리뷰 중 S2-2를 추가로 찾았다(아래 S2-2, 웹 W-S2-1)

# T11 독립 리뷰 (듀얼, claude-review) — 2026-12-14

- 대상(API): PR #24 `feat/T11-collections` `4ed7bd0`(claude-2 worktree), 기준 main `7f9d98b`
- 기준: 사용자 결정(2026-12-14), claude-main 결정, contract 5.5, schema 5.1
- 상대 리뷰어 결과는 보지 않았다. worktree는 읽기·검증만 했다. 임시 시험은 scratchpad에서 기존 `env` 픽스처(고유 지역·마트, 끝에 행·객체 삭제)를 재사용했다

## 검증

| 항목 | 결과 |
|---|---|
| API 전체(`CI_FORBID_SKIPS=1`, 실제 DB·Auth·Storage) | **1649 통과**, skip 0 |
| 서명 업로드 토큰 범위(실측) | 토큰 내용 `{url, upsert:false, scope, iat, exp}`, 수명 7200초. ① 토큰 A로 경로 B PUT → 400 `InvalidSignature` ② 업로드 토큰을 다운로드 서명 경로(`/object/sign/…?token=`)에 사용 → 400 `Token is not scoped for download`(검증 전·후 모두) ③ 검증 후 같은 URL + `x-upsert: true` → 400 본문 `409 Duplicate`, 원본 바이트 그대로 |
| 원본 접근 | 기존 `test_public_callers_cannot_touch_bucket`(키 없음·publishable·로그인 사용자 × list·GET·authenticated·public·POST·sign·delete) 통과 + 위 토큰 실측. API 경로는 모두 `admin_api` 아래. 관리자 외 경로 없음 |
| 파생본 메타데이터(순수 함수) | JPEG(EXIF·GPS·UserComment·XMP·IPTC/8BIM·COM·Make·ICC), PNG(tEXt·iTXt XMP·eXIf), WebP(EXIF·XMP) → 파생본 마커는 `APP0 JFIF`·`APP2 ICC`(원본에 ICC가 있을 때만)·DQT·SOF·DHT뿐. 검사한 문자열 모두 없음 |
| 깨진 입력 9,000건(JPEG·PNG·16비트 PNG·WebP·HEIC·MPO 무작위 변형) | `Rejection` 밖 예외 **0**(500 없음), 1.0초 |
| HEIC 회전 | pi-heif가 열 때 EXIF orientation을 1로 바꾼다(`as_plugin.py:119` `set_orientation`) → `exif_transpose` 이중 회전 없음 |
| 스트리밍 중단(실제 uvicorn) | 4.2MB 원본을 5번 첫 조각만 받고 끊음 → 4초 뒤 이 프로세스의 Storage(54321) ESTABLISHED 연결 **0**. 끝까지 받은 응답은 바이트 일치, 헤더 5종 계약대로 |
| 디코드 메모리(새 프로세스, 7071×7071 = 49,999,041px) | RGB JPEG **686MB**, RGBA PNG **757MB**, 16비트 회색 PNG 647MB, 16비트 RGBA PNG 673MB(최대 RSS). 0.8~1.0초 → S3-2 |
| 정리 | 수집·이미지 0, 버킷 객체 0, 마트 0, 지역 1(seed), auth 사용자 0. worktree 깨끗 |

## 지적

### S2-1 (반영 보류 아님) MPF가 들어간 일반 JPEG(MPO)를 "움직이는 이미지"로 거부한다 — `apps/api/app/modules/collection/images.py:124-126`

- Pillow의 JPEG 열기(`jpeg_factory`)는 APP2 MPF 헤더에 이미지가 2개 이상이면 `MpoImageFile`(n_frames ≥ 2)을 돌려준다. Ultra HDR(`hdrgm`)만 예외다. `_decode`는 `fmt != "HEIC"`이면 `n_frames > 1`을 모두 `animated`로 거부한다
- MPF는 디지털카메라 JPEG의 큰 미리보기에 흔히 쓰인다. 일부 휴대폰 JPEG도 HDR 게인맵·깊이 같은 보조 이미지를 MPF로 담는다(어느 기종인지는 실기기로 확인하지 않았다). 사진 한 장인데 "움직이는 이미지는 올릴 수 없습니다"로 거부되고, 원본도 지워진다
- 계약 5.5.2 5단계(`docs/api/contract.md:599`)는 "여러 프레임인 **WebP·PNG(APNG)**는 415 `animated`"라고 적었다. JPEG는 거부 대상이 아니므로 구현이 계약과 다르다
- **재현(실측):** `Image.save(..., "MPO", save_all=True, append_images=[작은 사본])`로 만든 300×200 JPEG(`FF D8 FF`로 시작)를 업로드하고 verify → **415 `animated`**, 객체 0(원본 삭제). `images.inspect` 단독도 `Rejection("animated")`
- **제안:** 프레임 수 검사를 PNG·WebP에만 적용한다(`fmt in ("PNG", "WEBP")`). JPEG는 첫 이미지(주 이미지)만 디코드한다. 파생본은 `clean`으로 다시 만드므로 보조 이미지는 남지 않는다. 회귀 테스트로 MPO JPEG가 200 `JPEG`로 통과하는지 추가한다

### S2-2 (반영 보류 아님, 웹 리뷰 중 추가) 올라갔지만 검증 전인 슬롯은 URL 재발급·같은 키 재생성이 503이 된다 — `apps/api/app/modules/collection/service.py:141-157`, `storage.py:101-115`

- upsert 없는 서명 발급(`POST /object/upload/sign/...`)은 그 경로에 객체가 이미 있으면 Storage가 거부한다. 응답은 HTTP 400 + 본문 `{"statusCode":"409","error":"Duplicate"}`이다. `sign_upload`는 200이 아니면 모두 `StorageUnavailable`로 보고, 결과는 **503 `STORAGE_UNAVAILABLE`**이다
- **재현(실측, 1장 수집 → 서명 URL로 PUT 200 → verify 전):**
  - `POST .../upload-url` → **503**
  - 같은 `idempotency_key`·같은 본문으로 `POST /admin/collections` → **503**
  - 원시 서명 호출 → 400 `statusCode "409" Duplicate`
  - 그 상태에서 verify → 200 `VERIFIED`. 객체는 멀쩡하고 검증만 남았는데 URL 쪽이 장애로 답한다
- 계약과 어긋난다:
  - 5.5.5 "생성 | 서명 발급 실패 → 같은 키로 다시 생성(200 + 새 URL)"
  - 5.5.2 "같은 키·같은 본문이면 200(PENDING 슬롯의 URL을 새로 발급)"
  - 슬롯 하나라도 업로드됐으면 같은 키 재요청은 늘 503이다. Storage가 정상인데 503(재시도하라는 뜻)을 주므로 재시도해도 영원히 같다
- 영향: 업로드 뒤 verify 전에 화면을 떠나거나 새로 고친 슬롯은 웹 이어 올리기로 끝낼 수 없다(웹 W-S2-1, 실제 브라우저 재현). 남는 방법은 수집 취소 후 처음부터다
- **제안:**
  - 서명 응답이 `Duplicate`(본문 `statusCode "409"`)면 장애로 보지 않는다
  - upload-url은 409 `already_uploaded`(새 type, 계약 5.5.3에 추가)로 답해 "verify를 부르라"를 알린다
  - create 재요청은 그 슬롯을 `uploads`에서 빼거나 표시해서 200을 유지한다
  - 회귀 테스트: PUT 뒤 upload-url·같은 키 재생성

### S3-1 중복 거부가 그사이 `VERIFIED`가 된 같은 이미지의 원본을 지운다 — `apps/api/app/modules/collection/service.py:276-280`

- `_reject`는 `rotate_upload`의 반환값(`False` = 이미 바뀜)을 보지 않고 늘 `row["original_path"]`를 지운다
- 같은 바이트면 판정이 같지만 `duplicate_image`만은 예외다. 중복을 막던 다른 이미지가 취소되면 같은 바이트라도 판정이 달라진다. 이 경우 같은 이미지의 다른 verify가 먼저 `VERIFIED`(같은 `upload_id`, 같은 경로)로 커밋할 수 있다. 그 뒤 늦은 verify가 그 **검증된 원본**을 지운다
- **재현(실측, `holder_of`에 끼어들기):**
  1. 수집 Y의 이미지 B가 바이트 D를 가진 상태에서, 수집 X의 이미지 A(D 업로드)를 V_A2가 검증한다
  2. V_A2가 B를 중복으로 찾은 직후에 Y를 취소하고, 다른 검증 V_A1이 A를 검증한다 → 200 `VERIFIED`
  3. V_A2는 409 `duplicate_image`로 끝난다
  4. 결과: A 행은 `VERIFIED`인데 **원본 객체가 없다**. `content?variant=original`은 404이고, 파생본만 남는다. 그 상태로 finalize해도 `UPLOADED`가 된다
- 발생 조건은 드물다: 같은 이미지에 verify가 둘(재시도 등) + 막던 수집의 취소가 몇 ms 안에 겹쳐야 한다. 하지만 결과가 되돌릴 수 없는 원본 손실이다
- **제안:** `rotate_upload`가 `True`일 때만 옛 경로를 지운다. `False`면 다시 읽어서 `VERIFIED`면 그 결과(200)를 주고, 아니면 409를 준다. `extra_paths`(방금 만든 파생본)도 같은 `upload_id`의 현재 파생본일 수 있으니 같은 조건에서만 지운다

### S3-2 디코드 자원: 계약의 메모리 수치가 실측의 약 1/5이고, 디코드 대기에 시간 제한이 없다 — `docs/api/contract.md:519`, `apps/api/app/modules/collection/images.py:102`

- 계약은 "디코드 메모리는 RGB 기준 최대 약 150MB"라고 적었다. 실측은 50MP 한 장에 최대 RSS 650~760MB다
  - 원인: 디코드된 원본, `exif_transpose` 사본, `_to_rgb` 사본, 16비트는 `I` 변환·`point` 사본이 동시에 살아 있다
  - R01이 이 수치로 배포 메모리를 잡으면 512MB급 인스턴스에서 정상 50MP 사진 한 장으로 API 프로세스 전체가 OOM으로 죽을 수 있다
- `_DECODE_LOCK`은 `threading.Lock`을 시간 제한 없이 잡는다. 기다리는 verify는 동기 경로 스레드 풀(anyio 기본 40)을 차지하고, 각자 최대 15MiB를 이미 내려받아 들고 있다. 관리자 전용이고 웹은 동시 2개라 지금은 위험이 작다. 하지만 동시 요청이 몰리면 다른 동기 관리자 경로까지 줄을 선다
- **제안:**
  - 계약 수치를 실측 기준(50MP 최대 약 0.8GB)으로 고치고 R01 입력값으로 넘긴다
  - 잠금은 `acquire(timeout=…)` 실패 시 503(재시도 안내)으로 바꾸고, 내려받기 전에 동시 verify 수를 제한한다(예: 세마포어)
  - 필요하면 사본 수를 줄인다. 예: `exif_transpose(image, in_place=True)`, 변환 뒤 원본 해제

### S3-3 파생본에 RGB가 아닌 ICC 프로필을 그대로 붙인다 — `apps/api/app/modules/collection/images.py:137,147-148`

- 원본 ICC를 색공간과 관계없이 파생본(RGB JPEG)에 붙인다. 실측:
  - CMYK JPEG + CMYK ICC → 파생본은 `RGB`인데 ICC 색공간이 `CMYK`
  - 회색 JPEG + GRAY ICC → `RGB` + `GRAY`
- 픽셀과 맞지 않는 프로필은 뷰어에 따라 무시되거나 색이 틀어진다. CMYK는 `convert("RGB")`가 색 관리 없이 바꾸므로 프로필까지 붙으면 더 어긋날 수 있다. 인쇄용 CMYK 전단지 파일이 실제로 들어올 수 있다
- **제안:** 프로필 헤더의 색공간(바이트 16~20)이 `RGB `일 때만 붙인다. 아니면 빼거나 `ImageCms`로 sRGB로 변환한다

### 참고(지적 아님)

- 계약 5.5 공통 문장(`contract.md:502`) "요청 단위 트랜잭션"은 5.5.4의 autocommit + 쓰기마다 짧은 트랜잭션과 어긋난다. 문구만 고치면 된다
- 3자 경합 때 남는 파생본 하나가 계약 5.5.5 잔여물 표에 없다:
  - 경위: 같은 이미지의 verify가 둘이고, 한쪽이 중복으로 거부해 `upload_id`를 바꾼다. 다른 쪽은 이미 파생본을 올린 뒤라 `mark_verified` 0행 → 409 `not_uploading`(이름도 어긋남)으로 끝난다. 이때 `display/…/{옛 upload_id}.jpg`가 남는다
  - T14 규칙 (2)(현재 경로가 아닌 객체 24시간)가 치우므로 정리 규칙은 이미 덮는다
- 로그: 앱 로거는 토큰·키·경로를 남기지 않는다(기존 테스트 + 확인). httpx2는 INFO로 요청 URL(경로의 수집·이미지 id 포함, 토큰 없음)을 남긴다. 지금은 루트 로깅 설정이 없어 출력되지 않는다. R01에서 INFO 로깅을 켜면 `httpx2` 로거 수준을 WARNING으로 두는 것이 계약 5.5.4 취지에 맞다
- 서명 업로드 토큰의 `scope` 분리, upsert 금지, 경로 고정은 이 Storage 버전(v1.106.5)의 동작이다. 호스팅 버전에서도 같은지 R01에서 같은 3가지(다른 경로·다운로드 경로·`x-upsert`)를 한 번 확인하길 권한다

## 반영 보류 여부

**API(`4ed7bd0`): 반영 보류 없음.**

- S2-2는 이어 올리기를 막지만 데이터 손상은 없고 취소 후 다시 하면 된다. S2-1과 같이 병합 전에 고치기를 권한다(웹 W-S2-1과 함께)
- S2-1은 정상 사진 일부를 거부하는 기능 결함이다. 데이터 손상·보안 문제는 아니다. 병합 전에 고치기를 권한다
- S3-1은 드문 경합에서 생기는 원본 손실이다. 수정이 한두 줄이라 같은 수정 커밋에 넣기를 권한다
- S3-2·S3-3은 문서·품질 개선이다
- 원본 접근(관리자 외 차단), 서명 토큰 범위, 메타데이터 제거, 깨진 입력 처리, 스트리밍 정리에서는 결함을 찾지 못했다

---

# 웹 — PR #25 `feat/T11-web` `3d86ea3` (diff `4ed7bd0..3d86ea3`)

- 기준: contract 5.5.2 "웹 업로드 규칙"·"바이트 응답", claude-main 디스패치 중점
- 상대 리뷰어 결과는 보지 않았다. claude-1 worktree는 읽기만 했다. 실행은 scratchpad의 APFS 복제본(`.git`·`.next`·`.env.local` 제외)에서 했고, 끝난 뒤 지웠다

## 검증

| 항목 | 결과 |
|---|---|
| 웹 단위 테스트(복제본 `vitest run`) | **408 통과**(17 파일) |
| **운영 빌드**(`next build` → `next start`) | `/admin/*` 전부 동적(ƒ, admin layout `force-dynamic`). 정적은 소비자 화면·`/_not-found`뿐 |
| CSP 헤더(운영) | `/admin/login` 응답에 요청별 nonce + `strict-dynamic`, `unsafe-eval` 없음, `connect-src 'self' http://127.0.0.1:54321`, `frame-ancestors 'none'`, `no-store` |
| 실제 브라우저(ego-browser, 운영 빌드 + 로컬 API·Supabase·Storage) | 임시 관리자 로그인 → `/admin/collections/new` → 전단지 4장 올리기. 로그인·생성·업로드 화면에서 **CSP 위반 0**(`securitypolicyviolation` 기록) |
| 업로드 흐름 | 생성 1회(프록시) → Storage 직접 PUT(XHR, 동시 2) → verify(프록시). JPEG·PNG 3장 `확인 완료`. MPO JPEG 1장은 "움직이는 이미지는 올릴 수 없어요."(API S2-1과 같은 원인) |
| 서명 URL 노출 | DOM(`outerHTML`)·주소창에 `token=`·`upload/sign` 없음. 브라우저 자원 타이밍(같은 페이지 안)과 개발자 도구에만 보인다(피할 수 없음) |
| 바이트 응답 | 상세 화면 보기용 이미지 3장이 같은 출처 프록시로 로드(`img-src 'self'`) |
| 390px | 목록·상세 가로 넘침 없음(스크린샷 확인). 진행 막대 `role=progressbar`·aria 값 있음 |
| 취소 | 상세에서 "수집 취소" → `CANCELLED`, 그 수집의 버킷 객체 0 |
| 정리 | 임시 로그인 역할·Auth 사용자·관리자 행·지역·마트·수집 2건·객체 모두 삭제(역할 0, auth 0, 수집 0, 객체 0, 지역 1 = seed). 서버 2개 종료, 복제본 삭제, ego-browser 작업 공간 종료 |

## 지적

### W-S2-1 (반영 보류 아님, API S2-2와 한 흐름) 이어 올리기가 "올라갔지만 확인 전"인 사진을 끝내지 못한다 — `apps/web/src/lib/admin/upload-machine.ts:118-143,315-325,362-380`

- `forExisting`은 서버의 `PENDING` 슬롯(거부 기록 없음)을 모두 `needs_file`("아직 올리지 않았어요")로 둔다. 파일을 고르면 `put` → `issue`(upload-url)부터 시작한다
- 업로드는 됐고 verify만 안 된 슬롯이면 upload-url이 503(API S2-2)이다. 슬롯은 `upload_failed` "올리지 못했어요"가 되고, "다시 올리기"를 눌러도 같은 503이 반복된다
- **재현(실제 브라우저, 운영 빌드):**
  1. 영수증 1장 수집을 만들고 서명 URL로 PUT 200(verify 전). 탭을 닫은 상황과 같다
  2. `/admin/collections/{id}` → 슬롯 "아직 올리지 않았어요. 사진을 골라 주세요." → 사진 선택
  3. API 로그 `upload-url 503 STORAGE_UNAVAILABLE` → 화면 "올리지 못했어요. 연결을 확인하고 다시 시도해 주세요."
  4. 서버의 그 이미지는 verify만 부르면 통과하는 상태다(API 프로브에서 200)
- 새 수집 화면은 수집이 생긴 뒤에도 주소가 `/admin/collections/new`에 머문다. 그래서 새로 고침·이탈 뒤 복구 경로는 상세 화면의 이어 올리기뿐이다
- **제안:**
  - 이어 올리기에서 거부 기록이 없는 `PENDING` 슬롯은 먼저 verify를 부른다. 200이면 `verified`, 409 `not_uploaded`면 `needs_file`
  - upload-url의 새 409(`already_uploaded`, API S2-2 제안)도 verify로 넘긴다
  - 주의(API를 고친 뒤 드러날 것): 사용자가 고른 새 파일의 PUT이 409 `exists`가 되면 verify는 **이미 올라간 옛 바이트**를 검증한다. 화면은 새 파일의 로컬 미리보기를 `확인 완료`로 보여 준다(`upload-slots.tsx:98-99`). `exists`였다면 로컬 미리보기 대신 서버 보기용 이미지를 보여 주거나 "이미 올라간 사진으로 확인했어요"라고 알려야 한다

### W-S3-1 "수집 취소"가 확인 없이 한 번에 실행되고 되돌릴 수 없다 — `apps/web/src/components/admin/collections/resume-uploader.tsx:52`·`new-collection-form.tsx:96`, `upload-machine.ts:455-475`

- 실측: 상세 화면에서 버튼 한 번 → 곧바로 `CANCELLED` + 객체 삭제 → "취소된 수집이라 사진을 지웠어요."
- 390px에서는 "수집 취소"가 사진 목록 바로 아래에 있어, 이미 확인된 여러 장을 잘못 눌러 잃기 쉽다
- **제안:** 화면 안 확인 단계(예: "N장 중 M장 확인됨 — 모두 지울까요?" + 확인 버튼)를 둔다. `window.confirm`은 쓰지 않는다

### 참고(지적 아님)

- **CSP:**
  - 관리자 화면 범위(`/admin`, `/admin/*`)만 CSP다. 요청 헤더의 CSP는 proxy가 덮어써서 브라우저가 nonce를 끼워 넣을 수 없다
  - nonce는 요청마다 128비트(`crypto.getRandomValues`)다. 사용자 정의 인라인 스크립트(`dangerouslySetInnerHTML`·`next/script`)는 없다
  - 소비자 화면 CSP 없음은 문서대로 범위 밖이다
- `/admin/없는-주소`: 정적 `/_not-found`가 나간다. 스크립트 13개 모두 nonce 없음 → CSP가 막는다. 정적 404 문서라 기능 영향은 없다. 필요하면 `app/admin/not-found.tsx`로 동적 렌더한다
- **프록시:**
  - API 보호 헤더(CSP·nosniff·CORP·Content-Disposition)를 모든 경로에서 그대로 넘긴다. 공개 API는 이 헤더를 내지 않으므로 다른 응답에 영향이 없다
  - 브라우저가 끊으면 상류 fetch를 abort하고, 스트림 취소로 상류 본문도 닫힌다(코드 확인 + 기존 테스트)
  - 쿠키·클라이언트 Authorization은 넘기지 않는다
- 파일 입력은 `sr-only` + `tabIndex=-1`이고 레이블이 없다. 그래서 접근성 트리에 "파일 선택" 텍스트상자로 보인다(버튼과 중복). 버튼이 대신 여니 `hidden`이 낫다
- 브라우저 쪽 크기·형식·장수 확인은 안내용이다. 서버 verify가 최종 판정이다(`collections.ts` 주석·흐름과 일치). 클라이언트 판정이 서버 판정을 대신하는 곳은 없다

## 반영 보류 여부(웹)

**웹(`3d86ea3`): 반영 보류 없음.**

- W-S2-1은 API S2-2와 함께 고치기를 권한다. API만 고쳐도 웹이 verify를 먼저 부르지 않으면 이어 올리기는 계속 실패한다
- W-S3-1은 UX 개선이다
- CSP(운영 빌드)·서명 URL 노출·프록시 스트리밍·390px에서는 결함을 찾지 못했다

# 재리뷰 1 (API `4ed7bd0` → `7f98ad9`, 웹 `3d86ea3` → `558c5c7`)

claude-main 요청 msg_2c83d40d6ce7. codex-main 결과는 보지 않고 독립으로 했다. 코드·문서는 고치지 않았다.

## 검증

| 항목 | 결과 |
|---|---|
| API 전체 테스트 (`CI_FORBID_SKIPS=1`, 로컬 Supabase) | **1679 passed**, skip 0 (154초). `test_zz_declared_responses` 포함 |
| 웹 vitest | **427 passed** (17 파일) |
| 웹 운영 빌드(`next build`, 격리 복제본) | 성공. `/admin/collections`·`/new`·`/[id]` 모두 동적(ƒ) |
| HEIC 디코더 | `pillow-heif 1.9.0`, libheif 1.23.7 (lock 고정). GPLv2 위험 수용 기록: 계약 :664 |
| S3-1 경합 재현 프로브(1차와 같은 `holder_of` 끼워 넣기) | 수정 뒤: 안쪽 verify 200 → 바깥 verify **200 VERIFIED**, 원본 **남음**, 원본 내려받기 200 (1차: 원본 삭제·404) |
| `_VERIFY_SLOTS`·`_DECODE_LOCK` 누수 | 실패 경로 409(파일 없음)·415(형식)·503(Storage 내려받기 실패)·500(예기치 않은 예외)·200을 차례로 거친 뒤 세마포어 값 2 → **2**, 디코드 잠금 풀림 |
| MPO JPEG | 순수 함수: OK(300×200). 실제 Storage 업로드+verify: **200**. 브라우저 새 수집 폼으로 일반 JPEG+MPO 2장 → 자동 완료(UPLOADED) |
| ICC | CMYK·GRAY ICC 입력의 파생본에 ICC 없음(1차: 붙음). RGB ICC만 유지(테스트 `test_display_keeps_only_rgb_icc`) |
| 메타데이터 제거·퍼징 | JPEG·PNG·WebP 메타 전부 제거 유지. 퍼징 9000건 + **축소 디코드 경로 전용 600건**(가로 5000·4500px 손상 입력) → 거부 외 예외 0 |
| 축소 디코드의 무결성 확인 | 6000×4000 JPEG를 0.98·0.7·0.3에서 자름 → 모두 `undecodable`. 점진(progressive) JPEG 0.9·0.5, 큰 PNG 0.95·0.6, WebP 0.8 자름 → 모두 거부. 회전(EXIF 6·8)된 큰 JPEG·PNG의 width/height가 회전 뒤 크기로 맞음 |
| 디코드 피크 메모리(새 프로세스 maxrss, 1차와 같은 입력) | RGB JPEG 50MP **418MB**(1차 686) · RGBA PNG **606MB**(757) · I;16 PNG **290MB**(647) · 16비트 RGBA PNG **607MB**(673). 계약 :520 수치(JPEG 약 0.4GB, RGBA PNG 약 0.6GB)와 맞음 |
| 서명 토큰 범위 재확인 | 1차와 같음(다른 경로·다운로드 거부, `x-upsert` 덮어쓰기 거부, 원본 그대로) |
| 스트림 끊김(실제 uvicorn) | 중간에 끊은 내려받기 5회 뒤 Storage 연결 **0**, 끝까지 받은 뒤 0. 보안 헤더 그대로 |
| 브라우저(ego-browser, 운영 빌드 + 격리 API 8100, 임시 역할·마트·관리자) | 아래 4건 모두 기대대로. CSP 위반 0(로그인·새 수집·상세 3화면), DOM에 `token=` 없음 |

브라우저 확인(API로 "만들고 PUT만 하고 verify 안 함" 상태를 만든 뒤 상세 화면을 염):

1. **다른 사진 고르기**: 슬롯이 "앞에서 올린 사진이 서버에 있어요(아직 확인 전)"로 보이고 버튼 2개. 파일 B 선택 → `upload-url {replace:true}` → PUT → verify 200 → 자동 완료. **서버 보기용 이미지 픽셀이 B 색**(200,200,10 근처, A는 10,200,200) — 서버가 확정한 파일 = 마지막으로 고른 파일
2. **올라간 사진으로 확인**: PUT 없이 verify 200 → 완료. 서버 픽셀이 앞서 올린 파일과 같음
3. **취소 확인 단계**(390px): 첫 클릭은 화면 안 확인만(서버 상태 `UPLOADING` 그대로), "취소하고 사진 지우기" → `CANCELLED`, 이미지 2행 모두 `released_at` 채워짐(트리거), 객체 0, "지웠어요" 안내. 스크린샷 `/private/tmp/claude-501/s/209412013948/scratchpad/t11/cancel-confirm-390.png`
4. **지금 다시 지우기**: `?cancelled=pending` 상태에서 누르면 cancel 재호출 200 → `?cancelled=deleted`로 바뀌고 "지웠어요"

정리: 만든 수집 4건·객체 8개·Auth 사용자·관리자·마트·지역·임시 로그인 역할 삭제, 서버 종료, 복제본 삭제. 공유 DB는 수집 0·버킷 객체 0·마트 0·지역 1(시드)·관리자 0·Auth 0·임시 역할 0으로 돌아옴.

## 1차 지적 해제 여부

| 지적 | 판정 | 근거 |
|---|---|---|
| API S2-1 MPO 거부 | **해제** | `images.py` 거부 대상을 PNG·WebP로 한정. 순수 함수·실제 verify·브라우저 모두 통과 |
| API S2-2 PUT 뒤 이어 올리기 503 | **해제** | `AlreadyUploaded` → `uploaded=true`(URL·만료 null). 브라우저 1·2번 흐름 확인. 같은 키 생성 재요청도 `uploaded=true`(웹은 같은 파일 객체일 때만 같은 키) |
| API S3-1 VERIFIED 원본 삭제 | **해제** | `_reject`는 `upload_id`를 실제로 바꿨을 때만 옛 경로를 지우고, 같은 시도가 VERIFIED면 지우지 않고 200. 재현 프로브가 이제 원본을 남김 |
| API S3-2 메모리·디코드 대기 | **해제** | 축소 먼저 디코드로 피크 39~55% 감소, 계약 수치 실측과 맞음. 슬롯 2·디코드 1, 대기 10초 넘으면 503 `VERIFY_BUSY` + `Retry-After: 5`, 세마포어 누수 없음 |
| API S3-3 CMYK·GRAY ICC | **해제** | `_rgb_icc`가 프로필 헤더 색공간 `RGB `만 통과 |
| API 참고(계약 :502 트랜잭션 문구, 3자 경합 표, 토큰 범위) | 반영 | :502 "autocommit + 쓰기마다 짧은 트랜잭션", 5.5.5에 "verify vs 거부·replace", "verify vs verify·finalize", "replace", "옛 토큰" 행 추가. 호스팅 Storage 토큰 범위 재확인은 R01 이후 과제로 남음 |
| 웹 W-S2-1 이어 올리기가 verify를 먼저 안 부름, 409 `exists` 뒤 로컬 미리보기 | **해제** | 상세 진입 시 `checking`(upload-url, replace 없음) → 올라가 있으면 `on_server`에서 관리자가 고름. PUT 409 `exists`·`uploaded=true`·이미 VERIFIED면 `serverCopy=true`로 서버 보기용 이미지를 보여 줌 |
| 웹 W-S3-1 취소 확인 없음 | **해제** | 화면 안 확인 단계, `objects_deleted`에 따라 안내 구분, 다시 지우기 |
| 웹 참고(파일 입력 `sr-only`) | 반영 | `hidden` |

## 수정 회귀 확인(요청 범위)

- **잠금·트리거 경합**: verify 마지막 단계가 수집 `FOR SHARE` + 이미지 `FOR UPDATE` 안에서 현재 상태로 판정한다. cancel은 수집 행을 갱신하므로 `FOR SHARE`와 직렬화되고, AFTER 트리거가 이미지 행을 고칠 때 verify의 `FOR UPDATE`를 기다린다 → verify는 "취소 전 VERIFIED 확정" 또는 "취소 뒤 409 `not_uploading` + 파생본 즉시 삭제" 둘 중 하나만 된다. 새 트리거 규칙(INSERT는 PENDING·미해제만, `released_at`은 null → 값 한 번, 수집이 CANCELLED일 때만)은 DB 테스트 3건(`test_db_*`)과 브라우저 취소 3번 흐름에서 확인
- **uploaded=true 흐름에서 다른 파일이 확정될 가능성**: 찾지 못했다. (a) 웹은 생성 키를 같은 `File` 객체일 때만 다시 써서, 같은 키 응답의 `uploaded=true`는 그 파일들의 업로드다. (b) 서버에 올라간 원본을 그대로 확인하는 모든 경로(`on_server` 확인, PUT 409, 만료 뒤 재발급이 `uploaded=true`)는 `serverCopy=true`가 되어 화면이 서버 보기용 이미지를 보여 준다 — "보이는 것 = 확정된 것". (c) 다른 탭이 그사이 replace하면 이쪽 verify는 409 `upload_replaced`(또는 새 경로에 아직 객체가 없으면 `not_uploaded`)를 받고, 웹은 상태를 다시 읽는다. 새 파일을 고르면 항상 `replace:true`라 옛 원본이 확인 대상이 되지 않는다(브라우저 1번에서 픽셀로 확인)
- **ObjectResponse 수명**: `__call__` 전체를 `finally`로 감싸 정상·끊김·전송 오류 모두 닫는다. `ObjectStream.close`는 여러 번 불러도 되고, 200이 아닌 응답은 `open_object` 안에서 닫는다. 실제 uvicorn 끊김 5회 뒤 연결 0
- **VERIFY_BUSY 세마포어**: 획득은 `try` 직전, 해제는 `finally`. 획득 전 예외(404 등)는 해제하지 않으므로 맞다. 실패 4종 뒤 값 2 유지
- **새 DB 트리거**: `collections_release_images`가 로컬 공유 DB에 적용돼 있고(같은 마이그레이션 파일을 고침), 취소 뒤 `released_at` 2/2 채워짐

## 참고(지적 아님)

1. **대기 시간 합**: verify 한 요청이 슬롯 대기(최대 10초) 뒤 디코드 대기(최대 10초)까지 겪을 수 있다. 슬롯이 2개라 디코드 대기는 보통 다른 1장의 디코드 시간(로컬 1초 미만)이지만, 느린 호스팅에서 "슬롯 대기 ~10초 + 내려받기 + 디코드"가 웹 프록시 헤더 대기 15초를 넘으면 웹은 504를 `verify_failed`로 보이고, 서버는 그 verify를 끝까지 마친다. 다시 확인하면 200(VERIFIED)이라 복구는 되므로 결함은 아니다. R01에서 호스팅 시간을 정할 때 같이 보면 된다. 대기 중 요청은 스레드 풀(AnyIO 기본 40)을 잡고 있다는 점도 같은 자리에서
2. **`on_server`에서 확인 전 미리보기가 없다**: 확인 전에는 보기용 파생본이 없어서 관리자는 무엇이 올라갔는지 보지 못하고 "올라간 사진으로 확인"을 누른다. 확인 뒤에는 서버 이미지를 보여 주므로 잘못 고른 걸 알아챌 수 있고, 아직 UPLOADED 전 다른 장이 남아 있으면 되돌릴 방법은 취소뿐이다. 제품 판단 사항(현 동작 수용 가능)
3. **CSP 확인 범위**: 390px 뷰포트 전환 뒤 화면들은 위반 수집 스크립트가 사라져 CSP 위반 0을 주장하지 않는다(로그인·새 수집·상세 3화면만 0 확인). 1차와 같은 한계

## 반영 보류 여부(재리뷰 1)

**API(`7f98ad9`)·웹(`558c5c7`): 반영 보류 없음, 새 지적 없음.** 1차 지적 7건(API S2 2·S3 3, 웹 S2 1·S3 1)이 모두 해제됐고 참고 사항도 반영됐다(호스팅 Storage 토큰 범위 재확인만 R01 이후). claude-review는 이번 재리뷰에서 코드를 고치지 않았다.

# 재리뷰 2 (API `7f98ad9` → `628c2be`, 웹 `558c5c7` → `c5fa18b`)

claude-main 요청 msg_f2f7afac6b98. 이번 대상 지적(S1-3·S2-R1·S2-4·S2-5)은 codex-main이 낸 것이다. 그 리뷰 문서는 보지 않았고, 요청서에 적힌 수정 내용을 기준으로 독립 확인했다. 코드·문서는 고치지 않았다.

## 검증

| 항목 | 결과 |
|---|---|
| API 전체 테스트 (`CI_FORBID_SKIPS=1`, 로컬 Supabase) | **1687 passed**, skip 0 (166초). 새 회귀 8건 포함(검증 전·도중 교체, 동시 replace 진 쪽, 잠금 직전 경합, 취소 뒤 replace, 과거 시도 삭제, 목록 실패·남은 객체면 false) |
| 웹 vitest | **434 passed** (18 파일) |
| 웹 운영 빌드(격리 복제본) | 성공, 수집 3화면 동적 |
| `attempt_id` 경계 프로브(실제 Storage) | 아래 표 |
| 취소 목록 삭제의 범위 프로브 | 아래 |
| 브라우저 두 화면 경합(ego-browser, 운영 빌드 + 격리 API) | 아래 |

`attempt_id` 경계(한 수집에서 차례로):

| 요청 | 결과 |
|---|---|
| verify 본문 없음 | 422 |
| verify 임의 uuid | 409 `attempt_mismatch` |
| verify에 **다른 수집 슬롯의** `attempt_id` | 409 (다른 수집에 영향 없음) |
| replace에 `attempt_id` 없음 / 모르는 필드 | 422 / 422 |
| replace(현재 시도) | 200, 새 `attempt_id` |
| 같은 옛 시도로 replace 다시 | 409, 본문에 `upload_url` **없음** |
| 옛 시도로 verify | 409 |
| 옛 URL로 늦은 PUT | 200(옛 경로 고아 — 계약 5.5.5 "옛 토큰"), 새 시도 verify는 `not_uploaded`(옛 파일이 확정되지 않음) |
| cancel | 200 `objects_deleted: true`(옛 경로 고아까지 목록으로 찾아 지움) |
| 취소 뒤 replace | 409 `not_uploading` |
| 취소 **뒤** 취소 전에 받은 URL로 PUT | 200 → 객체 1개 생김. 다시 cancel → `objects_deleted: true`, 0개 (참고 1) |

취소 목록 삭제의 범위: 수집 X(확인된 장 1 + 올라간 장 1)와 같은 마트의 수집 Y를 만들었다. 앱이 만들지 않는 **접두가 비슷한 형제 경로** 4개도 서비스 키로 직접 넣었다: `originals/{X}-sib/…`, `originals/{X}x`, `display/{X}0/…`, `originals/{X에서 끝 1자 뺌}/…`. X를 cancel하자 X 목록 3개 → 0개, **Y는 1 → 1**, 형제 경로 **4/4 남음**(넣은 형제 경로는 프로브 끝에 지움). 목록은 `originals/{id}`·`display/{id}`를 폴더로 내려가며 찾고, 수집 id는 경로 매개변수 uuid라 다른 수집을 넘볼 입력이 없다.

브라우저 두 화면(같은 관리자, 화면 A·B. 1번 장 A 파일, 2번 장 다른 파일을 PUT만 해 둔 수집):

1. A·B 모두 상세를 엶 → 두 장 모두 "앞에서 올린 사진이 서버에 있어요"
2. B: 1번 '다른 사진 고르기'(파일 B) → replace → PUT → verify 200 "확인 완료"
3. A: 1번 '올라간 사진으로 확인'(옛 시도) → verify **409**. 화면은 "다른 화면에서 이 사진이 바뀌었어요. 확인하지 않고 멈췄으니 올릴 사진을 다시 골라 주세요." + '다른 사진 고르기'만 보임. 서버 1번 보기용 픽셀 = **파일 B**(199,200,11). A가 확인하려던 옛 파일은 확정되지 않음
4. A: 2번 '올라간 사진으로 확인' → 서버 2번 VERIFIED, 수집은 `UPLOADING` 그대로(A의 1번이 멈춰 있음)
5. B: 2번 '다른 사진 고르기' → 409 `already_verified`. 2번은 "다른 화면에서 이미 확인된 사진이에요. 사진을 보고 완료해 주세요."로 바뀌고 서버 보기용 이미지를 보여 줌. 모두 확인됐지만 **자동 완료하지 않음**(서버 `UPLOADING`). '완료하기'를 누르면 `UPLOADED`. 스크린샷 `/private/tmp/claude-501/s/209412013948/scratchpad/t11/rr2-elsewhere.png`

정리: 수집·객체·Auth 사용자·관리자·마트·지역·임시 역할을 지웠다. 공유 DB는 수집 0·버킷 객체 0·마트 0·지역 1(시드)·관리자 0·Auth 0·임시 역할 0이다. 서버를 끄고 복제본과 브라우저 공간을 정리했다.

## 지적 해제 여부(요청서 기준)

| 지적 | 판정 | 근거 |
|---|---|---|
| S1-3 다른 화면의 파일이 확정됨 | **해제** | verify가 `attempt_id`를 처음 읽기와 마지막 잠금에서 대조. replace도 현재 시도일 때만 바꾸고, 진 요청은 URL 없이 409. 웹은 `attempt_mismatch`·다른 시도 URL·출처 모를 PUT 409에서 멈추고 자동 재확인하지 않음. 브라우저 3번 |
| S2-R1 취소 뒤 replace가 경로를 바꿈 | **해제** | replace 전체가 수집 `FOR SHARE` → 슬롯 `FOR UPDATE` 트랜잭션 안. 취소 뒤 409 `not_uploading`(프로브), 회귀 `test_replace_after_cancel_issues_nothing` |
| S2-4 취소 실패 시 대기 장 | **해제(코드·단위 테스트)** | `interrupt`가 대기열·진행 중인 장을 모두 실패로 돌려 화면 버튼으로 다시 할 수 있게 함. 브라우저로는 재현하지 않음(Storage 실패 주입 필요) |
| S2-5 취소가 현재 경로만 지우고 '삭제 완료' | **해제** | DB 현재 경로 + prefix 목록 삭제, 다시 목록이 비어야 true. 과거 시도·옛 토큰 고아까지 지움(프로브), 목록 실패·남은 객체면 false(회귀 2건) |

## 수정 회귀 확인(요청 범위)

- **`attempt_id` 노출과 권한·추측**: 새 위험은 찾지 못했다. `attempt_id`는 슬롯 `upload_id`이고, 이미 서명 업로드 URL 경로(`originals/{수집}/{이미지}/{upload_id}`)로 관리자에게 보이던 값이다. 관리자면 누구나 replace 없는 upload-url로 현재 값을 받을 수 있어서 비밀이 아니라 **낙관적 동시성 토큰**으로 쓰인다. 권한 경계는 그대로 `admin_api`다. 다른 수집의 값을 넣어도 409로 끝나고, 상세 응답(`CollectionImage`)에는 나오지 않는다
- **cancel의 목록·재귀 삭제 범위**: 위 범위 프로브대로 그 수집 폴더만 지운다. 목록·삭제는 서비스 키로 서버에서만 하고 입력은 uuid 경로 매개변수뿐이다
- **'완료하기' 수동 확정**: 이 화면이 고르지 않은 장이 VERIFIED로 바뀌면(`elsewhere`) 자동 완료를 막고 서버 사진을 보여 준 뒤 버튼으로 확정한다(브라우저 5번). 새 수집 폼과 상세 화면 모두 버튼이 있다
- **기존 흐름 유지**: 재리뷰 1의 이어 올리기·취소 확인 흐름은 같은 코드 경로를 쓰고, 웹 434·API 1687 회귀가 통과했다

## 참고(지적 아님)

1. **`objects_deleted: true` 뒤에도 객체가 생길 수 있다**: 취소 전에 받은 업로드 URL(최대 2시간)로 다른 화면이 늦게 PUT하면 객체가 다시 생긴다(프로브 마지막 줄). 계약 5.5.5 "upload-url(replace 없이) vs cancel" 행과 T14 규칙 (3)이 이 경우를 다룬다. 웹 문구 "모두 지웠어요"는 취소 시점 기준으로는 맞다. T14에서 취소된 수집 청소를 빼먹지 않으면 된다
2. **상세 머리글의 확인 수가 갱신되지 않는다**: 브라우저 5번 화면에서 머리글은 "사진 0/2장 확인"(처음 연 때 값), 진행 막대는 "2장 중 2장 확인"이었다. 새로 고침하면 맞는다. 사소한 UX이고 이번 수정과 무관
3. **옛 시도 verify의 거부 사유가 뒤 시도의 것일 수 있다**: a1 → replace a2 → a2 거부(a3, `last_rejection`) 뒤 a1으로 verify하면, `_replaced`가 a2의 거부 사유를 돌려준다. 웹은 어느 쪽이든 "다른 사진 고르기"로 가므로 결과는 같다
4. **처음 열 때 이미 VERIFIED인 장은 `elsewhere`로 치지 않는다**: 상세를 열었을 때 모든 장이 VERIFIED면(다른 화면이 확인했더라도) 자동 완료된다. 막는 범위는 화면을 연 뒤에 바뀐 장이다. 이어 올리기의 원래 설계와 맞고 서버 사진을 보여 주므로 수용 가능하다. 엄격하게 하려면 제품 판단이 필요하다

## 반영 보류 여부(재리뷰 2)

**API(`628c2be`)·웹(`c5fa18b`): 반영 보류 없음, 새 지적 없음.** claude-review는 이번 재리뷰에서 코드를 고치지 않았다.

# 재리뷰 3 (마지막. 웹 `c5fa18b` → `b7de790`, API `628c2be` 변경 없음)

claude-main 요청 msg_d91cde9f4742. codex-main 재리뷰 2의 S1-3 잔존 지적은 요청서에 적힌 내용(B가 검증 전·직후에 멈춘 뒤 A가 같은 키로 재시도하는 두 경우)만 기준으로 봤고, codex 문서는 보지 않았다. 코드·문서는 고치지 않았다.

claude-main 원칙: 이 화면이 그 `attempt_id`로 PUT 2xx를 받은 장만 자동 verify·자동 finalize한다. 그 밖의 장은 서버 사진을 보여 주고, 관리자가 명시적으로 고르거나 '완료하기'를 눌러야 한다.

## 검증

| 항목 | 결과 |
|---|---|
| 웹 vitest | **438 passed** (18 파일). 새 테스트 10건: codex 두 경우(자동 verify 0·finalize 0), 같은 키 재요청의 VERIFIED·`uploaded=true`, PUT 응답 유실 뒤 409, verify 응답 유실 뒤 새로 고침, 정상 새 수집과 이어 올리기의 자동 완료 유지 |
| 웹 운영 빌드(격리 복제본) | 성공, 수집 3화면 동적 |
| API | `628c2be` 그대로라 재리뷰 2의 1687 passed를 그대로 쓴다 |
| 상태 기계 직접 프로브 6건(복제본에 임시 테스트 파일을 넣고 돌린 뒤 지움) | 아래 표 |
| 브라우저(ego-browser, 운영 빌드 + 격리 API) | 아래 |

PUT 기록(`putAttemptId`)과 `own` 프로브:

| 경우 | 결과 |
|---|---|
| P1 이 화면이 PUT 2xx를 받고 verify하던 중 취소 실패 → '다시' | `putAttemptId` 유지 → verify 200 → `own` → **자동 완료** |
| P2 PUT 진행 중 취소 실패, 그 뒤 PUT 2xx가 늦게 도착 | 세대가 바뀌어 **기록하지 않음** → '다시'에서 PUT 409 → `on_server`(관리자가 고름) |
| P3 첫 PUT 토큰 오류 → URL 갱신 → PUT 2xx, verify 503 `VERIFY_BUSY` → 재시도 | `own` → 자동 완료 |
| P4 verify 503(일반) → '다시' | `own` → 자동 완료 |
| P5 verify 거부 → 다른 파일 고르기(replace, 새 시도) → PUT·verify | 새 시도로 `own` → 자동 완료 |
| P6 verify 응답 유실(네트워크) → '다시' → 200 | `own` → 자동 완료 |

브라우저:

1. **정상 새 수집**(2장): 폼에서 올리면 자동으로 `UPLOADED`(수동 단계 없음)
2. **이 화면이 올리지 않은 장이 섞인 이어 올리기**: 1번은 PUT+verify, 2번은 PUT만 해 두고 상세를 열었다
   - 1번: "앞서(또는 다른 화면에서) 확인된 사진이에요. 사진을 보고 완료해 주세요." + 서버 사진
   - 2번: "서버에 올라간 사진이 있어요(… 이 화면에서 올린 것인지 알 수 없어요)"
   - 2번 '올라간 사진으로 확인' → "올라간 사진으로 확인했어요", 2/2 확인인데 **서버는 `UPLOADING`**(자동 완료 없음) → '완료하기' → `UPLOADED`. 스크린샷 `/private/tmp/claude-501/s/209412013948/scratchpad/t11/rr3-manual.png`
   - 첫 시도에서는 2번 파일이 앞 정상 수집과 같은 바이트라 `duplicate_image`로 거부됐다. 시험 데이터 문제이고 동작은 맞다. 다른 파일로 다시 했다
3. 머리글은 '사진 2장'만 보여 준다. 재리뷰 2의 참고 2(머리글 확인 수 어긋남)는 해소됐다

정리: 수집 3건·객체 10개·Auth 사용자·관리자·마트·지역·임시 역할을 지웠다. 공유 DB는 수집 0·버킷 객체 0·마트 0·지역 1(시드)·관리자 0·Auth 0·임시 역할 0이다. 서버를 끄고 복제본(임시 프로브 파일 포함)과 브라우저 공간을 정리했다.

## 지적 해제 여부

| 지적 | 판정 | 근거 |
|---|---|---|
| codex 재리뷰 2 S1-3 잔존(같은 키 재시도에서 다른 화면의 파일이 자동 확인·확정됨) | **해제** | 생성 재요청의 VERIFIED 장은 `own=false`로 서버 사진만 보여 주고, `uploaded=true` 장은 `on_server`로 둔다(자동 verify 없음). 자동 finalize는 모든 장이 `own`일 때만 한다. 두 경우 단위 테스트와, 같은 판정 경로를 쓰는 브라우저 2번에서 확인 |
| 재리뷰 2 참고 2(머리글 확인 수) | 해소 | 머리글에서 확인 수를 뺐다 |
| 재리뷰 2 참고 4(처음 열 때 VERIFIED인 장의 자동 완료) | 해소 | 열 때 VERIFIED인 장은 `own=false` → '완료하기' |

## 수정 회귀 확인(요청 범위)

- **PUT 기록이 잘못 남거나 사라지는지**: 문제를 찾지 못했다
  - `putAttemptId`는 그 실행이 살아 있을 때(세대가 같고 끊기지 않음) PUT 2xx를 받은 경우에만 기록한다(P2)
  - replace·충돌·거부에서는 지운다. 취소가 실패해도 남아서 '다시'에 자동 완료된다(P1)
  - URL 갱신·VERIFY_BUSY·verify 재시도에도 유지된다(P3·P4·P6)
  - 생성은 슬롯을 새로 만들어 null부터 시작한다
  - `own`은 verify 200 시점에 `putAttemptId == attempt_id`이고 `serverCopy`가 아닐 때만 true다
- **정상 흐름이 불필요하게 수동이 되는 경우**: 아래 세 경우만 수동이 되고, 모두 원칙상 이 화면이 PUT 성공을 모르는 경우라 의도된 동작이다(참고 1)
  - 이 화면이 PUT 2xx를 받지 못했다(PUT 응답 유실·중단, 취소 실패 중 PUT)
  - 화면을 다시 열었다(새로 고침·이어 올리기에서 이미 VERIFIED인 장)
  - '올라간 사진으로 확인'을 골랐다

  새 수집, verify 실패·재시도, 토큰 갱신, 거부 뒤 replace는 계속 자동이다

## 참고(지적 아님)

1. **수동 단계가 생기는 정상 경우**: 업로드 중 새로 고치거나 탭을 닫았다 다시 열면, 이 화면이 올린 사진이어도 '올라간 사진으로 확인'과 '완료하기'를 한 번씩 더 눌러야 한다. 안내 문구가 이를 설명하고 서버 사진을 보여 주므로 수용 가능하다. 사용자 경험보다 "보지 않은 파일은 확정하지 않는다"를 우선한 claude-main 원칙의 비용이다

## 반영 보류 여부(재리뷰 3)

**웹(`b7de790`)·API(`628c2be`): 반영 보류 없음, 새 지적 없음.** T11은 3회 안에 claude-review 기준으로 모두 해제됐다. claude-review는 이번 재리뷰에서 코드를 고치지 않았다.
