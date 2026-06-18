from __future__ import annotations

from pydantic import BaseModel

from app.domains.leads.schemas import ConsultLead
from app.domains.rendering.schemas import RenderJob


class DashboardSummary(BaseModel):
    task_counts: dict[str, int]
    failed_scene_count: int
    enabled_style_count: int
    lead_counts: dict[str, int]
    api_health: dict[str, str]
    recent_render_jobs: list[RenderJob]
    recent_leads: list[ConsultLead]


# ---------------------------------------------------------------------------
# Admin Config schemas
# ---------------------------------------------------------------------------

class AdminQuotaConfig(BaseModel):
    daily_free_quota: int
    customized_fields: list[str]


class UpdateAdminQuotaConfigRequest(BaseModel):
    daily_free_quota: int | None = None


class AdminRenderingConfig(BaseModel):
    render_job_queue_backend: str
    render_job_expire_after_minutes: int
    render_job_expiry_check_interval_seconds: int
    customized_fields: list[str]


class UpdateAdminRenderingConfigRequest(BaseModel):
    render_job_expire_after_minutes: int | None = None
    render_job_expiry_check_interval_seconds: int | None = None


class AdminFeatureFlagsConfig(BaseModel):
    consult_lead_enabled: bool
    render_retry_enabled: bool
    wechat_subscribe_message_enabled: bool
    customized_fields: list[str]


class UpdateAdminFeatureFlagsConfigRequest(BaseModel):
    consult_lead_enabled: bool | None = None
    render_retry_enabled: bool | None = None
    wechat_subscribe_message_enabled: bool | None = None


class AdminAiProviderConfig(BaseModel):
    ai_render_provider: str
    openai_base_url: str
    openai_image_model: str
    openai_image_size: str
    openai_image_quality: str
    openai_image_output_format: str
    openai_request_timeout_seconds: int
    api_key_configured: bool
    api_key_masked: str
    wanxiang_endpoint: str
    wanxiang_model: str
    wanxiang_image_size: str
    wanxiang_request_timeout_seconds: int
    wanxiang_api_key_configured: bool
    wanxiang_api_key_masked: str
    customized_fields: list[str]


class UpdateAdminAiProviderConfigRequest(BaseModel):
    ai_render_provider: str | None = None
    openai_base_url: str | None = None
    openai_image_model: str | None = None
    openai_image_size: str | None = None
    openai_image_quality: str | None = None
    openai_image_output_format: str | None = None
    openai_request_timeout_seconds: int | None = None
    api_key: str | None = None
    wanxiang_endpoint: str | None = None
    wanxiang_model: str | None = None
    wanxiang_image_size: str | None = None
    wanxiang_request_timeout_seconds: int | None = None
    wanxiang_api_key: str | None = None


class AdminKujialeConfig(BaseModel):
    kujiale_mode: str
    app_key_configured: bool
    app_key_masked: str
    app_secret_configured: bool
    app_secret_masked: str
    customized_fields: list[str]


class UpdateAdminKujialeConfigRequest(BaseModel):
    kujiale_mode: str | None = None
    app_key: str | None = None
    app_secret: str | None = None


class AdminWechatConfig(BaseModel):
    wechat_app_id: str | None
    wechat_subscribe_template_render_done: str | None
    app_secret_configured: bool
    app_secret_masked: str
    customized_fields: list[str]


class UpdateAdminWechatConfigRequest(BaseModel):
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_subscribe_template_render_done: str | None = None


class ProviderConnectionTestResult(BaseModel):
    provider: str
    success: bool
    message: str


class ResetConfigFieldsRequest(BaseModel):
    fields: list[str]
