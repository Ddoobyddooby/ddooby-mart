지적 있음

# T03 독립 리뷰 · PR #3

기준은 `347b893...6e0bf1607e4f578186bf27bab36c19d79de36236`이다. `75f5445`의 API 기반과 `6e0bf16`의 금액 타입을 함께 검토했다. 금액 규칙은 사용자 결정을 반영한 PR #4의 `7906c0b` SPEC·PLAN과 대조했다.

**반영 보류.** 공통 5xx에서 내부 문자열을 응답·로그에 흘릴 수 있다. 해제 조건은 S1의 응답·로그 회귀를 고치고, 테스트용 비밀이 양쪽 어디에도 남지 않음을 검증하는 것이다.

## 지적 사항

### S1 · 공통 5xx가 내부 문자열을 응답 또는 로그에 담는다

- 위치는 `apps/api/app/core/errors.py:141`~160, 180~183, `docs/api/contract.md:56`, PLAN 3.3절이다.
- 운영과 동일한 앱 팩토리에 일회용 메모리 내 라우트를 붙여 확인했다. `HTTPException(500, detail=<더미 내부값>)`와 `AppError(503, ..., <더미 내부값>)`는 각각 그 값을 응답에 실었다. 처리되지 않은 `RuntimeError(<더미 내부값>)`는 응답 본문을 가렸지만 앱의 `logger.exception` 로그에 값을 남겼다. 설치된 Starlette는 처리 후 예외를 다시 던지고 Uvicorn도 예외 스택을 기록하는 경로가 있다. 현재 운영 라우트나 실제 키가 노출됐다는 증거는 없다.
- 5xx 공개 응답은 기본 메시지나 검토된 고정 메시지로 제한하고, 예상 가능한 의존성 오류는 경계에서 안전한 코드·문구로 매핑한다. 미처리 오류는 요청 ID와 오류 분류 등 허용된 정보만 기록하도록 앱과 ASGI 서버 양쪽을 확인한다. 실제 키 대신 더미 연결 문자열을 사용해 명시적 HTTP 500, AppError 5xx, 미처리 500의 본문·헤더·로그를 테스트한다.

### S2 · CORS가 공통 오류 계약을 두 경로에서 우회한다

- 위치는 `apps/api/app/main.py:28`~37, `apps/api/app/core/errors.py:186`~190, `docs/api/contract.md:16`, 34다.
- 허용 출처를 설정하고 메모리 내에서 확인했다. 허용된 `Origin`의 미처리 예외는 JSON 500과 요청 ID를 반환했지만 `Access-Control-Allow-Origin`이 없어 브라우저 JS가 공통 오류를 읽을 수 없다. 허용·거절된 preflight는 각각 200·400이며 둘 다 요청 ID가 빠지고, 거절된 400은 `text/plain`이다.
- 미처리 오류에도 허용된 출처의 CORS 헤더가 적용되도록 ASGI 미들웨어 배치를 바로잡는다. preflight는 요청 ID를 부여하거나 프로토콜 응답의 예외 범위를 계약에 명시한다. 허용·거절 출처와 500을 함께 테스트한다.

### S2 · readiness의 연결 제한이 쿼리 대기 시간을 제한하지 않는다

- 위치는 `apps/api/app/db/health.py:19`~29, `apps/api/app/api/health.py:47`~53, `docs/api/contract.md:113`, 127이다.
- DB 연결은 즉시 성공시키고 `SELECT 1`만 2.3초 지연시키는 대역으로 요청했다. 연결 옵션은 2초였고 요청은 약 2.34초 뒤 200을 반환했다. 동기 핸들러는 이벤트 루프 밖에서 기다리지만 DB 응답이 지연되는 동안 요청과 스레드 슬롯을 점유한다. 문서의 2초는 연결 제한으로 명시되어 있다. 여러 호스트가 있는 DSN에서는 연결 제한도 호스트별로 적용된다. [PostgreSQL libpq 연결 옵션](https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-PARAMKEYWORDS)
- readiness의 연결·쿼리 예산을 명시하고 DB statement 제한과 클라이언트 대기 제한을 적용한다. 연결 이후 응답이 끊기는 경우에도 설정한 예산 내에 503으로 끝나는지 검증한다. 일반 API timeout 정책은 T10에서 계속 정할 수 있다.

### S2 · 명시적으로 요청한 실DB 테스트가 접속 실패를 건너뛴다

