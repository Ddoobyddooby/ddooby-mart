지적 있음

PR #28 · codex-main 독립 리뷰 · 445c2b6 → 043bc46 → 041a1fc → d5298b82699ae8e1ddebb6681f2ae71a0ad2366f. **반영 보류**. S1 두 건의 수정과 회귀 테스트를 재검증해야 해제한다. 예외 승인 없음. 웹 PR 제외. 아래 Python 파일은 apps/api/app/modules/collection/ 기준.

## S1-1 원본 ICC 내부 바이트가 영수증 전체 가림 뒤에도 외부 입력에 남음

images.py:163,184-193 · redaction.py:76-96,139-144 · ai_input.py:144-149. BR-017, PLAN:57, contract 5.6.5 위반.

- 합성 JPEG에 ICC로 16바이트 패딩 + RGB 공백 + GPS_TEST_ONLY를 넣고 EXIF orientation 6, 80×40 흰색 → inspect → render(0,0,1,1) → load_ai_inputs(저장소와 DB 대역, 실제 출력 해시 사용). 40×80 전체 검정이지만 시험 문자열이 반환됐다. Pillow 생성 sRGB 프로필 뒤에 같은 표식을 붙여도 render 결과에 그대로 남고 check_jpeg는 None이다. 실제 외부 전송은 하지 않았다.
- RGB 위치 4바이트와 APP2 접두사만 확인해 원본 유래 임의 데이터를 복사한다. 해시는 그 복사본에 대해 일치한다. 서버에서 고정 프로필로 변환하거나 원본 프로필을 제거하고 기존 display·가린 본도 전송 직전 신뢰하는 프로필만 허용한다. 가짜 ICC·정상 프로필 뒤 추가 데이터·정상 프로필·기존 객체를 회귀 검증한다.

## S1-2 COMMIT 결과가 불명확할 때 현재 객체 삭제

service.py:686-711. 트랜잭션 종료 중 서버는 커밋했지만 연결이 끊겨 응답을 못 받으면 BaseException 분기가 새 경로를 삭제한다. DB는 가림 완료인데 content는 객체 없음, AI도 object_missing으로 막힌다. T14 고아 정리로 복구할 수 없다.

- 실제 redact에 저장소·DB 대역을 주고 set_redaction으로 현재 경로를 반영한 뒤 transaction.__exit__에서 ConnectionError를 주입하니 delete 인자가 현재 경로와 일치했다. 실제 DB 연결 단절 실험은 하지 않았다.
- 명확한 패배·롤백만 즉시 삭제하고 커밋 여부 불명은 T14로 넘긴다. 커밋 성공 후 응답 유실, 확정 롤백, 동시 PUT 패배를 구분해 현재 객체 보존과 정리를 검증한다.

## S2-1 가림 해제 중 이전 입력을 반환할 수 있음

ai_input.py:72-81,95-104 · docs/api/contract.md:819. 다운로드가 옛 바이트를 확보한 뒤 DELETE 커밋이 끝나는 순서를 대역으로 재현했다. download 반환 직전 DB 가림을 비워도 결과 1장이 반환됐다. PUT 교체도 같은 문제다. 옛 해시는 옛 계획과 일치한다. T12에는 외부 호출이 없어 실제 유출은 확인되지 않았다.

- 문서의 경합 보장 범위를 정정하고 T13은 변경 불가 처리 상태 전이 후에만 호출하도록 강제한다. UPLOADED 기본값을 전송에 쓰지 않도록 분리하고 처리 상태에서 동시 변경 거부 및 직접 Storage 우회 금지를 통합 검증한다. 단순 재조회만으로 전송까지 보호할 수 없다.

## S2-2 JPEG 구조 검사에서 영상 없는 입력 허용

redaction.py:125-154 · ai_input.py:137-149. FF D8 FF DA 00 02 FF D9만으로 check_jpeg가 None이다. SOF도 영상도 없다. 해시 없는 전단지 display가 이 상태면 그대로 반환한다. APP0도 JFIF 접두사만 확인해 썸네일과 잉여 바이트를 구별하지 않는다. 서버 인코더 출력에 맞는 SOF·SOS 길이와 순서, 실제 영상 데이터 및 APP0 형식을 검증하고 손상·썸네일 사례를 추가한다.

## S2-3 API와 DB 좌표 상한 불일치

schemas.py:52-65 · repository.py:262 · supabase/migrations/20261220090000_t12_redaction.sql:37-43. x=0.1, width=0.9000000010000001, y=0, height=1은 RedactionBox 통과, 같은 JSON에 격리 PostgreSQL 17의 실제 CHECK 식은 false. float 합과 numeric 합이 달라 422 대신 저장 단계 제약 오류가 난다. HTTP 최종 상태는 확인 필요. JSON 직렬화와 같은 십진 표현으로 합을 비교해 box_out_of_bounds와 body/boxes/0을 반환하고 경계 양쪽을 검증한다.

## 확인한 범위

