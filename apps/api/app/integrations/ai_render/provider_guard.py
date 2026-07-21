"""AI 供应商调用护栏：分布式并发限制、有限重试与短时熔断。"""

import hashlib
import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from math import ceil, isfinite
from typing import Any
from uuid import uuid4

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.logging import log_event
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderCapacityError,
    AiRenderCircuitOpenError,
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
    AiRenderRetryExhaustedError,
    AiRenderTransientError,
)

logger = logging.getLogger(__name__)
_KEY_PREFIX = "ai-provider-guard:"
_redis_client: Redis | None = None

_ACQUIRE_SCRIPT = """
redis.call('zremrangebyscore', KEYS[1], '-inf', ARGV[1])
if redis.call('zcard', KEYS[1]) < tonumber(ARGV[3]) then
  redis.call('zadd', KEYS[1], ARGV[2], ARGV[4])
  redis.call('expire', KEYS[1], ARGV[5])
  return 1
end
return 0
"""
_FAILURE_SCRIPT = """
local count = redis.call('incr', KEYS[1])
if count == 1 then redis.call('expire', KEYS[1], ARGV[1]) end
if count >= tonumber(ARGV[2]) then
  redis.call('set', KEYS[2], '1', 'EX', ARGV[3])
  redis.call('del', KEYS[1])
  return 1
end
return 0
"""


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(
            get_settings().redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
    return _redis_client


def _number(
    raw: object,
    default: float,
    *,
    minimum: float,
    maximum: float,
) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not isfinite(value):
        return default
    return min(max(value, minimum), maximum)


@dataclass(frozen=True)
class ProviderGuardConfig:
    max_concurrency: int = 2
    acquire_timeout_seconds: float = 360.0
    max_attempts: int = 3
    retry_deadline_seconds: float = 60.0
    backoff_initial_seconds: float = 1.0
    backoff_max_seconds: float = 10.0
    circuit_failure_threshold: int = 3
    circuit_window_seconds: int = 60
    circuit_open_seconds: int = 60
    permit_ttl_seconds: int = 1020

    @classmethod
    def from_parameters(cls, parameters: dict[str, Any]) -> "ProviderGuardConfig":
        timeout_seconds = _number(
            parameters.get("timeout_seconds"), 300, minimum=1, maximum=3600
        )
        max_attempts = int(
            _number(parameters.get("guard_max_attempts"), 3, minimum=1, maximum=5)
        )
        retry_deadline = _number(
            parameters.get("guard_retry_deadline_seconds"),
            60,
            minimum=1,
            maximum=900,
        )
        return cls(
            max_concurrency=int(
                _number(
                    parameters.get("guard_max_concurrency"), 2, minimum=1, maximum=64
                )
            ),
            acquire_timeout_seconds=_number(
                parameters.get("guard_acquire_timeout_seconds"),
                min(timeout_seconds + 60, 900),
                minimum=0,
                maximum=900,
            ),
            max_attempts=max_attempts,
            retry_deadline_seconds=retry_deadline,
            backoff_initial_seconds=_number(
                parameters.get("guard_backoff_initial_seconds"),
                1,
                minimum=0,
                maximum=60,
            ),
            backoff_max_seconds=_number(
                parameters.get("guard_backoff_max_seconds"),
                10,
                minimum=0,
                maximum=300,
            ),
            circuit_failure_threshold=int(
                _number(
                    parameters.get("guard_circuit_failure_threshold"),
                    3,
                    minimum=1,
                    maximum=100,
                )
            ),
            circuit_window_seconds=int(
                _number(
                    parameters.get("guard_circuit_window_seconds"),
                    60,
                    minimum=1,
                    maximum=3600,
                )
            ),
            circuit_open_seconds=int(
                _number(
                    parameters.get("guard_circuit_open_seconds"),
                    60,
                    minimum=1,
                    maximum=3600,
                )
            ),
            # permit 自动过期只兜底 worker 硬崩溃；正常路径始终按 owner token 释放。
            permit_ttl_seconds=ceil(
                timeout_seconds * max_attempts + retry_deadline + 60
            ),
        )


class _LocalGuardState:
    """Redis 不可用时的进程内保护，同时作为分布式信号量的本地第一层。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._permits: dict[str, dict[str, float]] = {}
        self._failures: dict[str, tuple[int, float]] = {}
        self._circuits: dict[str, float] = {}

    def acquire(self, key: str, token: str, limit: int, ttl_seconds: int) -> bool:
        now = time.monotonic()
        with self._lock:
            permits = self._permits.setdefault(key, {})
            for expired in [item for item, expiry in permits.items() if expiry <= now]:
                permits.pop(expired, None)
            if len(permits) >= limit:
                return False
            permits[token] = now + ttl_seconds
            return True

    def release(self, key: str, token: str) -> None:
        with self._lock:
            self._permits.get(key, {}).pop(token, None)

    def circuit_is_open(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            expiry = self._circuits.get(key, 0)
            if expiry <= now:
                self._circuits.pop(key, None)
                return False
            return True

    def record_failure(
        self,
        key: str,
        threshold: int,
        window_seconds: int,
        open_seconds: int,
    ) -> bool:
        now = time.monotonic()
        with self._lock:
            count, window_expiry = self._failures.get(key, (0, 0))
            if window_expiry <= now:
                count = 0
                window_expiry = now + window_seconds
            count += 1
            if count >= threshold:
                self._failures.pop(key, None)
                self._circuits[key] = now + open_seconds
                return True
            self._failures[key] = (count, window_expiry)
            return False

    def record_success(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


_local_state = _LocalGuardState()


class ProviderGuardCoordinator:
    def __init__(self, local_state: _LocalGuardState | None = None) -> None:
        self.local_state = local_state or _local_state

    @staticmethod
    def _keys(key: str) -> tuple[str, str, str]:
        digest = hashlib.sha256(key.encode()).hexdigest()
        # 花括号 hash tag 保证 failure/open 两个 Lua key 在 Redis Cluster 同槽。
        base = f"{_KEY_PREFIX}{{{digest}}}"
        return f"{base}:permits", f"{base}:failures", f"{base}:open"

    def acquire(self, key: str, token: str, config: ProviderGuardConfig) -> bool:
        if not self.local_state.acquire(
            key, token, config.max_concurrency, config.permit_ttl_seconds
        ):
            return False
        permits_key, _, _ = self._keys(key)
        now_ms = int(time.time() * 1000)
        try:
            acquired = bool(
                _get_redis().eval(
                    _ACQUIRE_SCRIPT,
                    1,
                    permits_key,
                    now_ms,
                    now_ms + config.permit_ttl_seconds * 1000,
                    config.max_concurrency,
                    token,
                    config.permit_ttl_seconds,
                )
            )
        except RedisError:
            logger.warning("AI provider semaphore Redis unavailable; using local guard")
            return True
        if not acquired:
            self.local_state.release(key, token)
        return acquired

    def release(self, key: str, token: str) -> None:
        self.local_state.release(key, token)
        permits_key, _, _ = self._keys(key)
        try:
            _get_redis().zrem(permits_key, token)
        except RedisError:
            logger.warning("AI provider semaphore release failed")

    def circuit_is_open(self, key: str) -> bool:
        if self.local_state.circuit_is_open(key):
            return True
        _, _, open_key = self._keys(key)
        try:
            return bool(_get_redis().exists(open_key))
        except RedisError:
            logger.warning("AI provider circuit Redis unavailable; using local guard")
            return False

    def record_failure(self, key: str, config: ProviderGuardConfig) -> bool:
        local_opened = self.local_state.record_failure(
            key,
            config.circuit_failure_threshold,
            config.circuit_window_seconds,
            config.circuit_open_seconds,
        )
        _, failures_key, open_key = self._keys(key)
        try:
            redis_opened = bool(
                _get_redis().eval(
                    _FAILURE_SCRIPT,
                    2,
                    failures_key,
                    open_key,
                    config.circuit_window_seconds,
                    config.circuit_failure_threshold,
                    config.circuit_open_seconds,
                )
            )
        except RedisError:
            logger.warning("AI provider circuit failure record unavailable")
            redis_opened = False
        return local_opened or redis_opened

    def record_success(self, key: str) -> None:
        self.local_state.record_success(key)
        _, failures_key, _ = self._keys(key)
        try:
            _get_redis().delete(failures_key)
        except RedisError:
            logger.warning("AI provider circuit success record unavailable")


class GuardedAiRenderAdapter:
    def __init__(
        self,
        delegate: AiRenderAdapter,
        *,
        guard_key: str,
        config: ProviderGuardConfig,
        coordinator: ProviderGuardCoordinator | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        uniform: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.delegate = delegate
        self.guard_key = guard_key
        self.config = config
        self.coordinator = coordinator or ProviderGuardCoordinator()
        self._sleep = sleep
        self._monotonic = monotonic
        self._uniform = uniform

    def __getattr__(self, name: str) -> Any:
        return getattr(self.delegate, name)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        provider_request_id: str | None = None
        original_callback = request.on_provider_request_id

        def capture_request_id(request_id: str) -> None:
            nonlocal provider_request_id
            provider_request_id = request_id
            if original_callback is not None:
                original_callback(request_id)

        guarded_request = request.model_copy(
            update={"on_provider_request_id": capture_request_id}
        )

        def operation() -> AiRenderResult:
            if provider_request_id is None:
                return self.delegate.render_scene(guarded_request)
            resume_scene = getattr(self.delegate, "resume_scene", None)
            if not callable(resume_scene):
                raise AiRenderError(
                    "供应商任务已提交但后续调用失败，当前适配器不支持恢复，已阻止重复提交"
                )
            return resume_scene(provider_request_id)

        return self._execute(operation)

    def resume_scene(self, provider_request_id: str) -> AiRenderResult:
        resume_scene = getattr(self.delegate, "resume_scene", None)
        if not callable(resume_scene):
            raise AiRenderError("当前适配器不支持按供应商任务 ID 恢复")
        return self._execute(lambda: resume_scene(provider_request_id))

    def _execute(self, operation: Callable[[], AiRenderResult]) -> AiRenderResult:
        token = str(uuid4())
        if self.coordinator.circuit_is_open(self.guard_key):
            raise AiRenderCircuitOpenError(self.guard_key)

        acquire_deadline = self._monotonic() + self.config.acquire_timeout_seconds
        while not self.coordinator.acquire(self.guard_key, token, self.config):
            if self.coordinator.circuit_is_open(self.guard_key):
                raise AiRenderCircuitOpenError(self.guard_key)
            if self._monotonic() >= acquire_deadline:
                raise AiRenderCapacityError(self.guard_key)
            self._sleep(min(0.25 + self._uniform(0, 0.1), 0.35))

        attempts = 0
        retry_deadline = self._monotonic() + self.config.retry_deadline_seconds
        try:
            while True:
                attempts += 1
                try:
                    result = operation()
                except AiRenderTransientError as error:
                    opened = self.coordinator.record_failure(self.guard_key, self.config)
                    if (
                        opened
                        or attempts >= self.config.max_attempts
                        or self._monotonic() >= retry_deadline
                    ):
                        raise AiRenderRetryExhaustedError(
                            error,
                            attempts=attempts,
                            circuit_opened=opened,
                        ) from error
                    delay = min(
                        self.config.backoff_initial_seconds * (2 ** (attempts - 1)),
                        self.config.backoff_max_seconds,
                    )
                    delay += self._uniform(0, delay * 0.25)
                    if self._monotonic() + delay > retry_deadline:
                        raise AiRenderRetryExhaustedError(
                            error,
                            attempts=attempts,
                            circuit_opened=False,
                        ) from error
                    log_event(
                        "ai_render.provider.retry",
                        guard_key=self.guard_key,
                        retry_no=attempts,
                        delay_ms=int(delay * 1000),
                        error_code=error.__class__.__name__,
                    )
                    self._sleep(delay)
                    continue

                self.coordinator.record_success(self.guard_key)
                usage = dict(result.usage_json or {})
                usage["provider_guard"] = {
                    "attempts": attempts,
                    "retries": attempts - 1,
                }
                return result.model_copy(update={"usage_json": usage})
        finally:
            self.coordinator.release(self.guard_key, token)

    def close(self) -> None:
        close = getattr(self.delegate, "close", None)
        if callable(close):
            close()


def guard_ai_renderer(
    renderer: AiRenderAdapter,
    *,
    tenant_id: str,
    model_config_id: str,
    parameters: dict[str, Any],
) -> GuardedAiRenderAdapter:
    return GuardedAiRenderAdapter(
        renderer,
        guard_key=f"{tenant_id}:{model_config_id}",
        config=ProviderGuardConfig.from_parameters(parameters),
    )
