from collections.abc import Callable
from typing import Any

from redis import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal


def check_readiness(
    *,
    session_factory: Callable[[], Any] = SessionLocal,
    redis_factory: Callable[[str], Any] = Redis.from_url,
    redis_url: str | None = None,
) -> None:
    session = session_factory()
    redis_client = redis_factory(redis_url or get_settings().redis_url)
    try:
        session.execute(text("SELECT 1 FROM identity_users LIMIT 1"))
        if redis_client.ping() is not True:
            raise RuntimeError("Redis ping failed")
    finally:
        session.close()
        redis_client.close()
