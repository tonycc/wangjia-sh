import sys

import pytest

from app.core import config
from app.core.config import get_settings
from app.core.runtime_config import invalidate_cache
from app.workers.celery_app import celery_app

pytest_plugins = [
    "tests.ci_sharding",
    "tests.domains.scenes.conftest",
    "tests.helpers.plan_web",
]


class FakeBoto3Client:
    def __init__(self) -> None:
        self.put_calls: list[dict] = []
        self.copy_calls: list[dict] = []

    def put_object(self, **kwargs) -> None:
        self.put_calls.append(kwargs)

    def copy_object(self, **kwargs) -> dict:
        self.copy_calls.append(kwargs)
        return {}

    def head_object(self, **kwargs) -> dict:
        return {
            "ContentType": "image/png",
            "ContentLength": 1024,
            "Metadata": {},
        }

    def generate_presigned_url(self, ClientMethod: str, Params: dict, ExpiresIn: int) -> str:
        return f"https://signed.test/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"


class FakeBoto3Module:
    def client(self, *args, **kwargs) -> FakeBoto3Client:
        return FakeBoto3Client()


class FakeCommunitySearchRedis:
    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.ttls: dict[str, int | None] = {}

    def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value.encode()
        self.ttls[key] = ex
        return True


@pytest.fixture(autouse=True)
def community_search_redis(monkeypatch: pytest.MonkeyPatch) -> FakeCommunitySearchRedis:
    """搜小区缓存改用内存替身：不读写开发机的 Redis，也不在用例之间共享搜索结果。"""
    fake = FakeCommunitySearchRedis()
    monkeypatch.setattr("app.integrations.kujiale.cache._redis_client", fake)
    return fake


@pytest.fixture(autouse=True)
def isolate_celery_broker(monkeypatch: pytest.MonkeyPatch):
    """隔离 Celery broker 为内存传输，防止 pytest 用例把测试任务投递进开发机真实 Redis。"""
    monkeypatch.setattr(celery_app.conf, "broker_url", "memory://")
    monkeypatch.setattr(celery_app.conf, "result_backend", "cache+memory://")
    celery_app.close()
    try:
        yield
    finally:
        celery_app.close()


@pytest.fixture(autouse=True)
def isolate_test_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "boto3", FakeBoto3Module())
    # Tests must be hermetic: ignore the developer's local apps/api/.env so
    # Settings() reflects code defaults, not local runtime overrides.
    monkeypatch.setitem(config.Settings.model_config, "env_file", None)
    monkeypatch.setenv("AI_INTERIOR_DAILY_FREE_QUOTA", "1")
    monkeypatch.setenv("AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND", "celery")
    monkeypatch.setenv("AI_INTERIOR_OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv(
        "AI_INTERIOR_CONFIG_ENCRYPTION_KEY",
        "1NGH5xCBC_U44d8aKu1fh-2i5ODCeU2JCPKQNCTyaVI=",  # 测试用固定 Fernet key
    )
    get_settings.cache_clear()
    invalidate_cache()
    try:
        yield
    finally:
        get_settings.cache_clear()
        invalidate_cache()
