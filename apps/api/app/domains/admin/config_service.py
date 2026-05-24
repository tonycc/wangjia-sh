from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.admin.config_schemas import (
    AdminFeatureFlagsConfig,
    AdminQuotaConfig,
    AdminRenderingConfig,
    UpdateAdminFeatureFlagsConfigRequest,
    UpdateAdminQuotaConfigRequest,
    UpdateAdminRenderingConfigRequest,
)

CONFIG_KEY_QUOTA = "quota"
CONFIG_KEY_RENDERING = "rendering"
CONFIG_KEY_FEATURE_FLAGS = "feature_flags"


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
        raise ValueError(f"Unknown admin config key: {key}")