- 대상 worktree에서 python -B -m pytest -p no:cacheprovider -q tests/test_collection*.py 36 passed. Fraction은 파싱된 double 기준 바깥쪽 반올림, EXIF 회전 후 display에 인코드 전 불투명 채움. ≤48·안쪽 ≤4는 표본 품질 기준이고 원본 제거 근거는 픽셀 덮어쓰기 순서다. 이전 JPEG 압축·축소가 상자 밖에 남긴 흔적이나 사람이 빠뜨린 영역까지 보장하지 않는다.
- 정적 확인상 원본 경로 거부, 가린 본 해시, 대체 변형 없음, 한 장 실패 시 전체 반환 중단. 수집 SHARE → 이미지 UPDATE 잠금 안에서 base 재확인, 패배 경로 정리, 정상 커밋 뒤 옛 객체 삭제. 422 기본값 검증·409 loc·redacted JPEG inline/private no-store·로그에 좌표와 내용 미기록 확인. HTTP·로그 실환경은 미실행.
- 기존 트리거 연결과 권한 확인을 위해 T11 SQL까지 대조했다. 7열 동시 null/값, 빈 배열과 no_pii 동치, 상태 트리거, UPDATE 7열, 기존 RLS 유지. 기존 테이블 단위 INSERT 권한도 새 열에 미치며 값 설정은 트리거가 막는다. 격리 일회용 컨테이너에서 SELECT로 정상·키 누락·배열 좌표·상한 사례 확인. chain 목록 포함, SQL 자체는 ADD COLUMN 등으로 중복 실행 불가. 금지된 migration·reset·stop 및 공유 DB 접근 없음. 실제 chain·기존 데이터 업그레이드·권한 실행·DB 통합 테스트는 확인 필요.
- contract 7.1 및 OpenAPI diff 기준 응답 필수 필드 추가와 요청 variant 확장은 non-breaking. VERIFY_BUSY는 기존 verify의 대기 초과 의미·503·Retry-After 5가 유지되고 새 PUT에 같은 처리 자원 대기 실패가 추가돼 기존 호출 기준 non-breaking으로 판단한다. 문서에는 기존 의미 유지와 신규 경로 적용을 구분해 적기를 권한다.

## 재리뷰 1

지적 있음 · PR #28 d5298b8 → 4bef7e96a15058ec6c10cafa44ec29f8bdddb29e. S1 두 건에 대한 보류 사유는 해소됐다. 다만 영상 없는 입력이 실제 반환되어 T12 외부 전송 전 실패 차단 기준(contract 5.6.5 단계 6)을 충족하지 못하므로 **반영 보류 유지**. S2-2의 아래 두 입력이 모두 관문에서 차단되고 정상 영상 회귀가 없음을 재검증하면 이 보류를 해제한다. 예외 승인 없음.

### S2-2 일부 미해소 — 채움·재시작 마커만 있는 스캔 허용

redaction.py:231-235,300-322 · ai_input.py:160-173. Pillow로 만든 40×30 RGB baseline JPEG의 SOS 헤더 끝부터 EOI 직전까지를 각각 FF 한 바이트 또는 FF D0로 교체했다. 두 경우 모두 check_jpeg는 None, decoded_size는 (40,30), VERIFIED 전단지 display 대역으로 load_ai_inputs가 각각 1장을 반환했다. 외부 전송은 하지 않았다.

기존 빈 스캔 테스트는 길이 0만 잡는다. FF 채움과 RST만으로도 위치가 전진하고 Pillow가 손상을 복구해 크기를 돌려준다. 스캔마다 일반 데이터 바이트 또는 FF 00이 실제로 있었는지 추적하고 채움·RST는 제외한다. 두 사례 모두 not_jpeg로 전체 차단되는지, 정상 progressive·FF 00·RST 포함 영상이 유지되는지 검증한다.

### S2-3 일부 미해소 — Decimal 합산 정밀도 경계

schemas.py:58-65 · repository.py:262 · 20261220090000_t12_redaction.sql:35-45. 기존 사례는 수정됐으나 x=1e-30, width=1.000000001, y=0, height=1은 RedactionBox가 허용했다. 기본 Decimal 정밀도 28에서 합이 상한으로 반올림된다. 네트워크 없는 일회용 PostgreSQL 17에서 대상 CHECK 식 그대로 SELECT한 결과 false, x=0 대조군 true, [[]] false. API 검증을 지나 DB에서 거부된다. HTTP 최종 상태는 확인 필요. Decimal(repr(v))를 Fraction으로 변환한 뒤 정확한 유리수 합과 상한을 비교하고 양 축 모두 0과 미소 양수 경계에서 허용·422를 검증한다.

### 해소 및 검증 범위

