"""요청한 관리자의 `admin_users.id` (T08: 출처·가격의 created_by, 철회의 revoked_by).

인증(require_admin)은 Auth 사용자 id만 준다. 기록에는 관리자 매핑 행 id를 남기므로
요청 트랜잭션 안에서 다시 찾는다. 인증 뒤 그 사이에 비활성화되었으면 403(기록을 남기지 않는다).
"""

import uuid
from typing import Annotated

from fastapi import Depends

from app.core.errors import DEFAULT_MESSAGES, AppError
from app.db.connection import Conn
from app.modules.admin.dependencies import require_admin
from app.modules.admin.repository import AdminUser


def admin_id(conn: Conn, admin: AdminUser) -> uuid.UUID:
    row = conn.execute(
        "select id from app.admin_users where user_id = %s and active", (admin.user_id,)
    ).fetchone()
    if row is None:
        raise AppError(403, "FORBIDDEN", DEFAULT_MESSAGES[403])
    found = row["id"]
    assert isinstance(found, uuid.UUID)
    return found


CurrentAdmin = Annotated[AdminUser, Depends(require_admin)]
