import logging

from redis import Redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_BLOCKLIST_PREFIX = "token:revoked:"
_redis_client: Redis | None = None


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
    return _redis_client


def revoke_token(session_id: str, ttl_seconds: int) -> None:
    _get_redis().setex(f"{_BLOCKLIST_PREFIX}{session_id}", ttl_seconds, "1")


def is_token_revoked(session_id: str) -> bool:
    try:
        return _get_redis().exists(f"{_BLOCKLIST_PREFIX}{session_id}") > 0
    except Exception:
        logger.warning("token blocklist check failed, allowing request")
        return False
