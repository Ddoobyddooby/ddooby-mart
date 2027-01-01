지적 있음

# PR #69 Windows 결함 수정·개발 환경 문서 독립 리뷰 (claude-review, 대행)

- 태스크: T20 평가 도구의 Windows 결함 수정 + Windows 개발 환경 문서
- 대상: `fix/windows-dev-setup` `376646f` (기준 main `3832853`). 결과 작성 시점에도 PR head가 같다
- 판정: **반영 보류 없음.** S0·S1·S2 없음, S3 2건(모두 문서). 코드·테스트 변경에는 지적이 없다
- S3 2건은 병합을 막지 않는다. 예외 승인은 필요 없다. 코드·문서를 수정하거나 커밋하지 않았다

## 지적

### 1. [S3] PowerShell로 하라고 한 절차가 PowerShell에서 안 되는 3절 명령으로 이어진다
- 위치: `docs/DEVELOPMENT.md:56` ("환경 파일과 관리자 계정은 위·3절과 같다"). 이어지는 명령은 129줄과 200줄
- 재현 조건: 2.1절 첫 문장대로 PowerShell에서 진행한다
  - 129줄 비대화형 역할 생성의 `< 파일`은 구문 오류다. PowerShell 5.1 파서로 확인: `The '<' operator is reserved for future use.` 줄 끝 `\` 이어쓰기도 PowerShell 문법이 아니다
  - 200줄의 `openssl rand -hex 32`는 이 PC의 PowerShell PATH에 `openssl`이 없어 실행되지 않는다
  - 4번 항목은 `DATABASE_URL`에 먼저 필요한 API 로그인 역할을 언급하지 않는다(위 31줄과 HANDOFF 4번에는 있다)
- 영향: "다음 Windows PC에서 문서만 보고 준비할 수 있다"는 수용 기준에서 막히는 지점이다. 대화형 방법(`docker exec -it ...`, `\password`)이 3절에 있어 우회할 수 있으므로 S3로 본다
- 제안: 4번에 API 로그인 역할을 넣고, PowerShell에서는 3절의 대화형 방법을 쓰거나 129·200줄을 Git Bash에서 실행한다고 적는다. 실제로 쓴 방법을 적는 것이 가장 정확하다

### 2. [S3] Git Bash에서 `pnpm`이 실패한다는 설명이 재현되지 않는다
- 위치: `docs/DEVELOPMENT.md:60`
- 재현 조건: 같은 PC에서 2.1절 방식으로 설치된 `%APPDATA%\npm\pnpm`을 Git Bash로 실행했다. Claude Code의 Bash, `bash.exe -lc`, `bash.exe -c` 모두 `12.28.0`을 정상 출력했다
- 영향: 일반적인 제약처럼 읽히지만 특정 호출 조건에서만 생긴 것으로 보인다. 그 조건은 확인하지 못했다. `pnpm.cmd`를 쓰라는 권고 자체는 해가 없다
- 제안: 실패한 조건(셸, 호출 방식)을 적거나, "실패하면 `pnpm.cmd`를 쓴다"로 낮춘다

## 중점별 확인

1. **`O_BINARY` 누락**: 없음
   - `apps/api`의 `os.open`은 4곳이고 모두 `workspace.py`에 있다. 161(잠금)·226(새 파일)·250(추가)줄에 적용됐다. 202줄 `fsync_dir`은 POSIX 전용이고 폴더를 열어 fsync만 하므로 필요 없다
   - `write_replace`는 `write_new`를 거친다
   - `app`에는 인코딩 없는 `read_text`·`write_text`나 내장 `open`이 없다
2. **macOS·Linux 동작과 보호**: 그대로다
   - `O_BINARY`가 없는 플랫폼에서는 `getattr`가 0을 주므로 플래그 값이 같다. `O_NOFOLLOW`, `O_EXCL`, `FILE_MODE`, `chmod`, 링크 검사는 바뀌지 않았다
   - Linux CI `api-db`: 3,320개 통과, 건너뜀 0. Windows에서 건너뛰는 POSIX 권한·심볼릭 링크 8개도 여기서 실행됐다
   - macOS에서는 실행하지 않았다(코드 읽기 기준)
3. **회귀 테스트**: 결함을 잡는다. 수정 지점별 사본에 결함을 넣어 이 PC에서 확인했다

   | 되돌린 것 | 결과 |
   |---|---|
   | `write_new`의 `_BINARY` | `test_bytes_are_written_as_is` 실패 |
   | `append_line`의 `_BINARY` | `test_bytes_are_written_as_is` 실패 |
   | `locked`의 `_BINARY` | 잡는 테스트 없음. `.lock`에는 내용을 쓰지 않아 영향 없음 |
   | 하위 프로세스의 `SYSTEMROOT` | `test_export_openapi.py` 7개 실패 |

   - 한계: CI는 모두 `ubuntu-latest`라 이 결함이 다시 생겨도 CI는 잡지 못한다. Windows에서 테스트를 돌려야 드러난다
4. **문서**
   - winget 확인: `OpenJS.NodeJS.24`는 24.22.3, `OpenJS.NodeJS.LTS`는 26.15.1이라 설명이 맞다. uv·WSL·Docker Desktop ID가 있고 WSL의 `wix` 설치본(MSI)도 있다
   - `supabase_vector` 재시작은 로그로 확인했다. Docker 2375 포트 연결 거부이며 설명과 맞다
   - diff에서 비밀값·개인 경로·이메일을 찾지 못했다. 커밋 3개의 작성자·커미터는 모두 noreply 주소다
   - 설치·재부팅 절차는 다시 실행하지 않았다

## 실행한 검증 (Windows 11, `376646f` detached worktree)

- `pytest` 전체, DB 변수 없음: 1,209개 통과, 2,111개 건너뜀(대부분 DB·Storage 변수 없음), 실패 0
- `ruff check`, `ruff format --check`, `pyright`: 통과, 오류 0
- CI 5개(web, api-static, api-db, contract, e2e) 성공을 GitHub에서 확인

## 미확인 범위

- 수정 후 Windows에서의 DB 포함 테스트. `test_evaluation_export.py`도 이번 리뷰에서는 건너뛰었다. PR 본문의 통과 기록과 Linux CI 결과만 있다
- Windows `pnpm test:e2e`

## 재리뷰 1

**통과** (문서 재확인, 반영 보류 없음)

- 대상: `376646f..a6db31f`. 바뀐 파일은 `docs/DEVELOPMENT.md` 2.1절과 이 리뷰 결과 파일뿐이다. 코드·테스트 변경은 없다
- 지적 1: **해결.** 역할 → 환경 파일 → 관리자 순서가 맞고, 참조한 3절의 두 제목이 실제로 있다. 대화형 역할 생성 방법을 안내한다. 대체 키 명령을 PowerShell 5.1에서 실행해 64자리 16진수가 나오는 것을 확인했다(32자 이상 조건 충족)
- 지적 2: **해결.** 적힌 조건을 재현했다. Git Bash `PATH`에 `C:\...` 형식 경로를 넣으면 `Cannot find module ...corepack\dist\pnpm.js`로 실패하고, `cygpath`로 바꾸면 `12.28.0`이 나온다
- 새 지적 없음. 추가된 내용에 비밀값·개인 경로·이메일이 없고 커밋 주소는 noreply다
- 미확인: `a6db31f`의 CI 5개는 작성 시점에 진행 중이었다. 병합 전에 성공을 확인해야 한다. 역할·관리자 생성은 사용자 DB를 바꾸므로 실행하지 않았다. 1차 리뷰의 미확인 범위는 그대로다
