from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://ai_interior:ai_interior@localhost:5432/ai_interior"
    redis_url: str = "redis://localhost:6379/0"
    object_storage_bucket: str = "ai-interior-local"
    kujiale_mode: str = "mock"
    ai_renderer_mode: str = "mock"
    daily_free_quota: int = 1

    model_config = SettingsConfigDict(env_prefix="AI_INTERIOR_", env_file=".env")


@lru_cache
def get_settings() -> Settings:
    return Settings()
