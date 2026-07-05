from redis.exceptions import RedisError

from app.core import redis_lock


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return None
        self.store[key] = value if isinstance(value, bytes) else str(value).encode()
        return True

    def eval(self, script, numkeys, key, *args):
        token = args[0]
        token_bytes = token if isinstance(token, bytes) else str(token).encode()
        if self.store.get(key) != token_bytes:
            return 0
        if "expire" in script:  # renew: keep the key
            return 1
        if "del" in script:  # release
            del self.store[key]
            return 1
        return 0


def test_acquire_is_exclusive_and_token_scoped(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(redis_lock, "_redis_client", fake)

    assert redis_lock.acquire("job1", "token-a", 60) is True
    assert redis_lock.acquire("job1", "token-b", 60) is False  # already held

    assert redis_lock.renew("job1", "token-b", 60) is False     # not the owner
    assert redis_lock.renew("job1", "token-a", 60) is True       # owner renews

    redis_lock.release("job1", "token-b")                        # wrong token: no-op
    assert redis_lock.acquire("job1", "token-c", 60) is False    # still held by A

    redis_lock.release("job1", "token-a")                        # owner releases
    assert redis_lock.acquire("job1", "token-c", 60) is True     # now free


def test_acquire_fails_open_when_redis_unavailable(monkeypatch):
    class BrokenRedis:
        def set(self, *args, **kwargs):
            raise RedisError("redis down")

    monkeypatch.setattr(redis_lock, "_redis_client", BrokenRedis())

    # fail-open: DB 场景抢占是真正的正确性保证,锁不可用不应阻断渲染
    assert redis_lock.acquire("job1", "token", 60) is True


def test_renew_and_release_swallow_redis_errors(monkeypatch):
    class BrokenRedis:
        def eval(self, *args, **kwargs):
            raise RedisError("redis down")

    monkeypatch.setattr(redis_lock, "_redis_client", BrokenRedis())

    assert redis_lock.renew("job1", "token", 60) is False
    redis_lock.release("job1", "token")  # must not raise
