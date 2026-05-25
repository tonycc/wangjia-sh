from typing import Literal

from pydantic import BaseModel, Field

RenderJobQueueBackend = Literal["noop", "inline", "celery"]
AiRendererMode = Literal["mock", "openai"]
OpenAIImageOutputFormat = Literal["jpeg", "png", "webp"]
KujialeMode = Literal["mock", "real"]


class AdminQuotaConfig(BaseModel):
    daily_free_quota: int = Field(ge=0, le=20)


class UpdateAdminQuotaConfigRequest(BaseModel):
    daily_free_quota: int = Field(ge=0, le=20)


class AdminRenderingConfig(BaseModel):
    render_job_queue_backend: RenderJobQueueBackend
    ai_renderer_mode: AiRendererMode
    render_job_expire_after_minutes: int = Field(ge=5, le=240)
    render_job_expiry_check_interval_seconds: int = Field(ge=30, le=3600)


class UpdateAdminRenderingConfigRequest(BaseModel):
    render_job_queue_backend: RenderJobQueueBackend | None = None
    ai_renderer_mode: AiRendererMode | None = None
    render_job_expire_after_minutes: int | None = Field(default=None, ge=5, le=240)
    render_job_expiry_check_interval_seconds: int | None = Field(default=None, ge=30, le=3600)


class AdminFeatureFlagsConfig(BaseModel):
    consult_lead_enabled: bool
    render_retry_enabled: bool
    wechat_subscribe_message_enabled: bool


class UpdateAdminFeatureFlagsConfigRequest(BaseModel):
    consult_lead_enabled: bool | None = None
    render_retry_enabled: bool | None = None
    wechat_subscribe_message_enabled: bool | None = None


class AdminAiProviderConfig(BaseModel):
    ai_renderer_mode: AiRendererMode
    openai_base_url: str
    openai_image_model: str
    openai_image_size: str
    openai_image_quality: str
    openai_image_output_format: OpenAIImageOutputFormat
    openai_request_timeout_seconds: float = Field(gt=0, le=600)
    api_key_configured: bool


class UpdateAdminAiProviderConfigRequest(BaseModel):
    ai_renderer_mode: AiRendererMode | None = None
    openai_base_url: str | None = None
    openai_image_model: str | None = None
    openai_image_size: str | None = None
    openai_image_quality: str | None = None
    openai_image_output_format: OpenAIImageOutputFormat | None = None
    openai_request_timeout_seconds: float | None = Field(default=None, gt=0, le=600)
    api_key: str | None = None


class AdminKujialeConfig(BaseModel):
    kujiale_mode: KujialeMode
    app_key_configured: bool
    app_secret_configured: bool


class UpdateAdminKujialeConfigRequest(BaseModel):
    kujiale_mode: KujialeMode | None = None
    app_key: str | None = None
    app_secret: str | None = None


class ProviderConnectionTestResult(BaseModel):
    provider: Literal["ai_providers", "kujiale"]
    success: bool
    message: str
