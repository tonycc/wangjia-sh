from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULTS = {
    "jwt_secret_key": "local-dev-jwt-secret-change-in-production",
    "phone_hash_secret": "local-phone-hash-secret",
}


class Settings(BaseSettings):
    environment: Literal["local", "production"] = "local"
    database_url: str = "postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
    redis_url: str = "redis://localhost:6379/0"
    render_job_queue_backend: Literal["celery"] = "celery"
    object_storage_backend: Literal["s3"] = "s3"
    object_storage_bucket: str = "ai-interior-local"
    object_storage_endpoint_url: str | None = None
    object_storage_public_base_url: str | None = None
    object_storage_region: str = "us-east-1"
    object_storage_access_key_id: str | None = None
    object_storage_secret_access_key: str | None = None
    kujiale_mode: Literal["mock", "real"] = "mock"
    kujiale_app_key: str | None = None
    kujiale_app_secret: str | None = None
    kujiale_appuid: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_image_model: str = "gpt-image-2"
    openai_image_size: str = "1024x1024"
    openai_image_quality: str = "low"
    openai_image_output_format: Literal["jpeg", "png", "webp"] = "jpeg"
    openai_request_timeout_seconds: float = 120.0
    ai_render_provider: Literal["openai", "wanxiang"] = "openai"
    wanxiang_api_key: str | None = None
    wanxiang_endpoint: str = "https://dashscope.aliyuncs.com"
    wanxiang_model: str = "wan2.7-image-pro"
    wanxiang_image_size: str = "1280*1280"
    wanxiang_request_timeout_seconds: float = 300.0
    render_job_expire_after_minutes: int = 30
    render_job_expiry_check_interval_seconds: int = 300
    daily_free_quota: int = 1
    admin_local_username: str = "local-admin"
    admin_local_password: str | None = None
    admin_local_display_name: str = "本地管理员"
    phone_hash_secret: str = "local-phone-hash-secret"
    config_encryption_key: str | None = None
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_subscribe_message_enabled: bool = False
    wechat_subscribe_template_render_done: str | None = None
    consult_lead_enabled: bool = True
    render_retry_enabled: bool = True
    jwt_secret_key: str = "local-dev-jwt-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30
    cors_allowed_origins: str = "http://localhost:5173,http://localhost:5174"

    model_config = SettingsConfigDict(env_prefix="AI_INTERIOR_", env_file=".env")

    @model_validator(mode="after")
    def _reject_insecure_defaults_in_production(self) -> "Settings":
        if self.environment != "production":
            return self
        bad = [k for k, v in _INSECURE_DEFAULTS.items() if getattr(self, k) == v]
        if bad:
            raise ValueError(
                f"Production requires explicit secrets for: {', '.join(bad)}. "
                f"Set them via environment variables (AI_INTERIOR_ prefix)."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
