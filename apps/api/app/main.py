"""FastAPI 앱 진입점. 실행: `uv run uvicorn app.main:app --port 8000`

import하면 환경변수·`.env`에서 설정을 읽어 앱을 만든다. 앱 구성은 `app.factory.create_app`에 있다.
"""

from app.factory import create_app

__all__ = ["app", "create_app"]

app = create_app()
