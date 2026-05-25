from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


class AdminAuditService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def record_event(
        self,
        admin_user_id: str,
        action: str,
        target_type: str,
        target_id: str,
        metadata: dict[str, Any] | None = None,
        tenant_id: str = DEFAULT_TENANT_ID,
    ) -> db_models.AdminAuditEvent:
        if self.db_session.get(db_models.AdminUser, admin_user_id) is None:
            raise ValueError(f"Unknown admin user: {admin_user_id}")

        event = db_models.AdminAuditEvent(
            id=str(uuid4()),
            tenant_id=tenant_id,
            admin_user_id=admin_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            metadata_json=metadata or {},
        )
        self.db_session.add(event)
        self.db_session.flush()
        return event
