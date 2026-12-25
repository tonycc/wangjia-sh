from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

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
    render_quality_model_name: str
    render_quality_q0_mode: Literal["enforce"]
    render_quality_q1_mode: Literal["enforce"]
    render_quality_q2_mode: Literal["off", "shadow", "enforce"]
    render_quality_q3_mode: Literal["off", "shadow", "enforce"]
    render_style_reference_mode: Literal["dual_fallback", "required"]
    render_recovery_mode: Literal["off", "plan_only", "execute"]
    render_recovery_policy_version: str
    render_recovery_max_generation_attempts: int
    render_recovery_max_repair_attempts: int
    render_recovery_max_total_cost_fen: int
    render_recovery_deadline_seconds: int
    render_recovery_quality_admission_decision: Literal["UNSET", "GO", "EXTEND", "NO_GO"]
    render_recovery_quality_admission_record_hash: str
    render_recovery_quality_policy_hash: str
    render_recovery_quality_model_config_hash: str
    render_repair_model_name: str
    render_backup_model_name: str
    customized_fields: list[str]


class UpdateAdminRenderingConfigRequest(BaseModel):
    render_job_expire_after_minutes: int | None = None
    render_job_expiry_check_interval_seconds: int | None = None
    # Q3 独立质量模型名；空字符串=关闭后续 VLM shadow，不影响主渲染。
    render_quality_model_name: str | None = None
    render_quality_q2_mode: Literal["off", "shadow", "enforce"] | None = None
    render_quality_q3_mode: Literal["off", "shadow", "enforce"] | None = None
    render_style_reference_mode: Literal["dual_fallback", "required"] | None = None
    render_recovery_mode: Literal["off", "plan_only", "execute"] | None = None
    render_recovery_policy_version: str | None = None
    render_recovery_max_generation_attempts: int | None = None
    render_recovery_max_repair_attempts: int | None = None
    render_recovery_max_total_cost_fen: int | None = None
    render_recovery_deadline_seconds: int | None = None
    render_recovery_quality_admission_decision: (
        Literal["UNSET", "GO", "EXTEND", "NO_GO"] | None
    ) = None
    render_recovery_quality_admission_record_hash: str | None = None
    render_recovery_quality_policy_hash: str | None = None
    render_recovery_quality_model_config_hash: str | None = None
    render_repair_model_name: str | None = None
    render_backup_model_name: str | None = None


class AdminFeatureFlagsConfig(BaseModel):
    consult_lead_enabled: bool
    render_retry_enabled: bool
    wechat_subscribe_message_enabled: bool
    customized_fields: list[str]


class UpdateAdminFeatureFlagsConfigRequest(BaseModel):
    consult_lead_enabled: bool | None = None
    render_retry_enabled: bool | None = None
    wechat_subscribe_message_enabled: bool | None = None


class AdminKujialeConfig(BaseModel):
    kujiale_mode: str
    app_key_configured: bool
    app_key_masked: str
    app_secret_configured: bool
    app_secret_masked: str
    customized_fields: list[str]


class UpdateAdminKujialeConfigRequest(BaseModel):
    kujiale_mode: Literal["mock", "real"] | None = None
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


class AdminSmsConfig(BaseModel):
    plan_web_enabled: bool
    plan_web_sms_daily_limit: int
    plan_web_sms_region: str
    plan_web_sms_sdk_app_id: str | None
    plan_web_sms_sign_name: str | None
    plan_web_sms_template_id: str | None
    plan_web_captcha_app_id: int | None
    tencent_secret_id_configured: bool
    tencent_secret_id_masked: str
    tencent_secret_key_configured: bool
    tencent_secret_key_masked: str
    captcha_app_secret_key_configured: bool
    captcha_app_secret_key_masked: str
    customized_fields: list[str]


class UpdateAdminSmsConfigRequest(BaseModel):
    plan_web_enabled: bool | None = None
    plan_web_sms_daily_limit: int | None = Field(default=None, ge=1)
    plan_web_sms_region: str | None = None
    plan_web_tencent_secret_id: str | None = None
    plan_web_tencent_secret_key: str | None = None
    plan_web_sms_sdk_app_id: str | None = None
    plan_web_sms_sign_name: str | None = None
    plan_web_sms_template_id: str | None = None
    plan_web_captcha_app_id: int | None = Field(default=None, ge=0)
    plan_web_captcha_app_secret_key: str | None = None


class ProviderConnectionTestResult(BaseModel):
    provider: str
    success: bool
    message: str


class ResetConfigFieldsRequest(BaseModel):
    fields: list[str]
