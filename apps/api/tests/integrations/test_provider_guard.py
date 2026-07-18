from redis.exceptions import RedisError

from app.integrations.ai_render import provider_guard
from app.integrations.ai_render.base import (
    AiRenderCircuitOpenError,
    AiRenderRequest,
    AiRenderResult,
    AiRenderRetryExhaustedError,
    AiRenderTransientError,
)
from app.integrations.ai_render.provider_guard import (
    GuardedAiRenderAdapter,
    ProviderGuardConfig,
    ProviderGuardCoordinator,
)


def _request() -> AiRenderRequest:
    return AiRenderRequest(
        job_id="job-1",
        scene_id="scene-1",
        room_type="living_room",
        style_code="modern",
    )


def _result(request_id: str = "provider-1") -> AiRenderResult:
    return AiRenderResult(
        image_url="x://image",
        image_bytes=b"image",
        width=8,
        height=8,
        provider_request_id=request_id,
    )


class FakeCoordinator:
    def __init__(self, *, open_after: int = 99) -> None:
        self.open_after = open_after
        self.failure_count = 0
        self.success_count = 0
        self.release_count = 0
        self.open = False

    def circuit_is_open(self, key: str) -> bool:
        return self.open

    def acquire(self, key: str, token: str, config: ProviderGuardConfig) -> bool:
        return True

    def release(self, key: str, token: str) -> None:
        self.release_count += 1

    def record_failure(self, key: str, config: ProviderGuardConfig) -> bool:
        self.failure_count += 1
        if self.failure_count >= self.open_after:
            self.open = True
        return self.open

    def record_success(self, key: str) -> None:
        self.success_count += 1


def test_guard_retries_transient_errors_with_backoff_and_records_usage() -> None:
    calls = 0
    sleeps: list[float] = []
    coordinator = FakeCoordinator()

    class FlakyRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            nonlocal calls
            calls += 1
            if calls < 3:
                raise AiRenderTransientError("HTTP 503")
            return _result()

    guard = GuardedAiRenderAdapter(
        FlakyRenderer(),
        guard_key="tenant:model",
        config=ProviderGuardConfig(
            max_attempts=3,
            retry_deadline_seconds=30,
            backoff_initial_seconds=1,
            backoff_max_seconds=10,
        ),
        coordinator=coordinator,
        sleep=sleeps.append,
        monotonic=lambda: 0,
        uniform=lambda start, end: 0,
    )

    result = guard.render_scene(_request())

    assert calls == 3
    assert sleeps == [1, 2]
    assert result.usage_json == {"provider_guard": {"attempts": 3, "retries": 2}}
    assert coordinator.failure_count == 2
    assert coordinator.success_count == 1
    assert coordinator.release_count == 1


def test_guard_resumes_async_task_after_transient_poll_error() -> None:
    submit_calls = 0
    resumed: list[str] = []

    class AsyncRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            nonlocal submit_calls
            submit_calls += 1
            assert request.on_provider_request_id is not None
            request.on_provider_request_id("existing-provider-task")
            raise AiRenderTransientError("poll HTTP 503")

        def resume_scene(self, provider_request_id: str) -> AiRenderResult:
            resumed.append(provider_request_id)
            return _result(provider_request_id)

    guard = GuardedAiRenderAdapter(
        AsyncRenderer(),
        guard_key="tenant:model",
        config=ProviderGuardConfig(max_attempts=2),
        coordinator=FakeCoordinator(),
        sleep=lambda seconds: None,
        monotonic=lambda: 0,
        uniform=lambda start, end: 0,
    )

    result = guard.render_scene(_request())

    assert submit_calls == 1
    assert resumed == ["existing-provider-task"]
    assert result.provider_request_id == "existing-provider-task"


def test_guard_opens_circuit_and_next_call_fails_without_provider_request() -> None:
    calls = 0
    coordinator = FakeCoordinator(open_after=2)

    class DownRenderer:
        def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
            nonlocal calls
            calls += 1
            raise AiRenderTransientError("HTTP 503")

    guard = GuardedAiRenderAdapter(
        DownRenderer(),
        guard_key="tenant:model",
        config=ProviderGuardConfig(max_attempts=5),
        coordinator=coordinator,
        sleep=lambda seconds: None,
        monotonic=lambda: 0,
        uniform=lambda start, end: 0,
    )

    try:
        guard.render_scene(_request())
    except AiRenderRetryExhaustedError as error:
        assert error.usage_json["provider_guard"]["circuit_opened"] is True
    else:  # pragma: no cover
        raise AssertionError("guard should stop when circuit opens")

    try:
        guard.render_scene(_request())
    except AiRenderCircuitOpenError:
        pass
    else:  # pragma: no cover
        raise AssertionError("open circuit should fail fast")

    assert calls == 2


def test_redis_failure_falls_back_to_local_concurrency_limit(monkeypatch) -> None:
    class BrokenRedis:
        def eval(self, *args, **kwargs):
            raise RedisError("redis down")

        def zrem(self, *args, **kwargs):
            raise RedisError("redis down")

    monkeypatch.setattr(provider_guard, "_redis_client", BrokenRedis())
    coordinator = ProviderGuardCoordinator(provider_guard._LocalGuardState())
    config = ProviderGuardConfig(max_concurrency=1)

    assert coordinator.acquire("tenant:model", "token-a", config) is True
    assert coordinator.acquire("tenant:model", "token-b", config) is False
    coordinator.release("tenant:model", "token-a")
    assert coordinator.acquire("tenant:model", "token-b", config) is True
    coordinator.release("tenant:model", "token-b")


def test_guard_config_is_bounded_and_derives_permit_ttl() -> None:
    config = ProviderGuardConfig.from_parameters(
        {
            "timeout_seconds": 100,
            "guard_max_concurrency": 0,
            "guard_max_attempts": 99,
            "guard_retry_deadline_seconds": "nan",
        }
    )

    assert config.max_concurrency == 1
    assert config.max_attempts == 5
    assert config.retry_deadline_seconds == 60
    assert config.permit_ttl_seconds == 620
