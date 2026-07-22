import time
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULTS = {
    "jwt_secret_key": "local-dev-jwt-secret-change-in-production",
    "phone_hash_secret": "local-phone-hash-secret",
}


class Settings(BaseSettings):
    environment: Literal["local", "production"] = "local"
    database_url: str = "postgresql+psycopg://ai_interior:ai_interior@localhost:15432/ai_interior"
    redis_url: str = "redis://localhost:6379/0"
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
    # 控制图风格(OPT1-10):lineart(线框,现状默认)| semantic(语义平涂)| solid(L4 定稿);
    # 评测 AB 后运营切换
    render_control_map_style: Literal["lineart", "semantic", "solid"] = "lineart"
    # 精修模型名(OPT4-5 双模型串联):指向已配置模型的 name;空=单模型(现状)。非空则主模型
    # 出结构准底图后,由该模型 img2img 精修补美学。回退零风险:清空即回单模型。
    render_refiner_model_name: str = ""
    # 家具体块进控制图(LI-4 硬约束,spike 定稿 wireframe):none=不画(现状 OPT4-2 配方)|
    # footprint|wireframe(A 钳位、B 精修的产线配方)|filled。仅 solid 控制图生效;配非 none 则
    # 把求解布局(含用户覆盖)的家具体块叠加进控制图,配合双模型让家具摆位忠实到出图。
    render_furniture_control_style: Literal["none", "footprint", "wireframe", "filled"] = "none"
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
    wechat_app_id: str | None = None
    wechat_app_secret: str | None = None
    wechat_subscribe_message_enabled: bool = False
    wechat_subscribe_template_render_done: str | None = None
    consult_lead_enabled: bool = True
    render_retry_enabled: bool = True
    # COMPILER-001: 默认关闭的 preview 影子编译端点
    scene_compiler_preview_shadow_enabled: bool = False
    # RENDER-002: 默认关闭；显式 PBR task 入口也必须检查 tenant runtime flag。
    pbr_base_pipeline_enabled: bool = False
    # ROLLOUT-001: 租户级正式结果链路。仅影响之后创建的 RenderJob；具体路由值
    # 在任务创建时持久化冻结，不能由此运行时配置追溯改写。
    render_pipeline: Literal["ai", "pbr"] = "ai"
    # SHADOW-001: 双轨影子评测默认关闭。它与 PBR 能力开关同时为真才允许建 case/入队。
    shadow_dual_pipeline_enabled: bool = False
    # 独立 shadow-pbr worker 的部署并发与数据库背压上限；不得复用正式 render 并发。
    shadow_pbr_worker_concurrency: int = 1
    shadow_pbr_max_active_cases: int = 8
    # 无权威 PBR 终态 attempt 的 PBR_RUNNING case 超过该时长视为 worker 崩溃。
    shadow_pbr_worker_recovery_seconds: int = 600
    scene_renderer_mode: Literal["blender", "fake"] = "blender"
    scene_renderer_blender_path: str | None = None
    scene_renderer_blender_driver_path: str | None = None
    scene_renderer_timeout_seconds: int = 300
    scene_renderer_max_output_bytes: int = 512 * 1024 * 1024
    scene_renderer_concurrency: int = 1
    # OPT3-2:单场景手动重试次数上限,retry_count 达此值即拒绝(明确原因),防无限重试
    render_scene_max_retries: int = 3
    jwt_secret_key: str = "local-dev-jwt-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30
    # C 端小程序会话 token 有效期,与小程序端本地 7 天会话 TTL 对齐
    wechat_session_token_expire_minutes: int = 7 * 24 * 60
    storage_url_expire_seconds: int = 24 * 3600
    cors_allowed_origins: str = "http://localhost:5173,http://localhost:5174"

    model_config = SettingsConfigDict(env_prefix="AI_INTERIOR_", env_file=".env")

    @model_validator(mode="after")
    def _reject_insecure_defaults_in_production(self) -> "Settings":
        if self.shadow_pbr_worker_concurrency < 1:
            raise ValueError("shadow_pbr_worker_concurrency must be at least 1")
        if self.shadow_pbr_max_active_cases < 1:
            raise ValueError("shadow_pbr_max_active_cases must be at least 1")
        if self.shadow_pbr_worker_recovery_seconds < 1:
            raise ValueError("shadow_pbr_worker_recovery_seconds must be at least 1")
        if self.environment != "production":
            return self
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
