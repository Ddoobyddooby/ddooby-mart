"""평가 폴더: 위치 검사·권한·원자적 쓰기·잠금 (T20).

평가 사진·정답·응답 원문은 Git 밖 로컬 폴더에만 둔다(SPEC 6절 "AI 평가용 사본"). 그래서
- 폴더나 그 상위에 `.git`이 있으면(Git 작업 폴더 안) 거부한다
- 폴더는 0700, 파일은 0600으로 만든다(POSIX. Windows는 모드를 무시한다)
- 한 폴더에서 동시에 한 명령만 쓴다(`.lock` 파일 잠금, 잡혀 있으면 기다리지 않고 실패)

폴더 구조:
    cases/<case_id>/case.json      사례 정보(유형·권리·이미지 sha256)
    cases/<case_id>/image-N.jpg    AI로 보내는 것과 같은 사본(load_ai_inputs 결과 그대로)
    cases/<case_id>/truth.json     정답(사용자가 채운다)
    runs/<model>/<case_id>.json    응답 원문·사용량·비용·지연
    ledger.jsonl                   비용 장부(추가만)
    scores/summary.md · details.json  채점 결과
"""

import json
import os
import re
import secrets
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

DEFAULT_DIR = Path("~/ddooby-mart-eval")
CASE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
DIR_MODE = 0o700
FILE_MODE = 0o600


class EvalError(Exception):
    """사용자에게 보여 줄 실패. 상품명·가격·키 같은 원문을 담지 않는다(숫자·사례 ID만)."""


def valid_case_id(value: str) -> str:
    if not CASE_ID.fullmatch(value):
        raise EvalError(f"사례 ID는 소문자·숫자·하이픈 63자 이하: {value!r}")
    return value


def valid_model(value: str) -> str:
    if not MODEL_NAME.fullmatch(value):
        raise EvalError("모델 이름 형식이 아니다")
    return value


def inside_git(path: Path) -> bool:
    return any((p / ".git").exists() for p in (path, *path.parents))


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def open(cls, directory: Path | None = None) -> "Workspace":
        root = (directory or DEFAULT_DIR).expanduser().resolve()
        if inside_git(root):
            raise EvalError(f"Git 작업 폴더 안에는 평가 폴더를 둘 수 없다: {root}")
        if root.exists():
            if not root.is_dir():
                raise EvalError(f"폴더가 아니다: {root}")
            # 이미 있는 폴더의 권한은 조용히 바꾸지 않는다(예: --dir ~). 열려 있으면 거부
            if os.name == "posix" and root.stat().st_mode & 0o077:
                raise EvalError(
                    f"평가 폴더가 그룹·다른 사용자에게 열려 있다: {root}\n"
                    f"  본인 전용 폴더라면 `chmod 700 {root}` 뒤 다시 실행한다."
                    " 홈 폴더처럼 다른 용도의 폴더라면 새 하위 폴더를 --dir로 준다"
                )
        else:
            make_dir(root)
        return cls(root)

    def case_dir(self, case_id: str) -> Path:
        return self.root / "cases" / valid_case_id(case_id)

    def case_ids(self) -> list[str]:
        cases = self.root / "cases"
        if not cases.is_dir():
            return []
        return sorted(p.name for p in cases.iterdir() if p.is_dir() and CASE_ID.fullmatch(p.name))

    def run_path(self, model: str, case_id: str) -> Path:
        return self.root / "runs" / valid_model(model) / f"{valid_case_id(case_id)}.json"

    def run_models(self) -> list[str]:
        runs = self.root / "runs"
        if not runs.is_dir():
            return []
        return sorted(p.name for p in runs.iterdir() if p.is_dir() and MODEL_NAME.fullmatch(p.name))

    @property
    def ledger_path(self) -> Path:
        return self.root / "ledger.jsonl"

    @contextmanager
    def locked(self) -> Generator[None]:
        """이 폴더의 배타 잠금. 다른 실행이 잡고 있으면 바로 실패한다."""
        path = self.root / ".lock"
        fd = os.open(path, os.O_RDWR | os.O_CREAT, FILE_MODE)
        try:
            try:
                _lock(fd)
            except OSError:
                raise EvalError("다른 평가 명령이 이 폴더를 쓰는 중이다") from None
            yield
        finally:
            os.close(fd)  # 닫으면 잠금도 풀린다


def _lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def make_dir(path: Path) -> None:
    """없는 폴더만 만든다(없는 상위 폴더 포함, 모두 0700).

    이미 있는 폴더의 권한은 건드리지 않는다."""
    missing = [p for p in (path, *path.parents) if not p.exists()]
    for folder in reversed(missing):
        folder.mkdir(mode=DIR_MODE, exist_ok=True)
        os.chmod(folder, DIR_MODE)  # umask와 무관하게 좁힌다


def fsync_dir(path: Path) -> None:
    if os.name != "posix":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new(path: Path, data: bytes) -> None:
    """새 파일만(있으면 FileExistsError). 0600, 내용을 디스크까지 내린다."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(path, FILE_MODE)


def write_replace(path: Path, data: bytes) -> None:
    """임시 파일에 쓰고 바꿔 넣는다(중간에 끊겨도 반쯤 쓴 파일이 남지 않는다). 0600."""
    make_dir(path.parent)
    temp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    write_new(temp, data)
    os.replace(temp, path)
    fsync_dir(path.parent)


def dump_json(value: Any) -> bytes:
    """결정적 JSON(키 정렬, 원문 한글 그대로, 끝 줄바꿈)."""
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
