from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.admin.config_schemas import (
    AdminAiProviderConfig,
    AdminFeatureFlagsConfig,
    AdminKujialeConfig,
    AdminQuotaConfig,
    AdminRenderingConfig,
    ProviderConnectionTestResult,
    UpdateAdminAiProviderConfigRequest,
    UpdateAdminFeatureFlagsConfigRequest,
    UpdateAdminKujialeConfigRequest,
    UpdateAdminQuotaConfigRequest,
    UpdateAdminRenderingConfigRequest,
)

CONFIG_KEY_QUOTA = "quota"
CONFIG_KEY_RENDERING = "rendering"
CONFIG_KEY_FEATURE_FLAGS = "feature_flags"
CONFIG_KEY_AI_PROVIDERS = "ai_providers"
CONFIG_KEY_KUJIALE = "kujiale"


class ProductionLocalOnlyConfigError(ValueError):
    pass


class AdminConfigService:
    def __init__(self, db_session: Session, settings: Settings) -> None:
        self.db_session = db_session
        self.settings = settings

    def get_quota_config(self) -> AdminQuotaConfig:
        return AdminQuotaConfig(**self._get_config_value(CONFIG_KEY_QUOTA))

    def update_quota_config(
        self,
        request: UpdateAdminQuotaConfigRequest,
        admin_user_id: str | None,
    ) -> AdminQuotaConfig:
        value = request.model_dump()
        self._upsert_config(CONFIG_KEY_QUOTA, value, admin_user_id)
        return AdminQuotaConfig(**value)

    def get_rendering_config(self) -> AdminRenderingConfig:
        return AdminRenderingConfig(**self._get_config_value(CONFIG_KEY_RENDERING))

    def update_rendering_config(
        self,
        request: UpdateAdminRenderingConfigRequest,
        admin_user_id: str | None,
    ) -> AdminRenderingConfig:
        value = {
            **self._get_config_value(CONFIG_KEY_RENDERING),
            **request.model_dump(exclude_none=True),
        }
        self._validate_production_safe_config(CONFIG_KEY_RENDERING, value)
        self._upsert_config(CONFIG_KEY_RENDERING, value, admin_user_id)
        return AdminRenderingConfig(**value)

    def get_feature_flags_config(self) -> AdminFeatureFlagsConfig:
        return AdminFeatureFlagsConfig(**self._get_config_value(CONFIG_KEY_FEATURE_FLAGS))

    def update_feature_flags_config(
        self,
        request: UpdateAdminFeatureFlagsConfigRequest,
        admin_user_id: str | None,
    ) -> AdminFeatureFlagsConfig:
        value = {
            **self._get_config_value(CONFIG_KEY_FEATURE_FLAGS),
            **request.model_dump(exclude_none=True),
        }
        self._upsert_config(CONFIG_KEY_FEATURE_FLAGS, value, admin_user_id)
        return AdminFeatureFlagsConfig(**value)

    def get_ai_provider_config(self) -> AdminAiProviderConfig:
        return self._build_ai_provider_config(
            self._get_config_value(CONFIG_KEY_AI_PROVIDERS)
        )

    def update_ai_provider_config(
        self,
        request: UpdateAdminAiProviderConfigRequest,
        admin_user_id: str | None,
    ) -> AdminAiProviderConfig:
        value = {
            **self._get_config_value(CONFIG_KEY_AI_PROVIDERS),
            **request.model_dump(exclude_none=True, exclude={"api_key"}),
        }
        if request.api_key is not None:
            value["api_key"] = _normalize_secret(request.api_key)
        self._validate_production_safe_config(CONFIG_KEY_AI_PROVIDERS, value)
        self._upsert_config(CONFIG_KEY_AI_PROVIDERS, value, admin_user_id)
        return self._build_ai_provider_config(value)

    def test_ai_provider_connection(self) -> ProviderConnectionTestResult:
        value = self._get_config_value(CONFIG_KEY_AI_PROVIDERS)
        mode = value["ai_renderer_mode"]
        if mode == "mock":
            return ProviderConnectionTestResult(
                provider=CONFIG_KEY_AI_PROVIDERS,
                success=True,
                message="mock mode connection is ready",
            )
        if not _secret_configured(value.get("api_key")):
            return ProviderConnectionTestResult(
                provider=CONFIG_KEY_AI_PROVIDERS,
                success=False,
                message="openai api key is not configured",
            )
        return ProviderConnectionTestResult(
            provider=CONFIG_KEY_AI_PROVIDERS,
            success=True,
            message="openai configuration is ready; no external network request was made",
        )

    def get_kujiale_config(self) -> AdminKujialeConfig:
        return self._build_kujiale_config(self._get_config_value(CONFIG_KEY_KUJIALE))

    def update_kujiale_config(
        self,
        request: UpdateAdminKujialeConfigRequest,
        admin_user_id: str | None,
    ) -> AdminKujialeConfig:
        value = {
            **self._get_config_value(CONFIG_KEY_KUJIALE),
            **request.model_dump(exclude_none=True, exclude={"app_secret"}),
        }
        if request.app_key is not None:
            value["app_key"] = _normalize_secret(request.app_key)
        if request.app_secret is not None:
            value["app_secret"] = _normalize_secret(request.app_secret)
        self._validate_production_safe_config(CONFIG_KEY_KUJIALE, value)
        self._upsert_config(CONFIG_KEY_KUJIALE, value, admin_user_id)
        return self._build_kujiale_config(value)

    def test_kujiale_connection(self) -> ProviderConnectionTestResult:
        value = self._get_config_value(CONFIG_KEY_KUJIALE)
        mode = value["kujiale_mode"]
        if mode == "mock":
            return ProviderConnectionTestResult(
                provider=CONFIG_KEY_KUJIALE,
                success=True,
                message="mock mode connection is ready",
            )
        if not _secret_configured(value.get("app_key")):
            return ProviderConnectionTestResult(
                provider=CONFIG_KEY_KUJIALE,
                success=False,
                message="kujiale app key is not configured",
            )
        if not _secret_configured(value.get("app_secret")):
            return ProviderConnectionTestResult(
                provider=CONFIG_KEY_KUJIALE,
                success=False,
                message="kujiale app secret is not configured",
            )
        return ProviderConnectionTestResult(
            provider=CONFIG_KEY_KUJIALE,
            success=True,
            message="kujiale configuration is ready; no external network request was made",
        )

    def _get_config_value(self, key: str) -> dict[str, Any]:
        config = self._find_config(key)
        if config is None:
            return self._get_default_value(key)
        return {**self._get_default_value(key), **config.value_json}

    def _upsert_config(
        self,
        key: str,
        value: dict[str, Any],
        admin_user_id: str | None,
    ) -> db_models.AdminConfig:
        config = self._find_config(key)
        if config is None:
            config = db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key=key,
                value_json=value,
                updated_by_admin_user_id=admin_user_id,
            )
            self.db_session.add(config)
        else:
            config.value_json = value
            config.updated_by_admin_user_id = admin_user_id
        self.db_session.flush()
        return config

    def _find_config(self, key: str) -> db_models.AdminConfig | None:
        return self.db_session.scalar(
            select(db_models.AdminConfig).where(
                db_models.AdminConfig.tenant_id == DEFAULT_TENANT_ID,
                db_models.AdminConfig.key == key,
            )
        )

    def _get_default_value(self, key: str) -> dict[str, Any]:
        if key == CONFIG_KEY_QUOTA:
            return {"daily_free_quota": self.settings.daily_free_quota}
        if key == CONFIG_KEY_RENDERING:
            return {
                "render_job_queue_backend": self.settings.render_job_queue_backend,
                "ai_renderer_mode": self.settings.ai_renderer_mode,
                "render_job_expire_after_minutes": self.settings.render_job_expire_after_minutes,
                "render_job_expiry_check_interval_seconds": (
                    self.settings.render_job_expiry_check_interval_seconds
                ),
            }
        if key == CONFIG_KEY_FEATURE_FLAGS:
            return {
                "consult_lead_enabled": True,
                "render_retry_enabled": True,
                "wechat_subscribe_message_enabled": (
                    self.settings.wechat_subscribe_message_enabled
                ),
            }
        if key == CONFIG_KEY_AI_PROVIDERS:
            return {
                "ai_renderer_mode": self.settings.ai_renderer_mode,
                "openai_base_url": self.settings.openai_base_url,
                "openai_image_model": self.settings.openai_image_model,
                "openai_image_size": self.settings.openai_image_size,
                "openai_image_quality": self.settings.openai_image_quality,
                "openai_image_output_format": self.settings.openai_image_output_format,
                "openai_request_timeout_seconds": (
                    self.settings.openai_request_timeout_seconds
                ),
                "api_key": _normalize_secret(self.settings.openai_api_key),
            }
        if key == CONFIG_KEY_KUJIALE:
            return {
                "kujiale_mode": (
                    "mock" if self.settings.kujiale_mode == "mock" else "real"
                ),
                "app_key": None,
                "app_secret": None,
            }
        raise ValueError(f"Unknown admin config key: {key}")

    def _build_ai_provider_config(self, value: dict[str, Any]) -> AdminAiProviderConfig:
        return AdminAiProviderConfig(
            **{
                key: value[key]
                for key in [
                    "ai_renderer_mode",
                    "openai_base_url",
                    "openai_image_model",
                    "openai_image_size",
                    "openai_image_quality",
                    "openai_image_output_format",
                    "openai_request_timeout_seconds",
                ]
            },
            api_key_configured=_secret_configured(value.get("api_key")),
        )

    def _build_kujiale_config(self, value: dict[str, Any]) -> AdminKujialeConfig:
        return AdminKujialeConfig(
            kujiale_mode=value["kujiale_mode"],
            app_key_configured=_secret_configured(value.get("app_key")),
            app_secret_configured=_secret_configured(value.get("app_secret")),
        )

    def _validate_production_safe_config(self, key: str, value: dict[str, Any]) -> None:
        if self.settings.environment != "production":
            return

        if (
            key == CONFIG_KEY_RENDERING
            and value.get("render_job_queue_backend") in {"noop", "inline"}
        ):
            raise ProductionLocalOnlyConfigError(
                "production environment does not allow local rendering queue backends"
            )
        if key == CONFIG_KEY_RENDERING and value.get("ai_renderer_mode") == "mock":
            raise ProductionLocalOnlyConfigError(
                "production environment does not allow mock AI renderer mode"
            )
        if key == CONFIG_KEY_AI_PROVIDERS and value.get("ai_renderer_mode") == "mock":
            raise ProductionLocalOnlyConfigError(
                "production environment does not allow mock AI renderer mode"
            )
        if key == CONFIG_KEY_KUJIALE and value.get("kujiale_mode") == "mock":
            raise ProductionLocalOnlyConfigError(
                "production environment does not allow mock Kujiale mode"
            )


def _normalize_secret(secret: str | None) -> str | None:
    if secret is None:
        return None
    normalized = secret.strip()
    return normalized or None


def _secret_configured(secret: Any) -> bool:
    return isinstance(secret, str) and bool(secret.strip())