- 위치는 `apps/api/tests/test_health.py:62`~82, `docs/DEVELOPMENT.md:52`~53이다.
- `TEST_DATABASE_URL`을 닫힌 로컬 포트로 지정하고 health 테스트를 실행하니 6 통과·1 건너뜀, 종료 0이었다. CI나 통합 검증에서 환경변수를 지정해도 DB 성공 경로를 실제로 실행했는지 종료 코드로 확인할 수 없다.
- 환경변수가 없을 때만 건너뛰고, 값이 있으면 별도 사전 접속 없이 readiness를 호출해 200을 단언한다. 주소나 비밀번호를 출력하지 않는 실패 메시지를 유지한다.

### S3 · 서버 Decimal의 소수 자릿수 때문에 정수 원화가 거부된다

- 위치는 `apps/api/app/core/money.py:36`~52, `docs/api/contract.md:23`, 30이다.
- `TypeAdapter(Won).validate_python(Decimal("1290.00"))`가 실패한다. JSON 문자열 `"1290.00"`은 계약대로 거절해야 하지만, 수치가 정수인 서버 계산 결과도 고정 소수 문자열로 변환한 후 같은 정규식을 적용하면서 거부된다.
- 서버 `Decimal`은 유한하고 정확한 정수임을 확인해 원화 문자열로 정규화한다. 실제 소수는 거부하고 반올림을 피한다. 40자 상한은 부호와 소수점을 포함한 구현 선택이다. T04·T09에서 DB 정밀도와 계산 결과 자릿수를 정할 때 다시 대조하고, 서버 Decimal의 지수로부터 계산한 출력 길이를 문자열 할당 전에 점검한다.

## 직접 검증과 범위

- `git fetch origin` 후 PR #3 브랜치와 claude-2 worktree HEAD가 `6e0bf16`임을 확인했다. `git diff --check 347b893...6e0bf16` 종료 0. 설치된 가상환경에서 Ruff lint·format check 통과, Pyright 오류 0. 기본 pytest 108 통과·실DB 1 건너뜀. 공유 로컬 DB를 명시한 첫 전체 실행은 readiness 연결 타임아웃 1건, 108 통과였다. 컨테이너 healthy 상태를 읽고 재실행한 결과 health 7 통과·전체 109 통과였다. 첫 타임아웃의 원인은 확인하지 못했다.
- 기본 404·405·422 및 미처리 500의 JSON 형태, 405의 `Allow`, readiness 503의 전용 스키마·`no-store`, 실패 응답의 DSN 미포함을 확인했다. readiness는 psycopg 오류의 클래스 이름만 기록한다. 요청 ID는 1~64자 ASCII 허용 목록에 대한 `fullmatch`로 줄바꿈 제어문자를 걸러낸다. 수용된 ID는 호출자가 지정할 수 있어 로그 상관관계용으로만 사용해야 한다. pagination은 기본값 20, limit 1·100 수용, 0·101·소수 거부, 커서 512자 수용·513자 거부를 확인했다. 커서 해석과 정렬은 목록 기능 태스크의 범위다.
- 금액을 API에서 문자열로 통일한 사용자 결정과 일치한다. 40자 경계, ASCII 숫자만 허용하는 패턴, 잘못된 입력의 422, Decimal 왕복과 지수 없는 출력은 기존 테스트 및 추가 확인에서 통과했다. 서버에서 Decimal만 허용하는 규칙은 실수로 float를 전달하는 경로를 막으며, DB 정수는 모델 생성 경계에서 Decimal로 변환해야 한다. 앞자리 0 정규화와 소수 자릿수 보존은 수치 정확성을 유지한다. 운영 앱 OpenAPI의 경로는 `/health/live`, `/health/ready` 두 개이고 테스트용 `POST /_test/money`는 운영 앱 팩토리에서 404였다.
- 계약서 7절의 T03 오류·상태·pagination 기본 틀과 T10 타입 생성·drift·timeout·idempotency 이관은 PLAN 3.2절과 맞는다. 금액의 소수 자릿수는 T09 범위다. 공유 DB는 읽기 전용으로 사용했고 초기화·중지하지 않았다. 원격 Supabase 접속, Windows 실행, 배포 환경 검증은 수행하지 않았다.

## 재리뷰 1

