from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: Literal["local", "production"] = "local"
    database_url: str = "postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
    redis_url: str = "redis://localhost:6379/0"
    render_job_queue_backend: Literal["noop", "celery", "inline"] = "noop"
    object_storage_backend: Literal["local", "s3"] = "local"
    object_storage_bucket: str = "ai-interior-local"
    object_storage_local_root: str = "/private/tmp/ai-interior-storage"
    object_storage_public_base_url: str = "http://127.0.0.1:8001/local-storage"
    object_storage_endpoint_url: str | None = None
    object_storage_region: str = "us-east-1"
    object_storage_access_key_id: str | None = None
    object_storage_secret_access_key: str | None = None
    kujiale_mode: Literal["mock", "real"] = "mock"
    ai_renderer_mode: Literal["mock", "openai"] = "mock"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_image_model: str = "gpt-image-2"
    openai_image_size: str = "1024x1024"
    openai_image_quality: str = "low"
    openai_image_output_format: Literal["jpeg", "png", "webp"] = "jpeg"
    openai_request_timeout_seconds: float = 120.0
    render_job_expire_after_minutes: int = 30
    render_job_expiry_check_interval_seconds: int = 300
    daily_free_quota: int = 1
    admin_api_token: str | None = None
    admin_local_username: str = "local-admin"
    admin_local_password: str | None = None
    admin_local_display_name: str = "本地管理员"
    phone_hash_secret: str = "local-phone-hash-secret"
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_mock_mode: bool = True
    wechat_subscribe_message_enabled: bool = False
    wechat_subscribe_template_render_done: str | None = None

    model_config = SettingsConfigDict(env_prefix="AI_INTERIOR_", env_file=".env")

    @model_validator(mode="after")
    def reject_local_only_settings_in_production(self) -> "Settings":
        if self.environment != "production":
            return self

        invalid_fields: list[str] = []
        if self.wechat_mock_mode:
            invalid_fields.append("wechat_mock_mode must be false")
        if self.kujiale_mode == "mock":
            invalid_fields.append("kujiale_mode must be real")
        if self.ai_renderer_mode == "mock":
            invalid_fields.append("ai_renderer_mode must be openai")
        if self.render_job_queue_backend in {"noop", "inline"}:
            invalid_fields.append("render_job_queue_backend must be celery")
        if self.object_storage_backend == "local":
            invalid_fields.append("object_storage_backend must be s3")
        if self.admin_api_token:
            invalid_fields.append("admin_api_token must be unset")

        if invalid_fields:
            raise ValueError(
                "production environment forbids unsafe local settings: "
                + "; ".join(invalid_fields)
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
