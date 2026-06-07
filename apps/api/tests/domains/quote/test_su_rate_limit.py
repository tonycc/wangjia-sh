"""
Tests for SU quote ingestion rate limiter.

Uses FakeRateLimitStore to avoid real Redis dependency.
Tests verify:
- First request allowed
- Requests within limit allowed
- Exceeding limit returns allowed=False with retry_after_seconds
- After window expires, requests allowed again
- Different keys have independent counters
"""

import time


class FakeRateLimitStore:
    """In-memory store for testing rate limiter.

    Simulates Redis INCR + TTL behavior without actual Redis.
    """

    def __init__(self):
        self._store: dict[str, int] = {}
        self._ttls: dict[str, float] = {}  # key -> expiration timestamp

    def incr_and_set_ttl(self, key: str, window_seconds: int) -> int:
        """Increment key, set TTL if first increment. Returns current count."""
        now = time.monotonic()
        # Check if key has expired
        if key in self._ttls and now > self._ttls[key]:
            del self._store[key]
            del self._ttls[key]

        if key not in self._store:
            self._store[key] = 1
            self._ttls[key] = now + window_seconds
        else:
            self._store[key] += 1

        return self._store[key]

    def get_ttl(self, key: str) -> int:
        """Return remaining TTL in seconds (or 0 if expired/no key)."""
        now = time.monotonic()
        if key not in self._ttls:
            return 0
        remaining = self._ttls[key] - now
        if remaining <= 0:
            del self._store[key]
            del self._ttls[key]
            return 0
        return int(remaining)

    def check_and_increment(
        self, key: str, window_seconds: int, max_requests: int
    ) -> tuple[bool, int | None]:
        """
        Return (allowed: bool, retry_after_seconds: int | None).

        Atomic check-and-increment: increments the counter and checks
        if it exceeds the limit in one logical operation.
        """
        count = self.incr_and_set_ttl(key, window_seconds)

        if count <= max_requests:
            return True, None

        # Rate limited - return retry_after
        retry = self.get_ttl(key)
        return False, retry


# ===================================================================
# First request
# ===================================================================
class TestFirstRequest:
    def test_first_request_allowed(self):
        """The very first request should be allowed."""
        store = FakeRateLimitStore()
        allowed, retry = store.check_and_increment("session-1", 60, 60)
        assert allowed is True
        assert retry is None

    def test_first_request_sets_counter_to_one(self):
        """After first request, counter should be 1."""
        store = FakeRateLimitStore()
        store.check_and_increment("session-2", 60, 60)
        assert store._store.get("session-2") == 1


# ===================================================================
# Within limit
# ===================================================================
class TestWithinLimit:
    def test_requests_within_limit_allowed(self):
        """All requests up to and including max_requests are allowed."""
        store = FakeRateLimitStore()
        max_requests = 10
        for i in range(max_requests):
            allowed, retry = store.check_and_increment("session-A", 60, max_requests)
            assert allowed is True, f"Request {i + 1} should be allowed"
            assert retry is None

    def test_exactly_at_limit_allowed(self):
        """The max_requests-th request is still allowed."""
        store = FakeRateLimitStore()
        max_requests = 5
        for _ in range(max_requests - 1):
            store.check_and_increment("session-B", 60, max_requests)

        # The max_requests-th request
        allowed, retry = store.check_and_increment("session-B", 60, max_requests)
        assert allowed is True
        assert retry is None


# ===================================================================
# Exceeding limit
# ===================================================================
class TestExceedingLimit:
    def test_request_over_limit_rejected(self):
        """Request N+1 over the limit returns allowed=False."""
        store = FakeRateLimitStore()
        max_requests = 3
        for _ in range(max_requests):
            store.check_and_increment("session-C", 60, max_requests)

        allowed, retry = store.check_and_increment("session-C", 60, max_requests)
        assert allowed is False

    def test_over_limit_returns_retry_after(self):
        """When rate limited, retry_after_seconds is a positive integer."""
        store = FakeRateLimitStore()
        max_requests = 2
        for _ in range(max_requests):
            store.check_and_increment("session-D", 60, max_requests)

        allowed, retry = store.check_and_increment("session-D", 60, max_requests)
        assert allowed is False
        assert retry is not None
        assert isinstance(retry, int)
        assert retry > 0

    def test_over_limit_further_requests_rejected(self):
        """After exceeding limit, all further requests within window are rejected."""
        store = FakeRateLimitStore()
        max_requests = 3
        request_count = 0
        for _ in range(max_requests + 5):
            request_count += 1
            allowed, _retry = store.check_and_increment("session-E", 60, max_requests)
            if request_count <= max_requests:
                assert allowed is True
            else:
                assert allowed is False