**지적 있음. 반영 보류 유지.** `6e0bf16..1793b2a56eae3112c201485e0ae3391ce08fd54b`에서 기존 5건과 수정으로 생긴 회귀를 검토했다. CORS와 실DB 테스트의 조용한 건너뜀은 해소됐다. 5xx 내부값 차단, readiness 자원 정리, 원화 정규화 경계는 추가 수정이 필요하다.

### S1 · 5xx의 Retry-After와 형식이 맞는 오류 코드가 내부값을 통과시킨다

- 위치는 `apps/api/app/core/errors.py:146`~169, `docs/api/contract.md:60`이다. 명시적 5xx의 예외 메시지와 상세 정보, 미처리 500의 예외 메시지·스택 재발생은 기존 회귀 테스트로 차단됨을 확인했다.
- 메모리 내 테스트 앱에서 HTTP 503의 `Retry-After`에 더미 내부값을 넣으니 응답 헤더로 전달됐다. 같은 더미 값을 대문자·숫자·밑줄 형식의 `AppError(503, code=...)`로 넣으니 JSON `error.code`와 애플리케이션 로그에 남았다. 기존 테스트는 정상 `Retry-After: 5`와 정규식에 맞지 않는 코드만 확인한다. 실제 운영 값이나 운영 경로 노출은 확인하지 않았다.
- **해제 조건**. 5xx 코드와 로그에 등록된 공개 코드만 쓰고 미등록 값은 상태별 기본 코드로 대체한다. `Retry-After`가 필요한 경우 유효한 지연 시간 또는 검증한 HTTP 날짜만 전달한다. 두 경로의 더미 내부값 차단, 정상 공개 코드 및 정상 헤더 유지, 기존 500 회귀 테스트를 재검증한다.

### S2 · readiness 제한 후에도 멈춘 연결이 확인 슬롯을 계속 점유한다

- 위치는 `apps/api/app/db/health.py:36`~51, 60~81과 `tests/test_health.py:17`~23이다. 기존 테스트의 로컬 가짜 PostgreSQL을 재사용했다. 첫 호출은 **3.01초**에 unavailable로 끝났다. 추가 호출 12건 동안 클라이언트 연결과 확인 스레드는 각각 1개였고, **7.01초**에도 살아 있었다. 테스트에서 상대 소켓을 닫자 정리됐다. 기존 테스트도 teardown에서 상대 소켓을 닫는다. TCP가 살아 있고 PostgreSQL 응답만 멈춘 경우 keepalive와 서버 statement 제한은 클라이언트 자원 정리 기한을 보장하지 않는다. 확인 슬롯이 풀릴 때까지 해당 프로세스에서 모든 후속 readiness 확인은 503이다. [libpq keepalive 옵션](https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-PARAMKEYWORDS) · [PostgreSQL statement_timeout](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-STATEMENT-TIMEOUT)
- 같은 슬롯에서 스레드 시작 실패도 확인했다. `Thread.start()`에 일회성 `RuntimeError`를 주입하니 호출이 예외로 끝났고 잠금이 남아 이후 호출은 계속 unavailable이었다. 잠금 해제가 스레드 안에만 있다.
- 클라이언트 기한에 소켓과 작업을 정리하고 다음 요청이 새 확인으로 복구할 수 있게 한다. 스레드를 유지한다면 시작 실패에서도 잠금을 회수해 안전한 503을 반환한다. 상대가 소켓을 닫지 않은 조건에서 자원 회수 및 다음 성공을 검증한다.

### S3 · 원화 길이 검사가 정규화 전 표현에 적용된다

- 위치는 `apps/api/app/core/money.py:39`~55, 71~80이다. `Decimal("1290.00")`의 정규화, 실제 소수 및 JSON `"1290.00"` 거부는 확인했다. 40자리 정수 Decimal은 허용되지만 같은 값에 `.0`을 붙인 Decimal은 정규화 전 42자로 계산되어 거절됐다. `Decimal("0E+100")`도 고정 소수 문자열이 `"0"`인데 길이를 101로 계산해 거절됐다.
- 서버 Won은 유한성과 정수 여부를 먼저 확인한 뒤 정규화된 고정 소수 출력 길이로 제한한다. 양의 지수를 가진 0의 실제 출력 길이를 반영한다. JSON 입력의 40자 제한과 큰 지수의 문자열 할당 방지는 유지한다.

### 해소 확인과 실행 범위

