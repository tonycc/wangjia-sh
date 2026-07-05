"""Per-job 分布式锁(OPT1-5)。

锁是**尽力而为的优化**——避免两个 worker 同时空转一个 job;真正的正确性保证在
DB 侧场景原子抢占(pipeline `_claim_scene` 的条件 UPDATE)+ claim token fencing。因此
Redis 不可用时 acquire **fail-open**(返回 True):即便两个 worker 都进入渲染循环,场景级
原子抢占仍保证每个场景只被调用一次。

释放/续租用 Lua 校验 owner token,杜绝"误删/误续他人锁"。
"""

import logging

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_LOCK_PREFIX = "render-job:lock:"
_redis_client: Redis | None = None

# GET==token 才 EXPIRE / DEL,保证只有持有者能续租/释放
_RENEW_SCRIPT = (
    "if redis.call('get', KEYS[1]) == ARGV[1] "
    "then return redis.call('expire', KEYS[1], ARGV[2]) else return 0 end"
)
_RELEASE_SCRIPT = (
    "if redis.call('get', KEYS[1]) == ARGV[1] "
    "then return redis.call('del', KEYS[1]) else return 0 end"
)


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
    return _redis_client


def _key(job_id: str) -> str:
    return f"{_LOCK_PREFIX}{job_id}"


def acquire(job_id: str, token: str, ttl_seconds: int) -> bool:
    """SET NX EX;成功返回 True。Redis 不可用时 fail-open 返回 True(见模块 docstring)。"""
    try:
        return bool(_get_redis().set(_key(job_id), token, nx=True, ex=ttl_seconds))
    except RedisError:
        logger.warning(
            "render job lock acquire failed for %s, proceeding (scene claim is the guard)",
            job_id,
        )
        return True


def renew(job_id: str, token: str, ttl_seconds: int) -> bool:
    """持有者续租(GET==token 才 EXPIRE)。失败返回 False,不抛。"""
    try:
        return bool(_get_redis().eval(_RENEW_SCRIPT, 1, _key(job_id), token, ttl_seconds))
    except RedisError:
        logger.warning("render job lock renew failed for %s", job_id)
        return False


def release(job_id: str, token: str) -> None:
    """持有者释放(GET==token 才 DEL)。失败仅告警,靠 TTL 兜底。"""
    try:
        _get_redis().eval(_RELEASE_SCRIPT, 1, _key(job_id), token)
    except RedisError:
        logger.warning("render job lock release failed for %s", job_id)
