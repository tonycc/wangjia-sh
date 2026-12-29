import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("wechat_mock_mode", True, "wechat_mock_mode"),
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
    assert settings.render_job_queue_backend == "celery"
    assert settings.object_storage_backend == "s3"


def test_kujiale_mock_remains_available_until_real_integration_exists() -> None:
    settings = Settings(kujiale_mode="mock")

    assert settings.kujiale_mode == "mock"


class TestProductionSecretValidation:
    def test_production_rejects_default_jwt_secret(self) -> None:
        with pytest.raises(ValidationError, match="jwt_secret_key"):
            Settings(
                environment="production",
                phone_hash_secret="real-secret",
            )

    def test_production_rejects_default_phone_hash_secret(self) -> None:
        with pytest.raises(ValidationError, match="phone_hash_secret"):
            Settings(
                environment="production",
                jwt_secret_key="real-jwt-secret",
            )

    def test_production_accepts_explicit_secrets(self) -> None:
        settings = Settings(
            environment="production",
            jwt_secret_key="real-jwt-secret-at-least-32-chars-long",
            phone_hash_secret="real-phone-hash-secret",
        )
        assert settings.environment == "production"

    def test_production_rejects_partial_design_model_cos_config(self) -> None:
        with pytest.raises(ValidationError, match="design_model_storage_region"):
            Settings(
                environment="production",
                jwt_secret_key="real-jwt-secret-at-least-32-chars-long",
                phone_hash_secret="real-phone-hash-secret",
                design_model_storage_bucket="models-1234567890",
            )

    def test_local_allows_default_secrets(self) -> None:
        settings = Settings(environment="local")
        assert settings.jwt_secret_key == "local-dev-jwt-secret-change-in-production"


def test_config_encryption_key_field_defaults_to_none() -> None:
    from app.core import config as config_module

    assert config_module.Settings.model_fields["config_encryption_key"].default is None


def test_plan_web_sms_mock_code_validation() -> None:
    assert Settings().plan_web_sms_mock_code is None
    assert Settings(plan_web_sms_mock_code="").plan_web_sms_mock_code is None
    assert Settings(plan_web_sms_mock_code="   ").plan_web_sms_mock_code is None
    assert Settings(plan_web_sms_mock_code=" 839420 ").plan_web_sms_mock_code == "839420"
    assert Settings(plan_web_captcha_app_id="").plan_web_captcha_app_id is None

    for invalid in ("12345", "1234567", "12ab56", "１２３４５６"):
        with pytest.raises(ValidationError, match="plan_web_sms_mock_code"):
            Settings(plan_web_sms_mock_code=invalid)