- **CORS 해소**. 허용 출처의 미처리 500에 CORS와 요청 ID 헤더가 붙고, 허용되지 않은 출처에는 CORS 헤더가 없음을 재실행했다. 허용·거절 preflight 모두 요청 ID가 붙으며 preflight 본문 예외가 계약에 명시됐다.
- **실DB 테스트 해소**. 변수를 빼면 테스트 1건이 건너뛰어지고, 닫힌 로컬 포트를 지정하면 해당 테스트가 실패해 종료 코드 1을 반환했다. 출력에는 더미 DSN 및 비밀번호가 없었다. 공유 로컬 DB를 지정한 전체 실행은 **132 통과**였다.
- Ruff lint·format 통과, Pyright 오류 0, 기본 pytest **131 통과·1 건너뜀**, 변경 구간 `git diff --check` 종료 0. 추가 경계는 메모리 내 ASGI 앱과 루프백 DB에서만 확인했다. 독립 검증에서 Uvicorn 서버 로그를 다시 수집하지 않았다. 공유 DB 초기화·중지 및 원격 Supabase 접속은 수행하지 않았다.

## 재리뷰 2

**지적 있음. 반영 보류 유지.** 기준은 `1793b2a..2c7ac14efe1662cd09b5421454013577b20885a2`다. 기존 **5xx 내부값 노출 S1은 해소**됐다. readiness의 새 소켓 종료 코드에서 다른 연결을 끊을 수 있는 S1 회귀를 확인했다. 이번 검토는 WORKFLOW에 따른 두 번째 재리뷰다.

### S1 · DB 연결 오류와 기한 처리가 겹치면 별개 소켓을 끊을 수 있다

