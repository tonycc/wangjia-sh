from typing import Literal

from pydantic import BaseModel, Field

RenderJobQueueBackend = Literal["noop", "inline", "celery"]
AiRendererMode = Literal["mock", "openai"]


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
