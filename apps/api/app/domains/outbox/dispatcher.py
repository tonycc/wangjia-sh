from collections.abc import Callable
from datetime import datetime, timedelta
from math import pow

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.domains.outbox.models import OutboxEvent

LOCK_TIMEOUT_SECONDS = 300
BACKOFF_BASE_SECONDS = 60
BACKOFF_MAX_SECONDS = 3600

HANDLERS: dict[str, Callable[[dict], None]] = {}


def register(event_type: str, handler: Callable[[dict], None]) -> None:
    HANDLERS[event_type] = handler


def dispatch_pending(
    db_session: Session,
    now: datetime,
    *,
    batch_size: int = 50,
    max_attempts: int = 10,
) -> int:
    registered_types = list(HANDLERS.keys())
    if not registered_types:
        return 0

    events = db_session.scalars(
        select(OutboxEvent)
        .where(
            OutboxEvent.status == "pending",
            OutboxEvent.event_type.in_(registered_types),
            (OutboxEvent.next_attempt_at.is_(None)) | (OutboxEvent.next_attempt_at <= now),
        )
        .limit(batch_size)
    ).all()

    dispatched = 0
    for event in events:
        lock_cutoff = now - timedelta(seconds=LOCK_TIMEOUT_SECONDS)
        result = db_session.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event.id,
                (OutboxEvent.locked_at.is_(None)) | (OutboxEvent.locked_at < lock_cutoff),
            )
            .values(locked_at=now)
        )
        db_session.commit()
        if result.rowcount == 0:
            continue

        handler = HANDLERS.get(event.event_type)
        if handler is None:
            continue

        try:
            handler(event.payload)
            event.status = "published"
            event.published_at = now
            event.locked_at = None
            db_session.commit()
            dispatched += 1
        except Exception as exc:
            db_session.rollback()
            db_session.refresh(event)
            event.attempt_count += 1
            event.last_error = str(exc)[:500]
            backoff = min(
                BACKOFF_BASE_SECONDS * int(pow(2, event.attempt_count - 1)),
                BACKOFF_MAX_SECONDS,
            )
            event.next_attempt_at = now + timedelta(seconds=backoff)
            event.locked_at = None

            if event.attempt_count >= max_attempts:
                event.status = "failed"
                event.failed_at = now
                log_event(
                    "outbox.event.max_attempts_reached",
                    event_id=event.id,
                    event_type=event.event_type,
                    aggregate_id=event.aggregate_id,
                )

            db_session.commit()

    return dispatched
