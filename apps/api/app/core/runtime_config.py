import time
from dataclasses import dataclass
from threading import Lock

from sqlalchemy import select

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.tenancy import resolve_miniapp_tenant_context
from app.db import models as db_models


@dataclass(frozen=True)
class ManagedField:
    name: str  # 既是 Settings 的属性名,也是 AdminConfig.value_json 里的键名
    secret: bool = False


# admin group key（与 AdminConfig.key 一致） -> 该组可被 DB 覆盖的字段
MANAGED_CONFIG: dict[str, list[ManagedField]] = {
    "quota": [ManagedField("daily_free_quota")],
    "rendering": [
        ManagedField("render_job_expire_after_minutes"),
        ManagedField("render_job_expiry_check_interval_seconds"),
        ManagedField("render_quality_model_name"),
        ManagedField("render_quality_q2_mode"),
        ManagedField("render_quality_q3_mode"),
        ManagedField("render_style_reference_mode"),
        ManagedField("render_recovery_mode"),
        ManagedField("render_recovery_policy_version"),
        ManagedField("render_recovery_max_generation_attempts"),
        ManagedField("render_recovery_max_repair_attempts"),
        ManagedField("render_recovery_max_total_cost_fen"),
        ManagedField("render_recovery_deadline_seconds"),
        ManagedField("render_recovery_quality_admission_decision"),
        ManagedField("render_recovery_quality_admission_record_hash"),
        ManagedField("render_recovery_quality_policy_hash"),
        ManagedField("render_recovery_quality_model_config_hash"),
        ManagedField("render_repair_model_name"),
        ManagedField("render_backup_model_name"),
    ],
    "feature_flags": [
        ManagedField("consult_lead_enabled"),
        ManagedField("render_retry_enabled"),
        ManagedField("wechat_subscribe_message_enabled"),
    ],
    "kujiale": [
        ManagedField("kujiale_mode"),
        ManagedField("kujiale_app_key", secret=True),
        ManagedField("kujiale_app_secret", secret=True),
        ManagedField("kujiale_appuid"),
    ],
    "wechat": [
        ManagedField("wechat_app_id"),
        ManagedField("wechat_app_secret", secret=True),
        ManagedField("wechat_subscribe_template_render_done"),
    ],
    "sms": [
        ManagedField("plan_web_enabled"),
        ManagedField("plan_web_sms_daily_limit"),
        ManagedField("plan_web_sms_region"),
        ManagedField("plan_web_tencent_secret_id", secret=True),
        ManagedField("plan_web_tencent_secret_key", secret=True),
        ManagedField("plan_web_sms_sdk_app_id"),
        ManagedField("plan_web_sms_sign_name"),
        ManagedField("plan_web_sms_template_id"),
        ManagedField("plan_web_captcha_app_id"),
        ManagedField("plan_web_captcha_app_secret_key", secret=True),
    ],
}

_TTL_SECONDS = 30.0
_cache: dict[str, tuple[float, Settings]] = {}
_lock = Lock()


def _load_overrides(db, tenant_id: str) -> dict:
    rows = db.scalars(
        select(db_models.AdminConfig).where(db_models.AdminConfig.tenant_id == tenant_id)
    ).all()
    by_key = {row.key: (row.value_json or {}) for row in rows}
    overrides: dict = {}
    for group, fields in MANAGED_CONFIG.items():
        stored = by_key.get(group) or {}
        for field in fields:
            raw = stored.get(field.name)
            if raw is None:
                continue
            if field.secret:
                try:
                    overrides[field.name] = secret_crypto.decrypt(raw)
                except Exception:
                    log_event("config.secret.decrypt_failed", field=field.name)
                    continue
            else:
                overrides[field.name] = raw
    return overrides


def get_effective_config(
    db, tenant_id: str | None = None, base_settings: Settings | None = None
) -> Settings:
    base = base_settings if base_settings is not None else get_settings()
    resolved_tenant_id = (
        tenant_id
        if tenant_id is not None
        else resolve_miniapp_tenant_context(db, base).tenant_id
    )
    use_cache = base_settings is None
    now = time.monotonic()
    if use_cache:
        with _lock:
            cached = _cache.get(resolved_tenant_id)
            if cached and now - cached[0] < _TTL_SECONDS:
                return cached[1]
    try:
        overrides = _load_overrides(db, resolved_tenant_id)
    except Exception:
        return base  # DB 不可用 → 回退 env（不缓存，下次重试）
    effective = base.model_copy(update=overrides) if overrides else base
    if use_cache:
        with _lock:
            _cache[resolved_tenant_id] = (now, effective)
    return effective


def invalidate_cache(tenant_id: str | None = None) -> None:
    with _lock:
        if tenant_id is None:
            _cache.clear()
        else:
            _cache.pop(tenant_id, None)
