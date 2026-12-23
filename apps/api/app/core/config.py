import time
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULTS = {
    "jwt_secret_key": "local-dev-jwt-secret-change-in-production",
    "phone_hash_secret": "local-phone-hash-secret",
}

_PLAN_WEB_REQUIRED = (
    "plan_web_tencent_secret_id",
    "plan_web_tencent_secret_key",
    "plan_web_sms_sdk_app_id",
    "plan_web_sms_sign_name",
    "plan_web_sms_template_id",
    "plan_web_captcha_app_id",
    "plan_web_captcha_app_secret_key",
)


class Settings(BaseSettings):
    environment: Literal["local", "production"] = "local"
    database_url: str = "postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
    redis_url: str = "redis://127.0.0.1:16379/0"
    render_job_queue_backend: Literal["celery"] = "celery"
    object_storage_backend: Literal["s3"] = "s3"
    object_storage_bucket: str = "ai-interior-local"
    object_storage_endpoint_url: str | None = None
    object_storage_public_base_url: str | None = None
    object_storage_region: str = "us-east-1"
    public_api_base_url: str | None = None  # 用于构造 storage 代理 URL 回退
    object_storage_access_key_id: str | None = None
    object_storage_secret_access_key: str | None = None
    # S3 寻址风格:None=boto3 auto(MinIO/本地走 path-style);腾讯云 COS 禁 path-style 须设 "virtual"
    object_storage_addressing_style: str | None = None
    # 设计模型源文件与派生产物可独立落到私有 COS；未配置 bucket 时兼容复用通用存储。
    # 独立配置避免为了模型链路迁移其他历史 MinIO 对象。
    design_model_storage_bucket: str | None = None
    design_model_storage_endpoint_url: str | None = None
    design_model_storage_region: str | None = None
    design_model_storage_access_key_id: str | None = None
    design_model_storage_secret_access_key: str | None = None
    design_model_storage_addressing_style: str | None = None
    kujiale_mode: Literal["mock", "real"] = "mock"
    kujiale_app_key: str | None = None
    kujiale_app_secret: str | None = None
    kujiale_appuid: str | None = None
    render_job_expire_after_minutes: int = 30
    render_job_expiry_check_interval_seconds: int = 300
    # 场景租约时长(OPT1-5):须 > 单次 AI 调用最大超时(默认 300s)+ 余量;同时用作 per-job
    # Redis 锁 TTL。watchdog 在租约到期 + grace 后回收卡住的 RENDERING 场景。
    render_scene_lease_seconds: int = 420
    render_scene_lease_grace_seconds: int = 60
    # 精修模型名(OPT4-5 双模型串联):指向已配置模型的 name;空=单模型(现状)。非空则主模型
    # 出结构准底图后,由该模型 img2img 精修补美学。回退零风险:清空即回单模型。
    # Q3 独立质量模型名；空=当前 job 不投递 VLM shadow，主渲染不受影响。
    render_quality_model_name: str = ""
    # Q0/Q1 为输入一致性与文件完整性硬闸，不开放关闭。Q2/Q3 默认仅记录，
    # 避免未校准的伪影/语义误判阻断交付或触发额外修复/重生成调用。
    render_quality_q2_mode: Literal["off", "shadow", "enforce"] = "shadow"
    render_quality_q3_mode: Literal["off", "shadow", "enforce"] = "shadow"
    # R5 风格参考图策略：dual_fallback=无合格资产时冻结双图配方；
    # required=无合格资产时在建单冻结阶段失败，绝不进入付费调用。
    render_style_reference_mode: Literal["dual_fallback", "required"] = "dual_fallback"
    # M4-5 在线闸：验收后默认打开。true 时新任务冻结 control-renderer-v6
    # （ai_control 真几何 + appearance_ref）；设 false 可回退冻结 v5（footprint）。
    control_renderer_v6_enabled: bool = True
    # M4-7 在线闸：验收后默认打开。v6 与 v7 同时打开时新任务冻 control-renderer-v7
    # （v6 + depth/normal/silhouette）。回退 v6 设 false；v6 关掉时即使 v7 打开也冻 v5。
    control_renderer_v7_enabled: bool = True
    # 阶段 C 自动恢复。默认 off；execute 仅允许在质量准入、预算与模型契约齐备时建单。
    render_recovery_mode: Literal["off", "plan_only", "execute"] = "off"
    render_recovery_policy_version: str = "recovery-v1"
    render_recovery_max_generation_attempts: int = 2
    render_recovery_max_repair_attempts: int = 1
    render_recovery_max_total_cost_fen: int = 0
    render_recovery_deadline_seconds: int = 0
    render_recovery_quality_admission_decision: Literal["UNSET", "GO", "EXTEND", "NO_GO"] = (
        "EXTEND"
    )
    render_recovery_quality_admission_record_hash: str = ""
    render_recovery_quality_policy_hash: str = ""
    render_recovery_quality_model_config_hash: str = ""
    render_repair_model_name: str = ""
    render_backup_model_name: str = ""
    # OPT3-1 空白/纯色图检测:产出图灰度像素方差 < min_variance,或单一颜色占比
    # > max_single_color_ratio → 判无效图(空白/纯色),场景失败。阈值保守,只拦几乎纯色。
    render_blank_image_min_variance: float = 16.0
    render_blank_image_max_single_color_ratio: float = 0.92
    # 安全出口(SSRF):AI 模型端点/出站请求是否放行解析到内网/保留 IP。默认 False=保持防护;
    # 仅在可信网络(如云内网 DNS 把合法模型域名解析到内网 IP)的机器上由运维经环境变量显式打开。
    # 故意 env-only、不进 admin 可覆盖配置——admin 权限不应能自行放开 SSRF 防护。
    ai_model_allow_private_ips: bool = False
    outbox_dispatch_interval_seconds: int = 60
    outbox_max_attempts: int = 10
    daily_free_quota: int = 1
    admin_local_username: str = "local-admin"
    admin_local_password: str | None = None
    admin_local_display_name: str = "本地管理员"
    phone_hash_secret: str = "local-phone-hash-secret"
    config_encryption_key: str | None = None
    # 小程序（C 端）默认对接的目标租户（可填 tenants.id 或 tenants.code；默认 system_default）。
    miniapp_tenant_id: str = "system_default"
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_subscribe_message_enabled: bool = False
    wechat_subscribe_template_render_done: str | None = None
    consult_lead_enabled: bool = True
    render_retry_enabled: bool = True
    # OPT3-2:单场景手动重试次数上限,retry_count 达此值即拒绝(明确原因),防无限重试
    render_scene_max_retries: int = 3
    jwt_secret_key: str = "local-dev-jwt-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30
    # C 端小程序会话 token 有效期,与小程序端本地 7 天会话 TTL 对齐
    wechat_session_token_expire_minutes: int = 7 * 24 * 60
    # C 端户型编辑网站；关闭时 /api/v1/plan-web 整组接口返回 404。
    plan_web_enabled: bool = False
    # 决定家具目录和酷家乐账号，可填 tenants.id 或 tenants.code；不填则与小程序共用。
    plan_web_tenant_id: str | None = None
    # 搜小区、搜户型与导入新户型的限制；拿到酷家乐实际配额后再调整。
    plan_web_search_user_minute_limit: int = Field(default=30, ge=1)
    plan_web_search_site_minute_limit: int = Field(default=600, ge=1)
    plan_web_import_user_daily_limit: int = Field(default=10, ge=1)
    plan_web_import_site_daily_limit: int = Field(default=500, ge=1)
    plan_web_session_expire_days: int = Field(default=30, ge=1, le=90)
    # 全站每天发送的验证码上限，达到后只影响新登录。
    plan_web_sms_daily_limit: int = Field(default=2000, ge=1)
    plan_web_tencent_secret_id: str | None = None
    plan_web_tencent_secret_key: str | None = None
    plan_web_sms_region: str = "ap-guangzhou"
    plan_web_sms_sdk_app_id: str | None = None
    plan_web_sms_sign_name: str | None = None
    # 模板正文只能有一个变量：验证码。
    plan_web_sms_template_id: str | None = None
    plan_web_captcha_app_id: int | None = None
    plan_web_captcha_app_secret_key: str | None = None
    storage_url_expire_seconds: int = 24 * 3600
    cors_allowed_origins: str = "http://localhost:5173,http://localhost:5174"
    # Design-model derivation runs in a dedicated CPU-only worker image/queue.
    model_derivation_blender_executable: str = "/opt/blender/blender"
    model_derivation_converter_script: str = "/app/infra/model-derivation/convert_fbx.py"
    model_derivation_workspace_root: str = "/var/tmp/model-derivation"
    model_derivation_timeout_seconds: int = Field(default=1200, ge=60, le=7200)
    model_derivation_stale_after_seconds: int = Field(default=1800, ge=120, le=10800)
    model_derivation_min_free_bytes: int = Field(default=3 * 1024 * 1024 * 1024, ge=0)
    model_derivation_max_attempts: int = Field(default=3, ge=1, le=10)
    model_derivation_dispatch_interval_seconds: int = Field(default=60, ge=10, le=3600)
    model_derivation_dispatch_batch_size: int = Field(default=50, ge=1, le=500)

    style_cover_gc_interval_seconds: int = Field(default=3600, ge=300, le=86400)

    # `.env` 中已移除的旧渲染变量不参与加载，显式传入的未知配置仍须报错。
    model_config = SettingsConfigDict(
        env_prefix="AI_INTERIOR_",
        env_file=".env",
        dotenv_filtering="only_existing",
    )

    @field_validator("miniapp_tenant_id", mode="before")
    @classmethod
    def _normalize_miniapp_tenant_id(cls, value: object) -> object:
        if value is None:
            return "system_default"
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or "system_default"
        return value

    @model_validator(mode="after")
    def _reject_insecure_defaults_in_production(self) -> "Settings":
        if self.model_derivation_stale_after_seconds < (
            self.model_derivation_timeout_seconds + 300
        ):
            raise ValueError(
                "model_derivation_stale_after_seconds must be at least "
                "model_derivation_timeout_seconds + 300"
            )
        if self.environment != "production":
            return self
        model_storage_fields = {
            "design_model_storage_bucket": self.design_model_storage_bucket,
            "design_model_storage_endpoint_url": self.design_model_storage_endpoint_url,
            "design_model_storage_region": self.design_model_storage_region,
            "design_model_storage_access_key_id": self.design_model_storage_access_key_id,
            "design_model_storage_secret_access_key": self.design_model_storage_secret_access_key,
            "design_model_storage_addressing_style": self.design_model_storage_addressing_style,
        }
        if any(model_storage_fields.values()) and not all(model_storage_fields.values()):
            missing = sorted(key for key, value in model_storage_fields.items() if not value)
            raise ValueError(
                "Production design-model storage configuration is incomplete: "
                f"{', '.join(missing)}"
            )
        if self.plan_web_enabled:
            missing = [name for name in _PLAN_WEB_REQUIRED if not getattr(self, name)]
            if missing:
                raise ValueError(
                    f"Production plan-web configuration is incomplete: {', '.join(missing)}"
                )
        bad = [k for k, v in _INSECURE_DEFAULTS.items() if getattr(self, k) == v]
        if bad:
            raise ValueError(
                f"Production requires explicit secrets for: {', '.join(bad)}. "
                f"Set them via environment variables (AI_INTERIOR_ prefix)."
            )
        return self


_settings_cache: tuple[float, Settings] | None = None
_SETTINGS_CACHE_TTL = 5.0  # seconds — short enough to pick up .env changes quickly


def get_settings() -> Settings:
    global _settings_cache
    now = time.monotonic()
    if _settings_cache is not None and now - _settings_cache[0] < _SETTINGS_CACHE_TTL:
        return _settings_cache[1]
    s = Settings()
    _settings_cache = (now, s)
    return s


def _clear_settings_cache() -> None:
    global _settings_cache
    _settings_cache = None


get_settings.cache_clear = _clear_settings_cache  # type: ignore[attr-defined]
