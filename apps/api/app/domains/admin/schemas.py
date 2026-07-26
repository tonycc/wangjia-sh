from __future__ import annotations

from typing import Literal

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
    render_control_map_style: str
    render_refiner_model_name: str
    render_quality_model_name: str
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
    render_furniture_control_style: str
    customized_fields: list[str]


class UpdateAdminRenderingConfigRequest(BaseModel):
    render_job_expire_after_minutes: int | None = None
    render_job_expiry_check_interval_seconds: int | None = None
    render_control_map_style: Literal["lineart", "semantic", "solid"] | None = None
    # 精修模型名(OPT4-5):空字符串=关闭双模型串联,回单模型
    render_refiner_model_name: str | None = None
    # Q3 独立质量模型名；空字符串=关闭后续 VLM shadow，不影响主渲染。
    render_quality_model_name: str | None = None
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
    # 家具体块进控制图(LI-4):none=关闭|wireframe(产线配方)等,仅 solid 生效
    render_furniture_control_style: (
        Literal["none", "footprint", "wireframe", "filled"] | None
    ) = None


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


class ProviderConnectionTestResult(BaseModel):
    provider: str
    success: bool
    message: str


class ResetConfigFieldsRequest(BaseModel):
    fields: list[str]