- S1-1 해소. render 결과에 원본 ICC가 없다. ICC 안에 마커 모양 바이트를 넣고 APP2 세 조각으로 나눈 baseline·progressive 두 JPEG 모두 실제 관문 반환값이 동일 조건의 무프로필 인코딩과 바이트 단위로 일치했다.
- S1-2 해소. service.py:686-750에서 본문 마지막에만 body_done을 설정한다. 실제 redact에 DB·Storage 대역을 주고 본문 실패, transaction 종료 중 OperationalError, 정상 신규 저장 순으로 업로드 각 1회, 삭제 각각 1·0·0회 확인. DELETE도 정상 종료 후에만 삭제한다. DB 테스트는 실제 transaction 종료 뒤 예외를 넣고 현재 경로·내용까지 확인하는 구조다.
- S2-1 해소. 허용 상태 필수화와 재조회 비교, PUT·DELETE 경합 테스트 및 문서 정정 확인. T13에서 처리 상태 전이 커밋 후 호출을 검증해야 한다.
- 동시성 검증을 위해 images.py의 공용 잠금까지 확인했다. 실제 잠금을 점유하고 대기 시간을 프로세스 안에서 0으로 설정하니 decoder_busy 예외로 반환이 중단됐고 해제 뒤 정상 1장 반환됐다. 이 경로의 자동 회귀 테스트 추가를 권한다. 크기 제한도 확인 필요하다. images.py:43에서 Pillow 상한을 끄므로 redaction.py:317-322의 새 load 전에 parsed.width × parsed.height를 MAX_PIXELS와 비교하기를 권한다. 과대 영상 실행은 하지 않았다.
- 대상 트리에서 python -B -m pytest -p no:cacheprovider -q tests/test_collection*.py 50 passed. 전체 API 1791건·CI는 전달받은 결과이며 직접 재실행하지 않았다. 공유 DB·migration·reset·실제 연결 단절·외부 호출 없이 검증했다. 대상 트리 clean.

## 재리뷰 2

통과 · PR #28 4bef7e9 → 0d766fa211f27f85a44d1bce49e59f122ce92f5b (e01997b·60e4858·0d766fa). **codex-main 반영 보류 해제**. 직전 보류 조건을 충족했고 변경 범위에서 새 지적은 없다. 예외 승인 없음. 듀얼 상대 판정은 별도다.

- S2-2 해소. VERIFIED 전단지 DB·Storage 대역으로 load_ai_inputs를 실행했다. 40×30 RGB 순차 JPEG의 스캔을 FF 단독, FF D0 단독, FF 00 단독, FF D7 10회로 바꾸면 모두 not_jpeg다. DNL 삽입도 not_jpeg다. redaction.py:291–360에서 채움과 RST는 제외하고 FF 00은 한 바이트로 센다. 높이 0과 DNL은 서버 출력 범위 밖이다.
- 하한 검증. 성분별 표본 크기를 올림한 뒤 8×8 블록으로 올림하면 MCU 채움 블록을 과다 계산하지 않는다. 순차는 블록별 DC와 AC 부호, progressive는 첫 DC 부호만으로 각각 최소 2·1비트다. q85 단색 124건(홀수 크기·양축 4096 경계·4:4:4/4:2:0·순차/progressive·최적화 유무·RST 설정 조합) 모두 반환됐다. 4096×3000 RGB(128,128,128) 최적화 순차의 실측/하한은 각각 144000/144000, 72192/72064바이트다. **4:4:4는 여유 0**이므로 미만 비교를 유지해야 한다. progressive는 각각 144096/72000, 72256/36032다. FF 00이 있는 잡음 영상 6건도 RST 간격 1·7·65535에서 통과했다. RST 순번·간격 자체의 정합성이나 허프만 스트림 완전성까지 보증하지 않는다. 하한 이상 손상 데이터와 EOI 직전 꼬리의 위험은 contract 5.6.5 결정 A 범위에 남는다.
- T11 상한 대조를 위해 images.py:36,166–186까지 확인했다. _display와 render([]) 실제 출력은 각각 q85 최적화 순차 4:2:0과 4:4:4다. 4097×31·31×4097 입력은 긴 변 4096으로 줄었고 4096×3000 포함 출력 6건 모두 관문을 통과했다. ai_input.py:163–166은 같은 DISPLAY_MAX_SIDE를 쓴다. decoded_size 호출 시 실패하도록 대체해도 4097×8, 8×4097은 too_large였다. LOAD_TRUNCATED_IMAGES 활성 시 undecodable, 잠금 점유 시 decoder_busy, 해제 후 정상 반환을 확인했다.
- S2-3 해소. schemas.py:53–67의 Fraction(repr(v)) 합산은 직전 Decimal 반올림을 없앤다. RedactionBox에서 양 축 각각 길이 1.000000001에 시작점 0은 허용, 1e-30·1e-300·5e-324는 거부했다. HTTP 422와 DB 저장 테스트는 코드로 확인했다.
- 대상 apps/api에서 .venv/bin/python -B -m pytest -p no:cacheprovider -q tests/test_collection*.py 직접 실행 67 passed. 전체 API 1814건·CI 4잡은 전달받은 결과다. HTTP·DB 통합 실행은 확인 필요. 공유 DB·reset·migration·외부 전송 없이 검증했고 대상 트리는 전후 clean이다.