- 위치는 `apps/api/app/db/health.py:41`~53, 73~84, 106~115다. 잠금은 Python의 `detach()`와 명시적 `conn.close()`를 동기화한다. libpq는 쿼리 응답을 읽는 중 EOF 또는 연결 오류가 나면 자체적으로 소켓을 닫는다. 기한 처리 스레드가 `conn.pgconn.socket`의 번호를 읽은 뒤 `os.dup()` 실행 전에 그 번호가 다른 소켓에 재할당되면, 새 소켓의 복제본에 `SHUT_RDWR`가 적용된다. [PostgreSQL 18 libpq의 읽기 오류 처리](https://github.com/postgres/postgres/blob/REL_18_STABLE/src/interfaces/libpq/fe-misc.c#L825-L845) · [libpq 소켓 종료](https://github.com/postgres/postgres/blob/REL_18_STABLE/src/interfaces/libpq/fe-connect.c#L527-L540)
- macOS에서 설치된 실제 psycopg/libpq와 테스트용 로컬 PostgreSQL 서버로 순서를 고정했다. 쿼리를 받은 뒤 타임아웃 스레드가 DB 소켓 번호를 읽은 시점에 서버 연결을 닫았다. psycopg에서 `OperationalError`가 발생했고, Python `detach()`가 잠금을 기다리는 동안 원래 번호가 이미 `EBADF`인 것을 확인했다. 그 번호를 별개의 로컬 소켓에 할당한 뒤 원래 타임아웃 처리를 계속하니 별개 소켓의 상대에서 EOF를 받았다. 실제 배포 장애를 확인한 것은 아니며, 같은 프로세스의 다른 DB·HTTP 연결이 해당 번호를 재사용하는 경우 영향이 생길 수 있다.
- **보류 해제 조건.** 작업 스레드가 연결을 단독으로 보유하는 구간에서 정리용 소켓을 한 번 확보하고, 타임아웃에는 소유한 소켓만 사용하거나 동일 소유자가 기한과 연결 종료를 처리한다. 기한에 전송이 멈춘 경우 슬롯을 회수하고, DB EOF와 기한이 겹쳐도 독립 연결은 살아 있으며, 후속 readiness가 성공하는지를 검증한다.

### S2 · Windows 소켓 정리가 POSIX 파일 디스크립터에 의존한다

- 위치는 `apps/api/app/db/health.py:44`~47이다. Python 문서에 따르면 Windows 소켓 번호는 POSIX 방식의 파일 디스크립터로 사용할 수 없다. `os.dup()` 기반 정리는 Windows에서 이식 가능한 경로가 아니며, 정리 실패를 삼키면 DB가 응답하지 않을 때 기존 슬롯 점유 문제가 남을 수 있다. Windows는 정적 판단이며 실행은 확인하지 않았다. macOS에서 재현된 S1 경합은 POSIX에서도 성립하므로 Render 배포 후보에서도 해소가 필요하다. Render 컨테이너 자체는 확인하지 않았다. [Python 3.13 소켓 문서](https://docs.python.org/3.13/library/socket.html#socket.socket.fileno)
- 해당 플랫폼에서 지원되는 소켓 소유권·복제 방식을 사용하고 Windows와 Linux에서 상대가 연결을 열어 둔 채 응답을 멈추는 테스트 및 다음 확인의 성공을 검증한다. 이 S2 단독으로 반영 보류를 선언하지 않는다.

### 해소 확인과 직접 실행

- 5xx의 미등록 코드가 기본 코드로 대체되고 로그에 원문이 남지 않으며, 비정상 `Retry-After`는 제거되고 정상 초·날짜 값은 유지되는 회귀가 통과했다. 기존 5xx 응답·로그 및 CORS 회귀도 통과했다.
- 40자리 정수의 서버 Decimal에 붙은 `.0`, 양의 지수 0, 음수 0은 기대 문자열로 정규화됐다. 실제 소수, 40자 초과 출력, 지수 기반의 큰 값 거부와 JSON 문자열 기존 경계도 통과했다.
- 평상시 readiness 타임아웃에서 가짜 DB가 소켓을 열어 둬도 macOS에서 연결·스레드가 정리됐고, 스레드 시작 실패 이후 새 작업이 가능했다. 이 조건은 DB 자체 EOF와 기한 처리 경합을 포함하지 않는다.
- Ruff lint·format 통과, Pyright 오류 0, 기본 pytest **158 통과·1 건너뜀**, 공유 로컬 DB 포함 pytest **159 통과**, `git diff --check 1793b2a..2c7ac14` 종료 0. 지정 worktree의 제품 파일을 수정하지 않았고 공유 DB 초기화·중지 및 원격 접속은 수행하지 않았다.

## 재리뷰 3 (사용자 예외)

**통과. 반영 보류 해제.** claude-main이 전달한 2026-12-10 사용자 예외 승인에 따라 `2c7ac14..d8d27149016e050416358fdedee887a51842f9d8`의 readiness 단순화를 검토했다.

- **재리뷰 2 S1·S2 해소.** `apps/api/app/db/health.py:41`~97에서 DB 접속·쿼리·연결 종료는 작업 스레드와 psycopg 연결 컨텍스트가 맡는다. 호출자가 소켓 번호를 읽거나 복제하거나 종료하는 코드가 없어졌다. libpq가 닫은 번호를 타임아웃 경로가 재사용해 별개 연결을 끊는 경합과 `os.dup()`의 Windows 비이식 경로가 모두 제거됐다. 별개 소켓의 양방향 통신 회귀 테스트도 통과했다.
- **응답·복구 직접 확인.** 로컬 가짜 PostgreSQL에서 실제 기본 예산으로 첫 `/health/ready`가 3.016초에 503을 반환했다. 추가 5회는 합계 0.010초였고 다섯 응답 모두 503, `checks.database=unavailable`, `Cache-Control: no-store`, `X-Request-ID`를 유지했다. 같은 동안 DB 연결과 확인 스레드는 각각 1개였고 `/health/live`는 200이었다. 가짜 DB가 연결을 닫은 뒤 슬롯이 풀렸고 별개 소켓 통신이 유지됐으며, 다음 공유 로컬 DB readiness는 200이었다. 작업 스레드 시작 실패 후 슬롯이 회수되는 기존 테스트도 통과했다.
- **사용자 수용 범위.** `docs/api/contract.md:135`~143, 153에서 호출자 대기와 실제 작업 종료를 구분한다. TCP가 살아 있고 PostgreSQL만 응답하지 않으면 프로세스당 확인 한 건이 연결 종료를 기다리며 그동안 readiness는 503이다. 강제 정리 기한은 T10에서 재검토한다. 문서와 관찰이 전달된 사용자 결정과 일치한다. Windows·Render에서 TCP 옵션을 직접 실행하지 않았다.
- **회귀.** `git diff --check`와 Ruff lint·format, Pyright 통과. 기본 pytest **159 통과·1 건너뜀**, 공유 로컬 DB 포함 **160 통과**. 변경되지 않은 5xx 내부값 차단·CORS·금액 회귀도 통과했다. 제품 파일 수정, 공유 DB 초기화·중지, 원격 Supabase 접속은 수행하지 않았다.
