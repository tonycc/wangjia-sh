import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("wechat_mock_mode", True, "wechat_mock_mode"),
        ("ai_renderer_mode", "mock", "Input should be 'openai'"),
        ("render_job_queue_backend", "noop", "Input should be 'celery'"),
        ("render_job_queue_backend", "inline", "Input should be 'celery'"),
        ("object_storage_backend", "local", "Input should be 's3'"),
        ("admin_api_token", "local-token", "admin_api_token"),
    ],
)
def test_settings_reject_non_kujiale_mock_and_fallback_inputs(
    field: str, value: object, expected: str
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(**{field: value})

    assert expected in str(exc_info.value)


def test_default_settings_use_real_runtime_dependencies_except_kujiale_mock() -> None:
    settings = Settings()

    assert settings.environment == "local"
    assert settings.kujiale_mode == "mock"
    assert settings.ai_renderer_mode == "openai"
    assert settings.render_job_queue_backend == "celery"
    assert settings.object_storage_backend == "s3"


def test_kujiale_mock_remains_available_until_real_integration_exists() -> None:
    settings = Settings(kujiale_mode="mock")

    assert settings.kujiale_mode == "mock"
