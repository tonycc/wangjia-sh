from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.models import IdentityAuditEvent


class IdentityAuditService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def record_event(
        self,
        *,
        subject_scope: SubjectScope,
        identity_user_id: str | None,
        client_id: str,
        client_type: str,
        action: str,
        result: str,
        trace_id: str,
        tenant_id: str | None = None,
        membership_id: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        payload_diff: dict[str, Any] | None = None,
        error_code: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> IdentityAuditEvent:
        if subject_scope == SubjectScope.CONSUMER:
            raise NotImplementedError(
                "Consumer audit events are not supported in Phase 0"
            )

        event = IdentityAuditEvent(
            id=str(uuid4()),
            subject_scope=subject_scope.value,
            identity_user_id=identity_user_id,
            client_id=client_id,
            client_type=client_type,
            tenant_id=tenant_id,
            membership_id=membership_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            payload_diff=payload_diff,
            result=result,
            error_code=error_code,
            trace_id=trace_id,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self.db_session.add(event)
        self.db_session.flush()
        return event
