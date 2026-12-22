"""추출 평가 도구 (T20). 사용법은 docs/DEVELOPMENT.md "추출 평가" 절.

    pnpm eval:extraction export --collection-id <uuid> --case-id r01 --rights own_receipt
    pnpm eval:extraction check
    pnpm eval:extraction run --model <모델> [--case-id r01 ...] [--real]
    pnpm eval:extraction score

평가 폴더는 `--dir`(기본 ~/ddooby-mart-eval). Git 작업 폴더 안이면 거부한다.
- `--real`은 기본 폴더에서만 받는다(폴더를 바꿔 장부 이력을 새로 시작하지 않게)
- `AI_PROVIDER=openai`이면 `--real`을 거부한다(앱 실호출과 같은 키·월 예산을 동시에 쓰지 않게)
- 옵션 축약(`--r` 등)은 받지 않는다
출력에는 숫자와 사례 ID만 쓴다(상품명·가격 원문·키·연결 문자열은 쓰지 않는다).
"""

import argparse
import sys
import uuid
from collections.abc import Sequence
from pathlib import Path

import psycopg
from psycopg.rows import DictRow, dict_row

from app.core.config import get_settings
from app.evaluation import cases, runner, scoring
from app.evaluation.workspace import EvalError, Workspace, valid_case_id
from app.modules.collection.ai_input import AiInputBlocked
from app.modules.collection.storage import StorageUnavailable, get_storage
from app.modules.extraction.provider import DocumentExtractor, OpenAIExtractor


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eval:extraction", description="AI 추출 평가(T20)", allow_abbrev=False
    )
    parser.add_argument("--dir", type=Path, default=None, help="평가 폴더(기본 ~/ddooby-mart-eval)")
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser(
        "export", allow_abbrev=False, help="검수 대기 수집을 평가 사례로 내보낸다"
    )
    export.add_argument("--collection-id", type=uuid.UUID, required=True)
    export.add_argument("--case-id", type=valid_case_id, required=True)
    export.add_argument("--rights", choices=cases.RIGHTS, required=True)
    check = sub.add_parser("check", allow_abbrev=False, help="정답 형식·완성 여부를 검사한다")
    check.add_argument("--case-id", type=valid_case_id, action="append", default=[])
    run = sub.add_parser(
        "run", allow_abbrev=False, help="모델로 사례를 보낸다(--real 없으면 계산만)"
    )
    run.add_argument("--model", required=True)
    run.add_argument("--case-id", type=valid_case_id, action="append", default=[])
    run.add_argument("--real", action="store_true", help="실제로 보낸다(없으면 외부 호출 0회)")
    sub.add_parser("score", allow_abbrev=False, help="저장된 결과를 채점한다(외부 호출 없음)")
    return parser


def _export(workspace: Workspace, args: argparse.Namespace) -> None:
    settings = get_settings()
    if settings.database_url is None:
        raise EvalError("DATABASE_URL이 없다")
    storage = get_storage(settings)
    with (
        workspace.locked(),
        psycopg.Connection[DictRow].connect(
            settings.database_url.get_secret_value(), autocommit=True, row_factory=dict_row
        ) as conn,
    ):
        info = cases.export(workspace, conn, storage, args.collection_id, args.case_id, args.rights)
    print(f"내보냄 {info.case_id}: {info.collection_type} 이미지 1장")
    print(f"정답 틀: {workspace.case_dir(info.case_id) / 'truth.json'}")


def _check(workspace: Workspace, args: argparse.Namespace) -> int:
    ids = args.case_id or workspace.case_ids()
    if not ids:
        raise EvalError("사례가 없다")
    with workspace.locked():
        passed, errors = cases.check(workspace, ids)
    print(f"통과 {len(passed)}/{len(ids)}: {' '.join(passed) or '-'}")
    for line in errors:
        print(f"오류 {line}")
    return 0 if not errors else 1


def _extractor() -> DocumentExtractor:
    """`--real`일 때만 부른다. AI_PROVIDER 값은 보지 않는다(앱의 mock 설정을 바꿀 필요 없음)."""
    key = get_settings().openai_api_key
    if key is None or not key.get_secret_value():
        raise EvalError("OPENAI_API_KEY가 없다")
    return OpenAIExtractor(key.get_secret_value())


def _real_allowed(args: argparse.Namespace) -> None:
    """`--real` 전 확인(키를 읽기 전, 폴더를 열기 전)."""
    if args.dir is not None:
        raise EvalError(
            "--real은 기본 평가 폴더(~/ddooby-mart-eval)에서만 쓴다(--dir과 함께 쓰지 않는다)."
            " PC를 옮길 때는 장부를 포함한 폴더 전체를 옮긴다"
        )
    if get_settings().ai_provider == "openai":
        raise EvalError(
            "AI_PROVIDER=openai에서는 --real을 쓰지 않는다(앱 실호출과 평가를 동시에 하지 않는다)"
        )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "run" and args.real:
            _real_allowed(args)
        workspace = Workspace.open(args.dir)
        print(f"평가 폴더: {workspace.root}")
        if args.command == "export":
            _export(workspace, args)
        elif args.command == "check":
            return _check(workspace, args)
        elif args.command == "run":
            report = runner.run(workspace, args.model, args.case_id, args.real, _extractor)
            print("\n".join(report.lines()))
        else:
            print(scoring.score_and_write(workspace).summary, end="")
            print(f"상세(원문 포함): {workspace.root / 'scores' / 'details.json'}")
    except EvalError as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1
    except AiInputBlocked as exc:
        print(f"실패: AI 전송 관문 차단({exc.reason})", file=sys.stderr)
        return 1
    except (StorageUnavailable, psycopg.Error) as exc:
        print(f"실패: 저장소·DB 연결({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
