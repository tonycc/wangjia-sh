import pytest
from pydantic import ValidationError

from app.core.config import Settings


def production_settings(**overrides) -> Settings:
    values = {
        "environment": "production",
        "wechat_mock_mode": False,
        "kujiale_mode": "real",
        "ai_renderer_mode": "openai",
        "render_job_queue_backend": "celery",
        "object_storage_backend": "s3",
        "admin_api_token": None,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("wechat_mock_mode", True),
        ("kujiale_mode", "mock"),
        ("ai_renderer_mode", "mock"),
        ("render_job_queue_backend", "noop"),
        ("render_job_queue_backend", "inline"),
        ("object_storage_backend", "local"),
        ("admin_api_token", "local-token"),
    ],
)
def test_production_rejects_local_mock_and_fallback_settings(
    field: str, value: object
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        production_settings(**{field: value})

    assert field in str(exc_info.value)


def test_production_accepts_real_provider_settings() -> None:
    settings = production_settings()

    assert settings.environment == "production"
    assert settings.kujiale_mode == "real"
    assert settings.ai_renderer_mode == "openai"
    assert settings.render_job_queue_backend == "celery"
    assert settings.object_storage_backend == "s3"
    assert settings.admin_api_token is None


def test_local_keeps_mock_and_fallback_settings_available() -> None:
    settings = Settings(
        environment="local",
        admin_api_token="local-token",
        wechat_mock_mode=True,
        kujiale_mode="mock",
        ai_renderer_mode="mock",
        render_job_queue_backend="inline",
        object_storage_backend="local",
    )

    assert settings.environment == "local"
    assert settings.admin_api_token == "local-token"
