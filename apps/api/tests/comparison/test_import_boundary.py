"""순수 비교 모듈은 DB·FastAPI를 import하지 않는다(T09 구현 지침)."""

import subprocess
import sys

PURE = [
    "app.modules.comparison",
    "app.modules.comparison.model",
    "app.modules.comparison.units",
    "app.modules.comparison.engine",
    "app.modules.comparison.price_check",
    "app.modules.comparison.output",
]
FORBIDDEN = ("psycopg", "fastapi", "pydantic", "starlette", "app.db", "app.core")


def test_comparison_import_boundary() -> None:
    code = (
        "import sys\n"
        + "".join(f"import {m}\n" for m in PURE)
        + f"bad = sorted(m for m in sys.modules if m.split('.')[0] in {FORBIDDEN!r}"
        + f" or m.startswith({FORBIDDEN[4:]!r}))\n"
        + "print(','.join(bad))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == ""
