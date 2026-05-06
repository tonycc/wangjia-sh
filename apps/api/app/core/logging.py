import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)
logger = logging.getLogger("app.observability")


def new_trace_id() -> str:
    return str(uuid4())


def bind_trace_id(trace_id: str) -> Token[str | None]:
    return trace_id_var.set(trace_id)


def reset_trace_id(token: Token[str | None]) -> None:
    trace_id_var.reset(token)


def get_current_trace_id() -> str | None:
    return trace_id_var.get()


@contextmanager
def trace_context(trace_id: str) -> Iterator[None]:
    token = bind_trace_id(trace_id)
    try:
        yield
    finally:
        reset_trace_id(token)


def log_event(
    event: str,
    *,
    render_job_id: str | None = None,
    user_id: str | None = None,
    duration_ms: int | None = None,
    error_code: str | None = None,
    **fields: Any,
) -> None:
    payload = {
        "duration_ms": duration_ms,
        "error_code": error_code,
        "event": event,
        "render_job_id": render_job_id,
        "timestamp": datetime.now(UTC).isoformat(),
        "trace_id": get_current_trace_id(),
        "user_id": user_id,
        **fields,
    }
    logger.info(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
