#!/usr/bin/env python3
"""AI-RENDER-620 R8 production 只读预检。

只输出渲染模式、非敏感模型标识/单价和配置完整性，不输出密钥、端点、AppUID、
对象存储路径、签名 URL、用户或任务标识。脚本不写数据库、不创建任务、不调用供应商。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# 允许 `python scripts/render_r8_production_preflight.py` 从 apps/api 运行。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.ai_models.models import AiModelConfig  # noqa: E402
from app.domains.outbox.models import OutboxEvent  # noqa: E402

ACTIVE_JOB_STATUSES = {
    "CREATED",
    "PLAN_RESOLVED",
    "STRUCTURE_READY",
    "QUEUED",
    "RENDERING",
}
RENDER_OUTBOX_TYPES = {
    "render.job.enqueue",
    "render_asset.quality_requested",
}


def _stored_group(session: Session, tenant_id: str, key: str) -> dict[str, Any]:
    row = session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == key,
        )
    )
    return dict(row.value_json or {}) if row is not None else {}


def _effective_value(
    settings: Settings,
    stored: dict[str, Any],
    key: str,
) -> Any:
    value = stored.get(key)
    return getattr(settings, key) if value is None else value


def _positive_price(value: object) -> bool:
    if isinstance(value, dict):
        return any(_positive_price(item) for item in value.values())
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def _safe_model(model: AiModelConfig | None) -> dict[str, Any] | None:
    if model is None:
        return None
    unit_price = (model.parameters_json or {}).get("unit_price")
    return {
        "name": model.name,
        "protocol": model.protocol,
        "model_id": model.model_id,
        "verification_status": model.verification_status,
        "unit_price": unit_price,
        "unit_price_configured": _positive_price(unit_price),
    }


def _alembic_revision(session: Session) -> str | None:
    try:
        return session.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except SQLAlchemyError:
        return None


def collect_preflight(
    session: Session,
    settings: Settings,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> dict[str, Any]:
    rendering = _stored_group(session, tenant_id, "rendering")
    kujiale = _stored_group(session, tenant_id, "kujiale")

    q2_mode = _effective_value(settings, rendering, "render_quality_q2_mode")
    q3_mode = _effective_value(settings, rendering, "render_quality_q3_mode")
    recovery_mode = _effective_value(settings, rendering, "render_recovery_mode")
    style_reference_mode = _effective_value(
        settings,
        rendering,
        "render_style_reference_mode",
    )
    quality_model_name = _effective_value(
        settings,
        rendering,
        "render_quality_model_name",
    )
    kujiale_mode = _effective_value(settings, kujiale, "kujiale_mode")

    primary_model = session.scalar(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == tenant_id,
            AiModelConfig.is_default.is_(True),
        )
    )
    quality_model = (
        session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.name == quality_model_name,
            )
        )
        if quality_model_name
        else None
    )
    primary_summary = _safe_model(primary_model)
    quality_summary = _safe_model(quality_model)

    style_rows = session.execute(
        select(
            db_models.StyleReferenceAsset.room_family,
            func.count(db_models.StyleReferenceAsset.id),
        )
        .where(
            db_models.StyleReferenceAsset.tenant_id == tenant_id,
            db_models.StyleReferenceAsset.status == "active",
            db_models.StyleReferenceAsset.quality_status == "approved",
            db_models.StyleReferenceAsset.license_status == "approved",
        )
        .group_by(db_models.StyleReferenceAsset.room_family)
        .order_by(db_models.StyleReferenceAsset.room_family)
    ).all()
    style_reference_counts = {
        str(room_family): int(count) for room_family, count in style_rows
    }
    active_job_count = int(
        session.scalar(
            select(func.count())
            .select_from(db_models.RenderJob)
            .where(
                db_models.RenderJob.tenant_id == tenant_id,
                db_models.RenderJob.status.in_(ACTIVE_JOB_STATUSES),
            )
        )
        or 0
    )
    pending_outbox_count = int(
        session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(
                OutboxEvent.tenant_id == tenant_id,
                OutboxEvent.event_type.in_(RENDER_OUTBOX_TYPES),
                OutboxEvent.status == "pending",
            )
        )
        or 0
    )

    checks = {
        "environment_is_production": settings.environment == "production",
        "q2_is_shadow": q2_mode == "shadow",
        "q3_is_shadow": q3_mode == "shadow",
        "recovery_is_off": recovery_mode == "off",
        "kujiale_is_real": kujiale_mode == "real",
        "kujiale_key_configured": bool(kujiale.get("kujiale_app_key")),
        "kujiale_secret_configured": bool(kujiale.get("kujiale_app_secret")),
        "kujiale_appuid_configured": bool(kujiale.get("kujiale_appuid")),
        "object_storage_is_s3": settings.object_storage_backend == "s3",
        "object_storage_bucket_configured": bool(settings.object_storage_bucket),
        "object_storage_credentials_configured": bool(
            settings.object_storage_access_key_id
            and settings.object_storage_secret_access_key
        ),
        "primary_model_verified": bool(
            primary_model and primary_model.verification_status == "passed"
        ),
        "primary_price_configured": bool(
            primary_summary and primary_summary["unit_price_configured"]
        ),
        "quality_model_verified": bool(
            quality_model and quality_model.verification_status == "passed"
        ),
        "quality_price_configured": bool(
            quality_summary and quality_summary["unit_price_configured"]
        ),
        "approved_style_reference_present": bool(style_reference_counts),
    }
    blockers = [name for name, passed in checks.items() if not passed]

    return {
        "status": "READY" if not blockers else "BLOCKED",
        "tenant_id": tenant_id,
        "alembic_revision": _alembic_revision(session),
        "checks": checks,
        "blockers": blockers,
        "rendering": {
            "q2_mode": q2_mode,
            "q3_mode": q3_mode,
            "recovery_mode": recovery_mode,
            "style_reference_mode": style_reference_mode,
        },
        "primary_model": primary_summary,
        "quality_model": quality_summary,
        "approved_style_reference_counts": style_reference_counts,
        "active_job_count": active_job_count,
        "pending_render_outbox_count": pending_outbox_count,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AI-RENDER-620 R8 production read-only preflight",
    )
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument(
        "--allow-non-production",
        action="store_true",
        help="仅供本地验证；production 证据不得使用此参数",
    )
    args = parser.parse_args()

    settings = get_settings()
    if settings.environment != "production" and not args.allow_non_production:
        print(
            "ERROR: 当前不是 production；拒绝生成 production 预检结论",
            file=sys.stderr,
        )
        return 2

    session = SessionLocal()
    try:
        report = collect_preflight(session, settings, tenant_id=args.tenant_id)
    finally:
        session.close()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["status"] == "READY" else 3


if __name__ == "__main__":
    raise SystemExit(main())
