"""将源租户的业务配置、AI 模型与风格参考图幂等克隆到目标租户（不含 3D 家具资产）。

用法（本地或生产 api 容器内）:
    uv run python scripts/clone_tenant_render_config.py \
        --source system_default --target gz-zhengyu --dry-run

    uv run python scripts/clone_tenant_render_config.py \
        --source system_default --target gz-zhengyu --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from uuid import uuid4

_cwd = os.getcwd()
if _cwd not in sys.path:
    sys.path.insert(0, _cwd)
if "__file__" in globals():
    _api_root = str(Path(__file__).resolve().parents[1])
    if _api_root not in sys.path:
        sys.path.insert(0, _api_root)

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.runtime_config import invalidate_cache  # noqa: E402
from app.core.storage import Storage, build_storage, normalize_storage_path  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.ai_models.models import AiModelConfig  # noqa: E402
from app.domains.identity.models import Tenant  # noqa: E402

MAX_ACTIVE_REFERENCES_PER_ROOM = 3


@dataclass
class CloneReport:
    mode: str
    source_tenant_id: str
    source_tenant_code: str
    source_tenant_name: str
    target_tenant_id: str
    target_tenant_code: str
    target_tenant_name: str
    admin_configs_copied: list[str] = field(default_factory=list)
    admin_configs_overwritten: list[str] = field(default_factory=list)
    admin_configs_skipped: list[str] = field(default_factory=list)
    ai_models_copied: list[str] = field(default_factory=list)
    ai_models_skipped: list[str] = field(default_factory=list)
    ai_models_default_downgraded: list[str] = field(default_factory=list)
    style_references_copied: int = 0
    style_references_skipped: int = 0
    style_references_downgraded_to_draft: int = 0
    objects_copied: int = 0


def _resolve_tenant(db_session: Session, ref: str) -> Tenant:
    normalized = ref.strip()
    if not normalized:
        raise ValueError("租户标识不能为空")
    tenant = db_session.scalar(
        select(Tenant).where(Tenant.id == normalized, Tenant.deleted_at.is_(None))
    )
    if tenant is None:
        tenant = db_session.scalar(
            select(Tenant).where(Tenant.code == normalized, Tenant.deleted_at.is_(None))
        )
    if tenant is None:
        raise ValueError(f"未找到租户: {normalized}")
    return tenant


def clone_tenant_render_config(
    db_session: Session,
    storage: Storage,
    *,
    source_tenant_ref: str,
    target_tenant_ref: str,
    apply: bool = False,
    overwrite_configs: bool = False,
) -> CloneReport:
    source = _resolve_tenant(db_session, source_tenant_ref)
    target = _resolve_tenant(db_session, target_tenant_ref)
    if source.id == target.id:
        raise ValueError("源租户与目标租户不能相同")
    if target.status != "active":
        raise ValueError(f"目标租户未启用: {target.code} (status={target.status})")

    report = CloneReport(
        mode="apply" if apply else "dry-run",
        source_tenant_id=source.id,
        source_tenant_code=source.code,
        source_tenant_name=source.name,
        target_tenant_id=target.id,
        target_tenant_code=target.code,
        target_tenant_name=target.name,
    )

    # 1. admin_configs（微信/酷家乐/配额/渲染参数/运营开关，保留原加密密文）
    source_configs = db_session.scalars(
        select(db_models.AdminConfig)
        .where(db_models.AdminConfig.tenant_id == source.id)
        .order_by(db_models.AdminConfig.key.asc())
    ).all()
    target_configs_by_key = {
        row.key: row
        for row in db_session.scalars(
            select(db_models.AdminConfig).where(db_models.AdminConfig.tenant_id == target.id)
        ).all()
    }
    for src_cfg in source_configs:
        existing_cfg = target_configs_by_key.get(src_cfg.key)
        if existing_cfg is not None:
            if overwrite_configs:
                if apply:
                    existing_cfg.value_json = deepcopy(src_cfg.value_json)
                    existing_cfg.updated_by_identity_user_id = src_cfg.updated_by_identity_user_id
                report.admin_configs_overwritten.append(src_cfg.key)
            else:
                report.admin_configs_skipped.append(src_cfg.key)
            continue
        if apply:
            db_session.add(
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=target.id,
                    key=src_cfg.key,
                    value_json=deepcopy(src_cfg.value_json),
                    updated_by_identity_user_id=src_cfg.updated_by_identity_user_id,
                )
            )
        report.admin_configs_copied.append(src_cfg.key)

    # 2. ai_model_configs（AI 模型配置，保留原加密密文；遵循每租户唯一默认约束）
    source_models = db_session.scalars(
        select(AiModelConfig)
        .where(
            AiModelConfig.tenant_id == source.id,
            AiModelConfig.deleted_at.is_(None),
        )
        .order_by(AiModelConfig.created_at.asc(), AiModelConfig.name.asc())
    ).all()
    target_models = db_session.scalars(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == target.id,
            AiModelConfig.deleted_at.is_(None),
        )
    ).all()
    target_model_names = {m.name for m in target_models}
    target_has_default = any(m.is_default for m in target_models)

    for src_model in source_models:
        if src_model.name in target_model_names:
            report.ai_models_skipped.append(src_model.name)
            continue
        cloned_is_default = bool(src_model.is_default)
        if cloned_is_default and target_has_default:
            cloned_is_default = False
            report.ai_models_default_downgraded.append(src_model.name)
        if cloned_is_default:
            target_has_default = True
        if apply:
            db_session.add(
                AiModelConfig(
                    id=str(uuid4()),
                    tenant_id=target.id,
                    name=src_model.name,
                    provider_preset=src_model.provider_preset,
                    protocol=src_model.protocol,
                    endpoint_mode=src_model.endpoint_mode,
                    endpoint=src_model.endpoint,
                    model_id=src_model.model_id,
                    api_key_ciphertext=src_model.api_key_ciphertext,
                    parameters_json=deepcopy(src_model.parameters_json),
                    is_default=cloned_is_default,
                    verification_status=src_model.verification_status,
                    last_tested_at=src_model.last_tested_at,
                    last_test_message=src_model.last_test_message,
                    created_by=src_model.created_by,
                    updated_by=src_model.updated_by,
                )
            )
        target_model_names.add(src_model.name)
        report.ai_models_copied.append(src_model.name)

    # 3. style_reference_assets + MinIO/S3 对象独立复制
    source_refs = db_session.scalars(
        select(db_models.StyleReferenceAsset)
        .where(db_models.StyleReferenceAsset.tenant_id == source.id)
        .order_by(
            db_models.StyleReferenceAsset.style_template_id.asc(),
            db_models.StyleReferenceAsset.room_family.asc(),
            db_models.StyleReferenceAsset.revision.asc(),
        )
    ).all()
    target_refs = db_session.scalars(
        select(db_models.StyleReferenceAsset).where(
            db_models.StyleReferenceAsset.tenant_id == target.id
        )
    ).all()

    hashes_by_bucket: dict[tuple[str, str], set[str]] = {}
    revisions_by_bucket: dict[tuple[str, str], set[int]] = {}
    active_counts_by_bucket: dict[tuple[str, str], int] = {}
    for tref in target_refs:
        bucket = (tref.style_template_id, tref.room_family)
        hashes_by_bucket.setdefault(bucket, set()).add(tref.content_hash)
        revisions_by_bucket.setdefault(bucket, set()).add(int(tref.revision))
        if tref.status == "active":
            active_counts_by_bucket[bucket] = active_counts_by_bucket.get(bucket, 0) + 1

    pending_object_copies: list[tuple[str, str, str]] = []
    for src_ref in source_refs:
        bucket = (src_ref.style_template_id, src_ref.room_family)
        known_hashes = hashes_by_bucket.setdefault(bucket, set())
        if src_ref.content_hash in known_hashes:
            report.style_references_skipped += 1
            continue

        used_revisions = revisions_by_bucket.setdefault(bucket, set())
        if int(src_ref.revision) not in used_revisions:
            next_revision = int(src_ref.revision)
        else:
            next_revision = max(used_revisions, default=0) + 1
        used_revisions.add(next_revision)

        ext = PurePosixPath(src_ref.object_path).suffix or ".png"
        dest_object_path = normalize_storage_path(
            "style-references/"
            f"{target.id}/{src_ref.style_template_id}/{src_ref.room_family}/"
            f"r{next_revision}-{src_ref.content_hash[:16]}{ext}"
        )

        cloned_status = src_ref.status
        active_count = active_counts_by_bucket.get(bucket, 0)
        if cloned_status == "active":
            if active_count >= MAX_ACTIVE_REFERENCES_PER_ROOM:
                cloned_status = "draft"
                report.style_references_downgraded_to_draft += 1
            else:
                active_counts_by_bucket[bucket] = active_count + 1

        if apply:
            db_session.add(
                db_models.StyleReferenceAsset(
                    id=str(uuid4()),
                    tenant_id=target.id,
                    style_template_id=src_ref.style_template_id,
                    room_family=src_ref.room_family,
                    object_path=dest_object_path,
                    content_hash=src_ref.content_hash,
                    mime_type=src_ref.mime_type,
                    width=src_ref.width,
                    height=src_ref.height,
                    byte_size=src_ref.byte_size,
                    revision=next_revision,
                    status=cloned_status,
                    source_name=src_ref.source_name,
                    source_url=src_ref.source_url,
                    license_name=src_ref.license_name,
                    created_by_identity_user_id=src_ref.created_by_identity_user_id,
                )
            )
            pending_object_copies.append((src_ref.object_path, dest_object_path, src_ref.mime_type))

        known_hashes.add(src_ref.content_hash)
        report.style_references_copied += 1

    if not apply:
        db_session.rollback()
        return report

    copied_dest_paths: list[str] = []
    try:
        db_session.flush()
        for src_path, dest_path, mime_type in pending_object_copies:
            storage.copy_object(src_path, dest_path, mime_type)
            copied_dest_paths.append(dest_path)
        db_session.commit()
    except Exception:
        db_session.rollback()
        for path in copied_dest_paths:
            try:
                storage.delete_object(path)
            except Exception:  # noqa: BLE001 — 最佳努力清理本次新建的孤儿对象
                pass
        raise

    report.objects_copied = len(copied_dest_paths)
    invalidate_cache(target.id)
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="将源租户的业务配置、AI 模型与风格参考图幂等克隆到目标租户（不含 3D 家具资产）"
    )
    parser.add_argument("--source", default="system_default", help="源租户 code 或 id")
    parser.add_argument("--target", required=True, help="目标租户 code 或 id")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="仅预览待复制清单，不写库不复制对象（默认）",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="正式执行数据库写入与对象复制",
    )
    parser.add_argument(
        "--overwrite-configs",
        action="store_true",
        help="目标租户已有同名 admin_configs 分组时覆盖（默认跳过）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    storage = build_storage(settings)
    db_session = SessionLocal()
    try:
        report = clone_tenant_render_config(
            db_session,
            storage,
            source_tenant_ref=args.source,
            target_tenant_ref=args.target,
            apply=bool(args.apply),
            overwrite_configs=bool(args.overwrite_configs),
        )
    finally:
        db_session.close()
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
