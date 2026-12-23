"""按固定时间窗口计数的限流，状态存在 Redis；Redis 不可用时抛出 RedisError，由接口决定如何处理。"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from redis import Redis

from app.core.config import get_settings

_CHINA = timezone(timedelta(hours=8))
_redis_client: Redis | None = None


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(
            get_settings().redis_url, socket_connect_timeout=1, socket_timeout=2
        )
    return _redis_client


class LimitExceededError(Exception):
    def __init__(self, scope: str, retry_after_seconds: int) -> None:
        super().__init__(scope)
        self.scope = scope
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True, slots=True)
class Counter:
    scope: str
    key: str
    limit: int
    # 距离当前窗口结束的秒数。
    remaining_seconds: int


def _counter(scope: str, key: str, limit: int, window: str, remaining: int) -> Counter:
    return Counter(scope, f"plan-web:{key}:{window}", limit, max(remaining, 1))


def per_minute(scope: str, key: str, limit: int) -> Counter:
    now = datetime.now(_CHINA)
    return _counter(scope, key, limit, now.strftime("%Y%m%d%H%M"), 60 - now.second)


def per_hour(scope: str, key: str, limit: int) -> Counter:
    now = datetime.now(_CHINA)
    remaining = 3600 - now.minute * 60 - now.second
    return _counter(scope, key, limit, now.strftime("%Y%m%d%H"), remaining)


def per_day(scope: str, key: str, limit: int) -> Counter:
    now = datetime.now(_CHINA)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    remaining = math.ceil((tomorrow - now).total_seconds())
    return _counter(scope, key, limit, now.strftime("%Y%m%d"), remaining)


def increment(redis: Redis, counter: Counter) -> int:
    redis.set(counter.key, 0, nx=True, ex=counter.remaining_seconds + 60)
    return int(redis.incr(counter.key))


def take(redis: Redis, counters: Sequence[Counter]) -> dict[str, int]:
    """依次占用额度，返回各项的当前次数；任一项超限时退回已占用的并抛出 LimitExceededError。"""
    counts: dict[str, int] = {}
    for index, counter in enumerate(counters):
        counts[counter.scope] = increment(redis, counter)
        if counts[counter.scope] > counter.limit:
            give_back(redis, counters[: index + 1])
            raise LimitExceededError(counter.scope, counter.remaining_seconds)
    return counts


def give_back(redis: Redis, counters: Sequence[Counter]) -> None:
    for counter in counters:
        redis.decr(counter.key)


def check(redis: Redis, counter: Counter) -> None:
    """只检查、不计数。"""
    if int(redis.get(counter.key) or 0) >= counter.limit:
        raise LimitExceededError(counter.scope, counter.remaining_seconds)
