재리뷰 2 통과 유지 (`0d766fa`: 변경분 새 결함 없음, 반영 보류 없음. 테스트 보강 권고 1건 — 맨 아래 "재리뷰 2" 절) / 재리뷰 1 통과 (`4bef7e9`: 내 S3 4건 모두 해소, codex S1·S2 수정도 재현 확인, 새 결함 없음, 반영 보류 없음. 참고 2건 — 맨 아래 "재리뷰 1" 절 / 1차: 지적 있음 (S3 4건, 반영 보류 없음 — PR #28 `d5298b8`, claude-review 듀얼 검증))

# T12 독립 리뷰 — API·DB (PR #28 `feat/T12-redaction`)

- 대상: origin/main `445c2b6` 기준 `043bc46`·`041a1fc`·`d5298b8`. 웹은 범위 밖
- 기준: contract 5.6(+2절 VERIFY_BUSY), schema 5.2·6, migration `20261220090000_t12_redaction.sql`, PLAN 57행, SPEC BR-017, 2026-12-19 사용자 결정
- 상대 리뷰어 결과(`.codex-out/T12-review.md`)는 보지 않았다

## 검증

| 항목 | 결과 |
|---|---|
| 전체 API 테스트 `CI_FORBID_SKIPS=1 pytest` (공유 로컬 Supabase, `.env` 없음) | 1759 passed, 4 failed, skip 0. 실패 4건은 모두 `test_catalog_api` 마트 목록 테스트이고, 실행 중 다른 탭의 `T12 확인 마트`가 목록에 섞여 생겼다(`['T12 확인 마트', '남은 마트'] == ['남은 마트']`). 그 행이 정리된 뒤 `test_catalog_api.py`만 다시 돌려 160 passed → 실질 1763 passed |
| `tests/test_collection_redaction.py` | 26 passed |
| 순수 프로브(스키마·반올림·JPEG 검사) | 아래 표 |
| DB·API 프로브 4개(scratch 복제본, 끝에 정리) | 아래 표 |
| 흔적 | 수집 0·이미지 0·객체 0·테스트 역할 0, regions 1(seed). 마트·관리자·Auth 사용자는 시작 때 1(다른 탭 것)이었고 끝에 0 — 그 탭이 자기 데이터를 정리한 것이다(테스트는 자기 고유 id만 지운다) |

### 중점별 확인

1. **가림 정확성** — 통과
   - `pixel_rect`: 받은 double의 정확한 유리수로 floor/ceil, 경계로 자름, 최소 1px. `0.1+0.2` → 바깥쪽으로 1px 더 덮음(안전한 쪽), `width=5e-324` → 1px
   - 웹처럼 `px/W`로 정규화한 상자 20만 개(W 1~4096): **덜 덮는 경우 0**(오차는 늘 바깥쪽)
   - 검은 칠은 `clean.paste(rgb)` 뒤, `save` 전 → 인코더가 상자 안 원래 픽셀을 보지 못한다. 그래서 "원래 픽셀이 새지 않음"은 허용 오차가 아니라 구조로 보장되고, ≤48/≤4는 번짐 확인일 뿐이다
   - display에서 만든다: `_display`가 `exif_transpose` 뒤 info를 끊어 저장 → orientation 태그 없음. 회전 원본 테스트(80x120 위쪽 절반) 통과
   - 결과 마커 `APP0(16) DQT DQT SOF0 DHT×4 SOS`. 샘플링 `(1,1)(1,1)(1,1)`로 4:4:4 확인
2. **메타데이터** — 가린 본은 깨끗함(EXIF·XMP·COM 없음, RGB ICC만). `check_jpeg` 허용 목록에 우회 경로 있음 → **S3-1**
3. **전송 관문 `load_ai_inputs`** — 원본 미반환(경로가 DB 규칙 경로와 같고 `redacted/`·`display/` 접두사), 대체 변형 없음, 해시 대조, 한 장 차단 → 전체 차단을 확인. T13 우회 여지는 관례(문서·리뷰)로만 막혀 있다(참고 2). 경합 → **S3-3**
4. **동시성·일관성** — 첫 읽기와 잠금 안에서 `base_redaction_id` 대조, 진 쪽·DB 실패 쪽은 자기 객체 삭제, 커밋 → 옛 객체 삭제 순서 확인. 커밋 응답 유실 경로는 참고 3
5. **DB** — 7열 전부/전무, 상자 0개⇔no_pii, 트리거(UPLOADING 수집에서 직접 UPDATE → `collection_images_status_rules` 거부, PUT → 409 `not_redactable`), `app_api` 열 UPDATE 7개, 새 표·정책 없음(RLS 그대로). jsonb CHECK의 중첩 배열 허용 → **S3-2**. 재적용: 다른 migration처럼 한 번만 적용(`add column`에 if not exists 없음) — 체인 테스트 통과, 문제 아님
6. **API** — strict 좌표(`true` → `float_type`, 정수 `0`·`1`은 받음), 필드 누락 → `missing`, `no_pii_confirmed` 기본값 검사(`validate_default`) 동작, `boxes:null`이면 그 오류만, content `variant=redacted` 헤더(테스트), 로그에 좌표·경로 없음(`boxes=%d`만. 500은 예외 클래스만 기록해 CHECK 위반 DETAIL의 행 내용도 남지 않음). float/decimal 경계 → **S3-2**
7. **breaking 판정(7.1)** — **non-breaking**. `openapi.json`은 추가만 있다(삭제된 줄은 설명 문구와 `variant` 열거가 `"redacted"`를 더하며 바뀐 것뿐). 응답 필수 필드 추가는 7.1의 breaking 목록에 없다. 요청 쪽 `variant` 열거 추가도 기존 클라이언트를 깨지 않는다. `VERIFY_BUSY`는 기존 경로(verify)에서 뜻이 그대로이고 새 경로에만 같은 뜻("이미지 처리 차례 대기 초과")으로 쓴다 → 의미 변경이 아니다. 웹 픽스처 수정(`d5298b8`)은 응답을 **직접 만드는** 테스트 코드의 타입 문제이고, 소비자 쪽 break는 아니다

## 지적

### S3-1 `check_jpeg` 허용 목록이 마커 이름만 보고 내용은 보지 않는다
- 위치: `apps/api/app/modules/collection/redaction.py:139-144`(APP0·APP2), `:147`(DQT·DHT 길이)
- 재현(`pure_probe.py`): 서버가 만든 JPEG에 아래를 끼워도 `check_jpeg` → `None`(통과)
  - APP0 `JFIF\0` 헤더 뒤에 임의 바이트(JFIF 썸네일 자리. 원본 썸네일이 들어갈 수 있는 표준 위치)
  - APP2 `ICC_PROFILE\0\1\1` 뒤에 임의 바이트
  - DQT 세그먼트 길이를 늘려 뒤에 임의 바이트(Pillow는 이 파일을 못 연다. 그래도 관문은 통과)
  - 반면 JFXX·EXIF·COM·MPF·APP14·EOI 뒤 바이트는 제대로 막는다
- 영향: 객체는 서버 비밀 키로만 쓸 수 있고 가린 본은 해시 대조가 있다. 그래서 지금은 결정 A(display 해시 없음)와 같은 범위의 심층 방어 구멍이다. 다만 contract 5.6.5는 "허용되지 않은 메타데이터가 없어야 한다"고 적었고, JFIF 썸네일은 그 자체가 메타데이터 이미지다
- 제안: 서버가 실제로 쓰는 모양만 허용한다. APP0은 길이 16 + 썸네일 0×0, APP2는 ICC 시퀀스 번호와 선언 크기가 맞음, DQT·DHT는 표 길이 합 = 세그먼트 길이. 아니면 contract에 "구조 확인이며 내용 검사는 아님"이라고 범위를 적는다

### S3-2 API 검증과 DB CHECK가 "같은 규칙"이 아니다(두 방향)
- 위치: `apps/api/app/modules/collection/schemas.py:53`(double 합), `supabase/migrations/20261220090000_t12_redaction.sql:37-43`(lax jsonpath, numeric 합)
- (a) **API는 받는데 DB가 거부 → 500**: `{"x":0.5,"width":0.5000000010000001}`. double 합은 `1+1e-9` 이하로 반올림되지만, 십진 합 1.0000000010000001은 DB의 `<= 1.000000001`을 넘는다 → CHECK 위반 → `PUT` **500 INTERNAL_ERROR**(프로브 `EDGE_PUT 500`). 올린 객체는 `except BaseException` 경로로 지워져 고아는 없다. 이런 값은 조작한 입력에서만 나온다(웹의 `px/W` 합은 1e-16 수준)
- (b) **DB가 받는데 API는 못 읽음 → 500**: lax 모드는 `$[*]` 원소가 배열이면 풀어서 필터를 적용한다. 그래서 `[[{정상 상자}]]`, `[[]]`, `[[상자, 상자]]`가 CHECK를 통과한다(프로브 `DBCHECK nested_* accepted`). `[[]]`를 넣으면 그 수집 상세 `GET`이 **500**이 된다(프로브 `NESTED_GET 500`). API는 이 모양을 쓰지 않으므로 `app_api` 직접 쓰기에서만 생긴다(심층 방어 주장과 다름)
- 제안
  - (a) API 경계 비교를 DB와 같은 십진 정확값으로 한다. 예: `Decimal(repr(x)) + Decimal(repr(w)) <= Decimal("1.000000001")`. 아니면 DB 상한을 API보다 조금 느슨하게 둔다. 경계값 테스트 1개 추가
  - (b) CHECK에 `not jsonb_path_exists(redaction_boxes, 'strict $[*] ? (@.type() != "object")')`를 더하거나, 필터 전체를 `strict`로 바꾸고 키 누락은 `exists(@.x)`로 본다. `[[]]`·`[[상자]]` 거부 테스트 추가

### S3-3 `load_ai_inputs`가 읽는 도중 교체·해제되면 옛 가린 본을 돌려줄 수 있다(contract 문구가 실제보다 강하다)
- 위치: `apps/api/app/modules/collection/ai_input.py:80-81`(DB 계획 → 내려받기 사이 재확인 없음), `docs/api/contract.md:819`
- 재현(프로브 `test_race_old_redaction_served_when_old_delete_fails`)
  1. 상자 1개로 가림, `_plan`이 경로를 읽음
  2. 관리자가 상자를 더해 다시 가림(옛 객체 삭제 실패 = T14 고아)
  3. `_fetch`가 **옛 가린 본**(상자 1개, 해시 일치)을 돌려줌. 새로 부르면 새 것
- 옛 객체 삭제가 성공해도, 다운로드가 "커밋 뒤, 삭제 전"에 일어나면 같은 결과다. DELETE(해제)도 같다: 관리자가 가림이 틀려 해제한 영수증의 옛 가린 본이 나간다
- contract 5.6.5 race 문구 "`object_missing`·`hash_mismatch`로 끝나 차단된다(안전한 쪽)"는 삭제가 다운로드보다 먼저일 때만 맞는다
- 지금은 호출자(T13)가 없어 실제 유출 경로는 없다 → 반영 보류 아님
- 제안(하나 이상)
  - 문구를 "옛 객체가 남아 있으면 옛 가린 본을 돌려줄 수 있다 — 막는 것은 T13의 전이 뒤 호출 + 트리거"로 고친다
  - 함수 안에서 막으려면, 다 내려받은 뒤 같은 연결로 이미지 행의 `redaction_id`·`redaction_sha256`·`status`·`released_at`을 다시 읽어 계획과 다르면 차단한다(새 reason 또는 `hash_mismatch`)
  - **T13 병합 조건**으로 TASKS에 적는다: 처리 중 상태 전이 커밋 **뒤** 호출, 그 상태에서 트리거가 가린 본 열 변경 거부, 테스트

### S3-4 (작음) 문서·코드의 작은 어긋남
- contract 5.6.4 422 표: `bool_type`(no_pii에 null)·`list_type`(boxes null)도 나온다. 표에 없다 — 프로브로 확인
- `ai_input.py:109,133`의 `assert`는 `python -O`이면 빠진다. 빠져도 `id`가 없으면 만든 경로가 `…/None.jpg`가 되어 경로 대조에서 `unexpected_path`로 막히므로 fail-closed는 유지된다. 그래도, 명시적 `AiInputBlocked("image_not_ready")`가 의도에 맞다

## 참고(지적 아님)

1. 결정 A(display 해시 없음)의 남은 위험은 문서에 정확히 적혀 있다. S3-1을 고치면 같은 경로의 심층 방어도 조금 나아진다
2. T13 우회 방지는 관례뿐이다. T13 리뷰 때 `storage.download`·`open`·`content`를 AI 모듈이 직접 부르지 않는지 확인하거나, `ai_input`만 AI 쪽에서 import할 수 있게 하는 간단한 테스트(모듈 import 검사)를 두면 사람 리뷰에 기대지 않아도 된다
3. `redact`의 `except BaseException` → 새 객체 삭제: COMMIT이 서버에는 적용됐는데 클라이언트가 오류를 받는 경우(연결 끊김), DB는 지운 객체를 가리킨다. 결과는 fail-closed다(`load_ai_inputs` → `object_missing`, content → 404). 다시 PUT하면(base = 현재 id) 회복된다. 문서 5.6.6 표에 한 줄 적어 두면 T14 고아 규칙과 함께 보기 쉽다
4. 세마포어 + 디코드 락 대기는 최악 10+10초다. 웹 프록시 15초를 넘을 수 있는 것은 T11 verify와 같은 구조라 새 문제가 아니다

## 반영 보류 여부

**없음.** S3 4건은 모두 다음 중 하나다: 서버 비밀 키나 `app_api` 직접 쓰기가 필요하다, 조작한 1e-9 경계 입력이 500을 내지만 데이터는 손상되지 않는다, 아직 호출자가 없다. 개인정보 핵심인 "상자 안 원래 픽셀 비유출", "원본 미반환", "영수증 미가림 차단", "메타데이터 제거"는 확인했다. S3-3은 T13 착수 전 문구 정정과 병합 조건 기록을 권한다.

---

## 재리뷰 1 (`4bef7e9`, 수정 커밋 `3317131`·`1794767`·`e154051`·`4bef7e9`)

판정: **통과.** 반영 보류 없음(1차에도 없었다). codex-main의 1차 지적은 이번 회차에 수정 확인 목적으로 읽었다.

### 검증

| 항목 | 결과 |
|---|---|
| 전체 API 테스트(공유 로컬 Supabase, `.env` 없음, `CI_FORBID_SKIPS=1`) | **1791 passed**, skip 0 |
| 순수 프로브 `pure2.py` | 아래 해소 표 |
| DB 프로브 3개(scratch 복제본) | 아래 해소 표 |
| 돌연변이 5개(scratch 복제본에서 수정을 되돌리고 관련 테스트 실행) | 모두 **실패로 잡힘**(아래) |
| 흔적 | 수집·이미지·객체·마트·관리자·Auth 사용자·테스트 역할 0, regions 1(seed). 복제본 삭제 |

### 내 지적 해소

| 지적 | 확인 |
|---|---|
| S3-1 `check_jpeg` 내용 미검사 | 해소. JFIF 뒤 임의 바이트 → `metadata_present`, ICC 뒤 덧붙임(선언 크기 불일치) → `metadata_present`, SOS만 있는 입력 → `not_jpeg`. ICC **안**에 숨긴 바이트(선언 크기를 맞춤)는 파서를 통과하지만 `strip_for_ai`가 APP2를 통째로 빼서 반환 바이트에 남지 않는다(`ICC_PROFILE`·비밀 문자열 없음, 다시 파싱 OK, 디코드 64×48) |
| S3-2 API·DB 규칙 불일치 | 해소. `0.5+0.5000000010000001`·`0.1+0.9000000010000001` → API 422 `box_out_of_bounds`, DB도 거부. `0.5+0.500000001`(= 1.000000001)은 **둘 다 받음** → 경계 일치. DB `[[상자]]`·`[[]]`·`[null]` 거부(공유 DB 제약도 새 정의인 것 확인) |
| S3-3 읽는 도중 교체·해제 | 해소(범위 정정 포함). 1차 재현 그대로(옛 객체 삭제 실패 + 내려받은 뒤 재가림) → `changed_during_load`. contract 5.6.5가 "재확인 직후 변경은 못 막음, T13 전이 뒤 호출이 막음"으로 정확해졌다. `allowed_statuses` 기본값 제거 |
| S3-4 422 표·assert | 해소. 표에 `list_type`·`bool_type`, `assert` → `image_not_ready` |

### codex 지적 수정 확인(재현 기준)

- **S1-1 ICC 유출**: 해소
  - `render`는 ICC를 sRGB 변환에만 쓰고 결과에 넣지 않는다. 변환은 칠하기 전이라 상자는 `(0,0,0)` 그대로
  - 비밀 문자열을 숨긴 ICC로 렌더 → 결과에 없음
  - 관문은 display의 ICC도 뺀다
- **S1-2 커밋 불명 삭제**: 해소. `body_done` 경계를 검토했다
  - 본문 안 예외(락·검사·`set_redaction`·재조회 실패)는 COMMIT 전 → 롤백 확정 → 삭제
  - 본문 뒤 예외(COMMIT 중)는 보존 + 503
  - COMMIT에서 40001(직렬화 실패)이 나면 실제로는 롤백 확정인데도 보존된다 → 고아 1개가 T14로 간다. 안전한 쪽이라 지적하지 않음
  - DELETE는 커밋 뒤에만 지우는 구조라 원래 안전
- **S2-1 경합**: 위 S3-3과 같음
- **S2-2 구조**: SOF 1회·SOS 앞, SOS 길이·엔트로피 데이터 존재, DQT·DHT 표 길이 합, APP0 16바이트·썸네일 0, EOI 뒤 없음 + 실제 디코드 크기 = SOF 크기. Pillow 변형(progressive·4:2:0·optimize·회색조)은 모두 통과 → 정상 display 오탐 없음
- **S2-3 좌표**: 위 S3-2와 같음

### 새 결함 점검(요청 항목)

- **APP2 제거가 다른 세그먼트·경계를 깨는가**: 깨지 않음
  - `kept`는 SOI·EOI·APP2를 뺀 모든 구간을 순서대로 이어 붙인다
  - ICC 2조각을 순서를 바꿔 DQT 사이에 끼운 입력 → 제거 결과가 ICC 없는 원본과 **바이트까지 같음**, 디코드 OK
  - 제거 뒤 바이트를 다시 디코드하고 크기를 대조하므로, 경계가 깨지면 `undecodable`로 막힌다
- **`decoder_busy`가 fail-closed인가**: 그렇다. 디코드 락을 쥔 채 대기 0.2초로 호출 → `decoder_busy`, 해당 image_id, 반환 바이트 없음. 락을 풀면 1장 반환
- **commit 불명 판정 경계**: 위 S1-2 참조. 테스트가 "커밋 후 연결 끊김"을 `psycopg.Connection.transaction` 래핑으로 재현하고, 서버 커밋·객체 보존·해시 일치·관문 통과까지 본다

### 돌연변이(회귀 테스트 유효성)

| 되돌린 수정 | 결과 |
|---|---|
| 내려받은 뒤 재확인 제거 | `-k during_load` 2 failed |
| `body_done` 무시(늘 삭제) | `-k commit_unknown` PUT 쪽 1 failed(DELETE 쪽은 구조상 무관해 통과) |
| 관문 ICC 제거 안 함 | `-k icc` 2 failed |
| 가린 본에 ICC 다시 넣음 | 4 failed |
| 좌표를 double 합으로 비교 | 1 failed |

### 참고(지적 아님)

1. **엔트로피 데이터 뒤 꼬리 바이트**: 마지막 스캔 데이터와 EOI 사이에 `FF`가 없는 임의 바이트를 덧붙이면 `parse_jpeg`도 디코드도 통과하고(libjpeg는 경고만 낸다), 그 바이트가 반환본에 남는다(`pure2.py` "entropy trailing junk")
   - 가린 본은 해시 대조로 막힌다. 결국 결정 A(해시 없는 display를 비밀 키로 바꿔치기)와 같은 남은 위험이다
   - 구조 검사만으로는 숨은 데이터를 완전히 배제할 수 없다. contract 5.6.5 "남은 위험"에 한 줄 적어 두거나, 필요해지면 `display_sha256`(결정 A의 대안)으로 닫는다
2. 관문이 ICC를 빼면 P3 display가 sRGB로 해석되어 색이 조금 바랜다. 가격 추출에는 영향이 없고 문서(5.6.5 7)에 적혀 있다

---

## 재리뷰 2 (`0d766fa`, 수정 커밋 `e01997b`·`60e4858`·`0d766fa`)

판정: **통과 유지.** 변경분이 재리뷰 1의 통과를 뒤집지 않는다. 반영 보류 없음.

### 검증

| 항목 | 결과 |
|---|---|
| 전체 API 테스트(공유 로컬 Supabase, `.env` 없음, `CI_FORBID_SKIPS=1`) | **1814 passed**, skip 0 |
| 하한 공식 오탐 프로브 `pure3.py` | 아래 |
| 돌연변이 2개(scratch 복제본) | 아래 |
| 흔적 | 수집·이미지·객체·마트·관리자·Auth·테스트 역할 0, regions 1(seed). 복제본 삭제 |

### 하한 공식(블록 수 × 순차 2비트 / progressive 1비트) — 오탐 없음

- **이론:** 허프만 부호는 1비트 이상이다
  - 순차는 블록마다 DC 부호 1개 + (EOB 또는 마지막 AC 부호) 1개 → 2비트 이상
  - progressive는 DC 첫 스캔에서 블록마다 1비트 이상
  - 블록 수는 MCU 채움 없이 성분별 `ceil(ceil(W·h/hmax)/8)×…`로 센다. 실제 부호화 블록 수 이하라 하한이 맞다. 산술 부호(SOF9~)는 SOF 허용 목록 밖
- **실측:** 아래 조합 전부 통과(실패 0)
  - 단색 4색 × 크기 8종(1×1·8×8·9×17·17×9·640×480·4096×3000·3000×4096·4096×4096) × 인코더 옵션 6종
    - 옵션: q85 4:4:4 optimize, q85 기본, q85 4:4:4 progressive, q95, q50 4:2:2, q85 progressive optimize
  - 회색조
  - 무작위 잡음 150개(크기·품질·샘플링·optimize·progressive 무작위)
  - RST 매 블록·매 행
- **여유는 0이다(정상):** 단색 영상은 하한에 **정확히** 걸친다(엔트로피 비트 / 하한 = **1.000**)
  - 640×480 회색 q85 4:4:4 optimize
  - T11 `inspect`가 만든 display(4096² 흰색, 6000×4500 검정 → 4096, 4032×3024 회색)
  - 그 display를 **전체 검정으로 가린 가린 본**(`render(Box(0,0,1,1))`)
  - 이론상 하한이라 `<`(현재 코드)면 통과하고, `<=`면 정상 영상이 막힌다
- **가짜 데이터:** 스캔에 0x00 1·10바이트, RST만 200바이트 → `not_jpeg`. 하한을 넘는 가짜 바이트(256² 4:2:0에서 767바이트)는 통과하고 디코드된다 → 문서의 "구조로 구분 불가 = 결정 A 남은 위험"과 같음
- **RST·DNL:** RST는 데이터에서 빼고 세며, 매 블록 RST 영상도 통과한다(비율 4.0). DNL(0xDC)·SOF 높이 0은 `not_jpeg`(fail-closed). Pillow는 DNL을 쓰지 않는다
- **`LOAD_TRUNCATED_IMAGES`:** 켜져 있으면 디코드 결과를 믿지 않음(None → `undecodable`). 맞다

### 그 밖의 변경

- **좌표 Fraction:** `1e-30 + 1.000000001` → 422(DB numeric 정확 합과 일치), `0 + 1.000000001` 받음, `5e-324` 받음. Decimal 28자리 반올림 경계가 사라졌다
- **`too_large`:** 기준 `images.DISPLAY_MAX_SIDE` = 4096. T11 display(`thumbnail(4096, 4096)` → 회전 뒤에도 긴 변 ≤ 4096)·가린 본(display와 같은 크기)과 일치하고, 4096 정확히는 통과(`>` 비교). 디코드 전에 막아 메모리도 묶인다

### 돌연변이

| 변경 | 결과 |
|---|---|
| 하한 검사 제거 | `test_collection_redaction.py` 2 failed → 테스트 유효 |
| 하한 비교를 `<=`로 엄격화(정상 단색 영상을 막게 됨) | **57 passed — 못 잡음** |

### 권고(S3, 테스트 보강 — 판정은 바꾸지 않음)

- 정상 입력이 하한에 **정확히** 걸리는 경우를 고정하는 테스트가 없다
  - 기존 `flat444`(4096×3000)는 144,283B 대 144,000B로 283바이트 여유가 있어, `<=`로 바뀌어도 통과한다
  - 실제 서버 출력인 **전체 검정 가린 본**과 단색 display는 비율 1.000이다. 하한 비교가 한 칸만 엄격해져도 "영수증 전체를 가린 가린 본"이 AI 관문에서 `not_jpeg`로 막힌다
  - 이런 회귀를 테스트가 잡지 못한다
- 제안: `render(display, [Box(0, 0, 1, 1)])` 결과(또는 640×480 단색 q85 4:4:4 optimize)가 `parse_jpeg`를 통과하는 테스트 1개. 가능하면 비율 == 1임도 단정한다
