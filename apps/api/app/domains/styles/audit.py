"""平台风格域审计辅助（STYLE-COVER-001，#8）。

P2-1：冲突/失败审计必须与业务请求事务解耦——业务抛 HTTPException 后
``get_db_session`` 会 rollback，若审计写在同一 session 则随之回滚，导致
409/422/502 等失败路径没有审计落库。本模块提供「独立事务」审计记录：
单独开 session 提交，不受业务事务回滚影响。

P1-4：全局模板写操作（create/update/enable/disable）的成功审计仍需与业务
修改处于同一事务（保证业务与审计原子性），该路径由 service 在请求事务内记录；
仅 conflict/failure 结果走本模块的独立事务。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService

_logger = logging.getLogger(__name__)


def record_style_audit_isolated(
    session_factory: sessionmaker[Session],
    *,
    action: str,
    result: str,
    target_id: str,
    identity_user_id: str | None,
    client_id: str,
    client_type: str,
    trace_id: str,
    payload_diff: dict[str, Any] | None = None,
    error_code: str | None = None,
) -> None:
    """在独立事务中记录平台风格审计事件（失败/冲突路径不被业务回滚）。

    独立 session 提交后关闭；任何异常仅记录日志，不影响主流程响应。
    """
    try:
        session = session_factory()
        try:
            IdentityAuditService(session).record_event(
                subject_scope=SubjectScope.PLATFORM,
                identity_user_id=identity_user_id,
                client_id=client_id,
                client_type=client_type,
                action=action,
                target_type="style_template",
                target_id=target_id,
                payload_diff=payload_diff,
                result=result,
                error_code=error_code,
                trace_id=trace_id,
            )
            session.commit()
        finally:
            session.close()
    except Exception:  # 审计失败不阻断业务响应
        _logger.warning(
            "isolated style audit failed action=%s target=%s", action, target_id,
            exc_info=True,
        )
