"""5.22 장바구니 마트별 총액."""

from datetime import datetime

from app.core.errors import DEFAULT_MESSAGES, AppError
from app.db.connection import Conn
from app.modules.product.basket import BasketComparison, BasketRequest


def compare_basket(conn: Conn, body: BasketRequest, now: datetime) -> BasketComparison:
    # 계산은 다음 커밋. 가짜 합계 대신 503을 낸다
    raise AppError(503, "SERVICE_UNAVAILABLE", DEFAULT_MESSAGES[503])