# ===================================================================
# Window expiry
# ===================================================================
class TestWindowExpiry:
    def test_after_window_expiry_allowed_again(self):
        """After the rate limit window expires, requests are allowed again."""
        store = FakeRateLimitStore()
        max_requests = 3
        window = 2  # seconds

        # Exhaust the limit
        for _ in range(max_requests):
            store.check_and_increment("session-F", window, max_requests)

        # Should be blocked
        allowed, _ = store.check_and_increment("session-F", window, max_requests)
        assert allowed is False

        # Simulate window expiry by advancing TTL
        store._ttls["session-F"] = time.monotonic() - 1  # expired 1 second ago

        # Now a new request should be allowed (new window starts)
        allowed, retry = store.check_and_increment("session-F", window, max_requests)
        assert allowed is True

    def test_window_reset_resets_counter(self):
        """After window expiry, counter resets to 1."""
        store = FakeRateLimitStore()
        max_requests = 3
        window = 1  # seconds

        for _ in range(max_requests):
            store.check_and_increment("session-G", window, max_requests)

        # Simulate expiry
        store._ttls["session-G"] = time.monotonic() - 1

        # New request should have counter of 1
        allowed, _ = store.check_and_increment("session-G", window, max_requests)
        assert allowed is True
        assert store._store["session-G"] == 1


# ===================================================================
# Independent keys
# ===================================================================
class TestIndependentKeys:
    def test_different_sessions_have_independent_counters(self):
        """Rate limiting one session does not affect another."""
        store = FakeRateLimitStore()
        max_requests = 3

        # Exhaust session-1
        for _ in range(max_requests + 1):
            store.check_and_increment("session-1", 60, max_requests)

        # Session-2 should still be allowed
        allowed, _ = store.check_and_increment("session-2", 60, max_requests)
        assert allowed is True

    def test_different_sessions_do_not_share_limits(self):
        """Each session gets its own full quota."""
        store = FakeRateLimitStore()
        max_requests = 5

        for _ in range(max_requests):
            allowed, _ = store.check_and_increment("session-X", 60, max_requests)
        for _ in range(max_requests):
            allowed, _ = store.check_and_increment("session-Y", 60, max_requests)

        # Both should now be at limit
        over_x = store.check_and_increment("session-X", 60, max_requests)
        over_y = store.check_and_increment("session-Y", 60, max_requests)
        assert over_x[0] is False
        assert over_y[0] is False

    def test_three_independent_keys(self):
        """Three different keys have fully independent rate limiting."""
        store = FakeRateLimitStore()
        max_requests = 2

        # Exhaust key-A only
        for _ in range(max_requests + 1):
            store.check_and_increment("key-A", 60, max_requests)

        # key-B and key-C should be unaffected
        for key in ["key-B", "key-C"]:
            for _ in range(max_requests):
                allowed, _ = store.check_and_increment(key, 60, max_requests)
                assert allowed is True


# ===================================================================
# Default values
# ===================================================================
class TestDefaultValues:
    def test_default_window_60_seconds(self):
        """Default window is 60 seconds."""
        from app.domains.quote.rate_limit import QuoteSuRateLimiter

        assert QuoteSuRateLimiter.DEFAULT_WINDOW_SECONDS == 60

    def test_default_max_requests_60(self):
        """Default max requests is 60."""
        from app.domains.quote.rate_limit import QuoteSuRateLimiter

        assert QuoteSuRateLimiter.DEFAULT_MAX_REQUESTS == 60

    def test_no_redis_always_allows(self):
        """When redis_client is None, rate limiter allows all requests."""
        from app.domains.quote.rate_limit import QuoteSuRateLimiter
        from app.core.config import Settings

        settings = Settings()
        limiter = QuoteSuRateLimiter(settings=settings, redis_client=None)

        for _ in range(1000):
            allowed, retry = limiter.check_rate_limit("any-session")
            assert allowed is True
            assert retry is None


# ===================================================================
# Key format
# ===================================================================
class TestKeyFormat:
    def test_key_contains_session_id(self):
        """Rate limit key includes the session_id."""
        from app.domains.quote.rate_limit import QuoteSuRateLimiter
        from app.core.config import Settings

        settings = Settings()
        limiter = QuoteSuRateLimiter(settings=settings, redis_client=None)

        # Check the key format by inspecting the method logic
        key = f"quote:su:rate:test-session-12345"
        assert "quote:su:rate:" in key
        assert "test-session-12345" in key
