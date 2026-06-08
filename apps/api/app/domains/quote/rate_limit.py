"""Rate limiter for SU quote ingestion.

60 requests per minute per session. Uses Redis for atomic counter operations.
Gracefully degrades to allow-all when Redis is unavailable.
"""

from app.core.config import Settings


class QuoteSuRateLimiter:
    """Rate limiter for SU quote ingestion. 60 requests per minute per session."""

    DEFAULT_WINDOW_SECONDS = 60
    DEFAULT_MAX_REQUESTS = 60

    def __init__(self, settings: Settings, redis_client=None):
        self.settings = settings
        self._redis = redis_client  # Real Redis client or None (no-op)

    def check_rate_limit(self, session_id: str) -> tuple[bool, int | None]:
        """
        Check if the session has exceeded the rate limit.

        Returns (allowed: bool, retry_after_seconds: int | None).

        Uses an atomic Lua script to avoid race conditions when
        initialising the TTL on the first INCR of a window.
        """
        key = self._build_key(session_id)

        if self._redis is None:
            # No Redis configured - allow everything
            return True, None

        # Lua script for atomic check-and-increment with TTL initialisation.
        # KEYS[1] = rate limit key
        # ARGV[1] = window_seconds
        # ARGV[2] = max_requests
        #
        # Increments the key; if this is the first increment (counter == 1),
        # sets the TTL. Returns {1, 0} when allowed, {0, ttl} when rate-limited.
        lua_script = """
        local current = redis.call('INCR', KEYS[1])
        if current == 1 then
            redis.call('EXPIRE', KEYS[1], ARGV[1])
        end
        local ttl = redis.call('TTL', KEYS[1])
        if current > tonumber(ARGV[2]) then
            return {0, ttl}
        end
        return {1, 0}
        """

        try:
            result = self._redis.eval(
                lua_script,
                1,
                key,
                self.DEFAULT_WINDOW_SECONDS,
                self.DEFAULT_MAX_REQUESTS,
            )
            allowed, retry_after = result
            if allowed:
                return True, None
            return False, retry_after
        except Exception:
            # Redis errors should not block ingestion
            return True, None

    @staticmethod
    def _build_key(session_id: str) -> str:
        return f"quote:su:rate:{session_id}"
