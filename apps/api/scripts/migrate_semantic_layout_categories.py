#!/usr/bin/env python3
"""审计并安全回填语义类别存量值。

默认只读输出单租户报告；``--apply`` 只允许执行已经明确的类别别名回填，
不会播种全局目录、删除类别、修改空间信息或把未知模型标记为全空间适用。
全局目录应先通过 Alembic 迁移 ``260907_semcat_registry`` 播种。

```sh
uv run python scripts/migrate_semantic_layout_categories.py --tenant-id <tenant-id>
uv run python scripts/migrate_semantic_layout_categories.py --tenant-id <tenant-id> --apply
```
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets.category_registry import (  # noqa: E402
    CATEGORY_CODES,
    LEGACY_RAW_CATEGORY_COMPATIBILITY,
    normalize_registry_category,
    registry_codes,
)
from app.domains.design_assets.models import (  # noqa: E402
    DesignAsset,
    DesignAssetSemanticCategory,
)
from app.domains.design_assets.semantic_categories import (  # noqa: E402
    GLOBAL_TENANT_ID,
    pending_global_seed_conflicts,
)

SAFE_LEGACY_ASSET_REMAPS = {
    raw: target
    for target, raw_values in LEGACY_RAW_CATEGORY_COMPATIBILITY.items()
    for raw in raw_values
    if raw != "dining"
}
HISTORICAL_AMBIGUOUS_VALUES = {"dining"}


def _category_target(raw_value: str) -> tuple[str | None, str | None]:
    normalized = raw_value.strip().lower()
    canonical = normalize_registry_category(normalized)
    if canonical and canonical != normalized:
        return canonical, "registry_alias"
    if normalized in SAFE_LEGACY_ASSET_REMAPS:
        return SAFE_LEGACY_ASSET_REMAPS[normalized], "legacy_exact_mapping"
    return None, None


def _category_values(row: Any) -> set[str]:
    values = {str(row.code).strip().lower()}
    aliases = getattr(row, "aliases_json", []) or []
    if isinstance(aliases, str):
        try:
            aliases = json.loads(aliases)
        except json.JSONDecodeError:
            aliases = []
    if isinstance(aliases, list):
        values.update(str(alias).strip().lower() for alias in aliases if str(alias).strip())
    return values


def build_tenant_migration_plan(
    category_rows: list[Any],
    assets: list[Any],
    tenant_id: str,
    *,
    global_codes: set[str] | None = None,
) -> dict[str, Any]:
    """构造脱敏、可恢复的租户回填计划；不执行数据库写入。"""

    global_codes = global_codes if global_codes is not None else set(CATEGORY_CODES)
    visible_codes = {
        row.code
        for row in category_rows
        if row.tenant_id in {GLOBAL_TENANT_ID, tenant_id} and row.deleted_at is None
    }
    tenant_owned_values = {
        value
        for row in category_rows
        if row.tenant_id == tenant_id and row.deleted_at is None
        for value in _category_values(row)
    }
    asset_counts = Counter(str(asset.semantic_category).strip().lower() for asset in assets)
    updates: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    for asset in assets:
        raw = str(asset.semantic_category).strip().lower()
        if raw in tenant_owned_values:
            continue
        target, reason = _category_target(raw)
        if target is not None and target in visible_codes and target != raw:
            updates.append(
                {
                    "asset_id": asset.id,
                    "old_semantic_category": raw,
                    "new_semantic_category": target,
                    "old_version": int(asset.version),
                    "new_version": int(asset.version) + 1,
                    "reason": reason or "explicit_mapping",
                }
            )
            continue
        if raw in HISTORICAL_AMBIGUOUS_VALUES:
            unresolved.append(
                {
                    "semantic_category": raw,
                    "asset_count": asset_counts[raw],
                    "reason": "historical_dining_shape_unknown",
                }
            )
        elif raw not in visible_codes and raw not in global_codes:
            unresolved.append(
                {
                    "semantic_category": raw,
                    "asset_count": asset_counts[raw],
                    "reason": "category_not_visible_or_registered",
                }
            )

    return {
        "tenant_id": tenant_id,
        "asset_count": len(assets),
        "asset_count_by_semantic_category": dict(sorted(asset_counts.items())),
        "visible_category_codes": sorted(visible_codes),
        "missing_global_category_codes": sorted(set(global_codes) - visible_codes),
        "planned_updates": updates,
        "planned_update_count": len(updates),
        "unresolved": unresolved,
        "spatial_applicability": {
            "status": "unknown",
            "reason": "本任务不新增模型空间适用或安装证据字段",
        },
    }


def tenant_migration_report(db: Session, tenant_id: str) -> dict[str, Any]:
    category_rows = list(
        db.scalars(
            select(DesignAssetSemanticCategory).where(
                DesignAssetSemanticCategory.tenant_id.in_([GLOBAL_TENANT_ID, tenant_id])
            )
        ).all()
    )
    assets = list(
        db.scalars(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
            )
        ).all()
    )
    plan = build_tenant_migration_plan(category_rows, assets, tenant_id)
    plan["global_seed_conflicts"] = pending_global_seed_conflicts(db)
    plan["registry_version"] = "semantic-layout-category-registry-v1"
    plan["registry_codes"] = list(registry_codes())
    return plan


def _apply_plan(db: Session, plan: dict[str, Any], *, actor_id: str) -> int:
    if plan["global_seed_conflicts"]:
        return 2
    if plan["missing_global_category_codes"]:
        return 2
    now = datetime.now(UTC)
    asset_ids = {item["asset_id"] for item in plan["planned_updates"]}
    if not asset_ids:
        return 0
    assets = list(
        db.scalars(
            select(DesignAsset)
            .where(
                DesignAsset.tenant_id == plan["tenant_id"],
                DesignAsset.id.in_(asset_ids),
            )
            .with_for_update()
        ).all()
    )
    by_id = {asset.id: asset for asset in assets}
    validated: list[tuple[DesignAsset, dict[str, Any], int]] = []
    for item in plan["planned_updates"]:
        asset = by_id.get(item["asset_id"])
        old_version = _required_manifest_version(item, "old_version")
        new_version = _required_manifest_version(item, "new_version")
        if new_version != old_version + 1:
            raise RuntimeError(f"asset {item['asset_id']} has an invalid version transition")
        if (
            asset is None
            or asset.semantic_category != item["old_semantic_category"]
            or asset.version != old_version
        ):
            raise RuntimeError(
                f"asset {item['asset_id']} changed since dry-run; rerun the report before apply"
            )
        validated.append((asset, item, new_version))
    for asset, item, new_version in validated:
        asset.semantic_category = item["new_semantic_category"]
        asset.updated_at = now
        asset.updated_by = actor_id
        asset.version = new_version
    return 0


def _required_manifest_version(item: dict[str, Any], field: str) -> int:
    value = item.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise RuntimeError(f"asset {item.get('asset_id')} recovery manifest lacks {field}")
    return value


def _restore_manifest(
    db: Session,
    tenant_id: str,
    manifest: list[dict[str, Any]],
    *,
    actor_id: str,
) -> int:
    asset_ids = {str(item.get("asset_id")) for item in manifest}
    assets = list(
        db.scalars(
            select(DesignAsset)
            .where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.id.in_(asset_ids),
            )
            .with_for_update()
        ).all()
    )
    by_id = {asset.id: asset for asset in assets}
    validated: list[tuple[DesignAsset, dict[str, Any], int]] = []
    for item in manifest:
        asset = by_id.get(str(item.get("asset_id")))
        expected = str(item.get("new_semantic_category") or "")
        old_version = _required_manifest_version(item, "old_version")
        new_version = _required_manifest_version(item, "new_version")
        if new_version != old_version + 1:
            raise RuntimeError(f"asset {item.get('asset_id')} has an invalid version transition")
        if asset is None or asset.semantic_category != expected or asset.version != new_version:
            raise RuntimeError(
                f"asset {item.get('asset_id')} no longer matches the recovery precondition"
            )
        validated.append((asset, item, new_version))
    now = datetime.now(UTC)
    for asset, item, new_version in validated:
        asset.semantic_category = str(item["old_semantic_category"])
        asset.updated_at = now
        asset.updated_by = actor_id
        asset.version = new_version + 1
    return len(manifest)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--apply", action="store_true", help="执行明确的类别别名回填")
    parser.add_argument(
        "--restore-manifest",
        type=Path,
        help="按 dry-run 输出的 planned_updates 恢复，并要求当前值仍等于新值",
    )
    parser.add_argument("--actor-id", default="semantic-layout-003")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        with SessionLocal() as db:
            if args.restore_manifest is not None:
                payload = json.loads(args.restore_manifest.read_text(encoding="utf-8"))
                manifest = (
                    payload.get("planned_updates", payload)
                    if isinstance(payload, dict)
                    else payload
                )
                if not isinstance(manifest, list):
                    raise ValueError("恢复清单必须是 planned_updates 数组或报告 JSON")
                restored_count = _restore_manifest(
                    db,
                    args.tenant_id,
                    manifest,
                    actor_id=args.actor_id,
                )
                db.commit()
                print(
                    json.dumps(
                        {
                            "status": "restored",
                            "mode": "restore",
                            "tenant_id": args.tenant_id,
                            "restored_count": restored_count,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                )
                return 0
            plan = tenant_migration_report(db, args.tenant_id)
            plan["mode"] = "apply" if args.apply else "dry_run"
            if args.apply:
                code = _apply_plan(db, plan, actor_id=args.actor_id)
                if code == 0:
                    db.commit()
                    plan["status"] = "applied"
                else:
                    db.rollback()
                    plan["status"] = "blocked"
                print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
                return code
            plan["status"] = "ready" if not plan["global_seed_conflicts"] else "blocked"
            print(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True))
            return 2 if plan["status"] == "blocked" else 0
    except SQLAlchemyError as error:
        print(
            json.dumps(
                {
                    "status": "unavailable",
                    "error_type": type(error).__name__,
                    "message": "数据库不可访问；未执行任何写操作",
                },
                ensure_ascii=False,
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
