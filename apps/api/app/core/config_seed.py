import uuid

from sqlalchemy import select

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.runtime_config import MANAGED_CONFIG
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


def seed_effective_config_from_env(db, tenant_id: str = DEFAULT_TENANT_ID) -> None:
    """幂等:把非默认 env 值捕获进 admin_configs(密钥加密),并把遗留明文密钥升级为密文。"""
    settings = get_settings()
    rows = {
        r.key: r
        for r in db.scalars(
            select(db_models.AdminConfig).where(
                db_models.AdminConfig.tenant_id == tenant_id
            )
        ).all()
    }
    for group, fields in MANAGED_CONFIG.items():
        row = rows.get(group)
        value_json = dict(row.value_json) if row else {}
        changed = False
        for field in fields:
            key = field.stored_key or field.name
            if key in value_json:
                # 遗留明文密钥 → 升级为密文
                if field.secret and not _looks_encrypted(value_json[key]):
                    value_json[key] = secret_crypto.encrypt(value_json[key])
                    changed = True
                continue
            env_value = getattr(settings, field.name)
            default = Settings.model_fields[field.name].default
            if env_value is None or env_value == default:
                continue
            value_json[key] = (
                secret_crypto.encrypt(str(env_value)) if field.secret else env_value
            )
            changed = True
        if not changed:
            continue
        if row:
            row.value_json = value_json
        else:
            db.add(
                db_models.AdminConfig(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    key=group,
                    value_json=value_json,
                )
            )
    db.commit()


def _looks_encrypted(value: str) -> bool:
    try:
        return secret_crypto.is_encrypted(value)
    except Exception:
        return False
