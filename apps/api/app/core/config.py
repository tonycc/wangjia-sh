from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
    redis_url: str = "redis://localhost:6379/0"
    object_storage_backend: Literal["local", "s3"] = "local"
    object_storage_bucket: str = "ai-interior-local"
    object_storage_local_root: str = "/private/tmp/ai-interior-storage"
    object_storage_public_base_url: str = "http://127.0.0.1:8000/local-storage"
    object_storage_endpoint_url: str | None = None
    object_storage_region: str = "us-east-1"
    object_storage_access_key_id: str | None = None
    object_storage_secret_access_key: str | None = None
    kujiale_mode: str = "mock"
    ai_renderer_mode: str = "mock"
    daily_free_quota: int = 1
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_mock_mode: bool = True
    wechat_subscribe_message_enabled: bool = False
    wechat_subscribe_template_render_done: str | None = None

    model_config = SettingsConfigDict(env_prefix="AI_INTERIOR_", env_file=".env")


@lru_cache
def get_settings() -> Settings:
    return Settings()
