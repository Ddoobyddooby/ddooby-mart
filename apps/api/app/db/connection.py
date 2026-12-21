"""요청 단위 DB 연결 (T06). API 실행 역할(DATABASE_URL, app_api)로 접속한다.

- 요청마다 연결 하나, 트랜잭션 하나.
  엔드포인트가 정상 종료하면 커밋, 예외면 롤백한다
- **커밋은 응답을 보내기 전에 끝난다**(`Depends(get_db, scope="function")`).
  FastAPI의 기본 yield 수명("request")은
  응답을 보낸 뒤 종료 코드를 실행해서 COMMIT 실패가 201·200으로 나갈 수
  있다(T06 리뷰 S1-1). T07·T08도 `DB`를 그대로 쓰고 다른 수명으로 Depends하지 않는다
- 연결 실패·시간 초과는 503 `DATABASE_UNAVAILABLE`.
  예외 메시지(연결 문자열 포함 가능)는 남기지 않는다
- 연결 풀은 아직 없다(T10에서 판단). 관리자 조회(modules/admin/repository.py)도 같은 방식이다
"""

import logging
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Annotated

import psycopg
from fastapi import Depends
from psycopg.rows import DictRow, dict_row

from app.core.config import Settings, get_settings
from app.core.errors import DEFAULT_MESSAGES, AppError

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 2
STATEMENT_TIMEOUT_MS = 5000

Row = DictRow
Conn = psycopg.Connection[DictRow]


def _unavailable() -> AppError:
    return AppError(503, "DATABASE_UNAVAILABLE", DEFAULT_MESSAGES[503])


def get_db(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[Conn]:
    if settings.database_url is None:
        raise _unavailable()
    try:
        conn = psycopg.Connection[DictRow].connect(
            settings.database_url.get_secret_value(),
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name="ddooby-mart-api",
            options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
            row_factory=dict_row,
        )
    except psycopg.OperationalError as exc:
        logger.warning("db_connect_failed error_type=%s", type(exc).__name__)
        raise _unavailable() from None
    try:
        with conn.transaction():
            yield conn
    except psycopg.OperationalError as exc:
        # 실행·커밋 중 연결 끊김·statement_timeout(QueryCanceled는 OperationalError 하위)
        logger.warning("db_query_failed error_type=%s", type(exc).__name__)
        raise _unavailable() from None
    finally:
        conn.close()


DB = Annotated[Conn, Depends(get_db, scope="function")]


def get_db_autocommit(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[Conn]:
    """트랜잭션을 서비스가 직접 여는 연결(T11 수집).

    Storage 호출(내려받기·디코드·삭제)은 DB 트랜잭션 밖에서 하고, DB 쓰기를 먼저 커밋한 뒤
    객체를 지우는 순서(contract 5.5.5절)가 필요해서 요청 단위 트랜잭션(`DB`)을 쓰지 않는다.
    서비스는 쓰기마다 `with conn.transaction():`으로 감싼다. 실패 처리는 `get_db`와 같다.
    """
    if settings.database_url is None:
        raise _unavailable()
    try:
        conn = psycopg.Connection[DictRow].connect(
            settings.database_url.get_secret_value(),
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name="ddooby-mart-api",
            options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
            row_factory=dict_row,
            autocommit=True,
        )
    except psycopg.OperationalError as exc:
        logger.warning("db_connect_failed error_type=%s", type(exc).__name__)
        raise _unavailable() from None
    try:
        yield conn
    except psycopg.OperationalError as exc:
        logger.warning("db_query_failed error_type=%s", type(exc).__name__)
        raise _unavailable() from None
    finally:
        conn.close()


AutocommitDB = Annotated[Conn, Depends(get_db_autocommit, scope="function")]


class Connector:
    """필요할 때마다 autocommit 연결을 여는 팩토리(T14a 추출).

    외부 AI 호출 중에는 DB 연결을 쥐지 않는다: 전이를 커밋하고 연결을 닫은 뒤 호출하고, 결과는 새
    연결로 저장한다(contract 5.8.5). 실패 처리는 `get_db_autocommit`과 같다(연결·실행 중 끊김 503).
    """

    def __init__(self, url: str) -> None:
        self._url = url

    def __repr__(self) -> str:  # 연결 문자열이 repr로 새지 않게
        return "Connector()"

    @contextmanager
    def __call__(self) -> Generator[Conn]:
        try:
            conn = psycopg.Connection[DictRow].connect(
                self._url,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                application_name="ddooby-mart-api",
                options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
                row_factory=dict_row,
                autocommit=True,
            )
        except psycopg.OperationalError as exc:
            logger.warning("db_connect_failed error_type=%s", type(exc).__name__)
            raise _unavailable() from None
        try:
            yield conn
        except psycopg.OperationalError as exc:
            logger.warning("db_query_failed error_type=%s", type(exc).__name__)
            raise _unavailable() from None
        finally:
            conn.close()


def get_connector(settings: Annotated[Settings, Depends(get_settings)]) -> Connector:
    if settings.database_url is None:
        raise _unavailable()
    return Connector(settings.database_url.get_secret_value())


ConnectorDep = Annotated[Connector, Depends(get_connector)]
