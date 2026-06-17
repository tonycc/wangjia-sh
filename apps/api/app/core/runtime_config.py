import time
from dataclasses import dataclass
from threading import Lock

from sqlalchemy import select

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


@dataclass(frozen=True)
class ManagedField:
    name: str  # 必须是 Settings 的属性名
    secret: bool = False
    stored_key: str | None = None  # AdminConfig.value_json 里的键名（默认同 name）


# admin group key（与 AdminConfig.key 一致） -> 该组可被 DB 覆盖的字段
MANAGED_CONFIG: dict[str, list[ManagedField]] = {
    "quota": [ManagedField("daily_free_quota")],
    "rendering": [
        ManagedField("render_job_expire_after_minutes"),
        ManagedField("render_job_expiry_check_interval_seconds"),
    ],
    "feature_flags": [
        ManagedField("consult_lead_enabled"),
        ManagedField("render_retry_enabled"),
        ManagedField("wechat_subscribe_message_enabled"),
    ],
    "ai_providers": [
        ManagedField("ai_render_provider"),
        ManagedField("openai_base_url"),
        ManagedField("openai_image_model"),
        ManagedField("openai_image_size"),
        ManagedField("openai_image_quality"),
        ManagedField("openai_image_output_format"),
        ManagedField("openai_request_timeout_seconds"),
        ManagedField("openai_api_key", secret=True, stored_key="api_key"),
        ManagedField("wanxiang_api_key", secret=True),
        ManagedField("wanxiang_endpoint"),
        ManagedField("wanxiang_model"),
        ManagedField("wanxiang_image_size"),
        ManagedField("wanxiang_request_timeout_seconds"),
    ],
    "kujiale": [
        ManagedField("kujiale_mode"),
        ManagedField("kujiale_app_key", secret=True, stored_key="app_key"),
        ManagedField("kujiale_app_secret", secret=True, stored_key="app_secret"),
    ],
    "wechat": [
        ManagedField("wechat_app_id"),
        ManagedField("wechat_app_secret", secret=True),
        ManagedField("wechat_subscribe_template_render_done"),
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
            key = field.stored_key or field.name
            raw = stored.get(key)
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


def get_effective_config(db, tenant_id: str = DEFAULT_TENANT_ID) -> Settings:
    now = time.monotonic()
    with _lock:
        cached = _cache.get(tenant_id)
        if cached and now - cached[0] < _TTL_SECONDS:
            return cached[1]
    base = get_settings()
    try:
        overrides = _load_overrides(db, tenant_id)
    except Exception:
        return base  # DB 不可用 → 回退 env（不缓存，下次重试）
    effective = base.model_copy(update=overrides) if overrides else base
    with _lock:
        _cache[tenant_id] = (now, effective)
    return effective


def invalidate_cache(tenant_id: str | None = None) -> None:
    with _lock:
        if tenant_id is None:
            _cache.clear()
        else:
            _cache.pop(tenant_id, None)
