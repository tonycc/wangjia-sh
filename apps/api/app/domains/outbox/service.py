from uuid import uuid4

from sqlalchemy.orm import Session

from app.domains.outbox.models import OutboxEvent


class OutboxService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def write_event(
        self,
        tenant_id: str,
        event_type: str,
        aggregate_id: str,
        payload: dict,
    ) -> OutboxEvent:
        event = OutboxEvent(
            id=str(uuid4()),
            tenant_id=tenant_id,
            event_type=event_type,
            aggregate_id=aggregate_id,
            payload=payload,
        )
        self.db_session.add(event)
        self.db_session.flush()
        return event
