#!/usr/bin/env python3
"""审计并安全回填语义类别存量值。

默认只读输出单租户报告；未提供审核清单时，``--apply`` 只执行明确的类别别名回填，
不会播种全局目录、删除类别、修改空间信息或把未知模型标记为全空间适用。
全局目录应先通过 Alembic 迁移 ``260907_semcat_registry`` 播种。

历史 dining 使用独立入口：``--review-manifest review.json``，默认只读；
加 ``--apply --actor-id <执行人>`` 才写入。恢复使用同一审核清单和
``--restore-manifest review.json``，同样需要 --apply。清单格式：
{"schema_version": "dining-review-v1", "items": [{"tenant_id": "...",
"asset_id": "...", "version": 1, "active_version_id": "...",
"source_content_hash": "64位SHA256", "target_category": "dining_table",
"source_ref": "审核资料引用", "reviewer_id": "审核人",
"reviewed_at": "2026-09-08T10:00:00+08:00"}]}。
target_category 只接受 dining_table/dining_set/unknown；unknown 保留 dining。
审核凭据存入既有 design_asset_reviews，不改内容快照。函数不提交事务；
调用方必须整体提交或回滚。恢复递增资产 version，拒绝覆盖任何后续编辑。

```sh
uv run python scripts/migrate_semantic_layout_categories.py --tenant-id <tenant-id>
uv run python scripts/migrate_semantic_layout_categories.py --tenant-id <tenant-id> --apply
```
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select, text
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
    DesignAssetReview,
    DesignAssetSemanticCategory,
    DesignAssetVersion,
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
DINING_REVIEW_SCHEMA = "dining-review-v1"


def _review_items(payload: Any, tenant_id: str) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("schema_version") != DINING_REVIEW_SCHEMA:
        raise ValueError("需要 dining-review-v1 审核清单")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("审核清单 items 必须为非空数组")
    fields = {
        "tenant_id",
        "asset_id",
        "version",
        "active_version_id",
        "source_content_hash",
        "target_category",
        "source_ref",
        "reviewer_id",
        "reviewed_at",
    }
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != fields:
            raise ValueError("审核项字段缺失或包含未知字段")
        if any(
            not isinstance(item[key], str) or not item[key].strip() for key in fields - {"version"}
        ):
            raise ValueError("审核项文本字段不得为空")
        _required_manifest_version(item, "version")
        if item["tenant_id"] != tenant_id or tenant_id == GLOBAL_TENANT_ID:
            raise ValueError("审核项 tenant_id 与执行租户不一致")
        if item["asset_id"] in seen:
            raise ValueError("审核清单不允许重复 asset_id")
        seen.add(item["asset_id"])
        if item["target_category"] not in {"dining_table", "dining_set", "unknown"}:
            raise ValueError("审核目标必须为 dining_table/dining_set/unknown")
        digest = item["source_content_hash"]
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("source_content_hash 必须为非空小写 SHA256")
        reviewed_at = datetime.fromisoformat(item["reviewed_at"])
        if reviewed_at.utcoffset() is None or reviewed_at > datetime.now(UTC):
            raise ValueError("审核时间必须含时区且不得晚于当前时间")
    return sorted(items, key=lambda item: item["asset_id"])


def _review_receipt_id(item: dict[str, Any], *, restore: bool = False) -> str:
    digest = hashlib.sha256(
        json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return str(uuid5(NAMESPACE_URL, f"{DINING_REVIEW_SCHEMA}:{digest}:{restore}"))


def dining_review_migration(
    db: Session,
    tenant_id: str,
    payload: Any,
    *,
    apply: bool = False,
    restore: bool = False,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """复核整批后写入；资产、内容版本和审核凭据必须在同一事务中提交。"""
    items = _review_items(payload, tenant_id)
    if apply and (not actor_id or not actor_id.strip() or len(actor_id) > 36):
        raise ValueError("apply 必须显式提供不超过36字符的 actor_id")
    if db.new or db.dirty or db.deleted:
        raise ValueError("审核迁移需要没有待写入修改的专用 Session")
    if apply:
        connection = db.connection()
        if connection.dialect.name == "postgresql":
            # 行锁不能阻止新增租户同名/别名；目录表共享锁覆盖这一幻读窗口。
            db.execute(text("LOCK TABLE design_asset_semantic_categories IN SHARE MODE"))
        elif connection.dialect.name == "sqlite":
            # SQLite 忽略 FOR UPDATE；隔离测试和离线库需要在读取前取得写锁。
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            raise ValueError("审核写入仅支持 PostgreSQL 或 SQLite 事务锁")

    def read_rows(model, *conditions):
        query = select(model).where(*conditions).order_by(model.id)
        if apply:
            query = query.with_for_update()
        return list(db.scalars(query.execution_options(populate_existing=True)).all())

    assets = read_rows(
        DesignAsset,
        DesignAsset.tenant_id == tenant_id,
        DesignAsset.id.in_([item["asset_id"] for item in items]),
    )
    versions = read_rows(
        DesignAssetVersion,
        DesignAssetVersion.tenant_id == tenant_id,
        DesignAssetVersion.id.in_([item["active_version_id"] for item in items]),
    )
    categories = read_rows(
        DesignAssetSemanticCategory,
        DesignAssetSemanticCategory.tenant_id.in_([GLOBAL_TENANT_ID, tenant_id]),
    )
    by_id = {asset.id: asset for asset in assets}
    versions_by_id = {version.id: version for version in versions}
    validated = []
    result_items = []
    for item in items:
        asset = by_id.get(item["asset_id"])
        version = versions_by_id.get(item["active_version_id"])
        if (
            asset is None
            or asset.deleted_at is not None
            or asset.asset_kind != "model"
            or asset.active_version_id != item["active_version_id"]
            or version is None
            or version.deleted_at is not None
            or version.design_asset_id != asset.id
            or not version.source_content_hash
            or version.source_content_hash != item["source_content_hash"]
        ):
            raise RuntimeError(f"asset {item['asset_id']} 内容来源前置条件不匹配")
        target = item["target_category"]
        relevant = {"dining", target} - {"unknown"}
        for category in categories:
            if (
                category.deleted_at is None
                and category.tenant_id == tenant_id
                and _category_values(category) & relevant
            ):
                raise RuntimeError("租户自定义类别与历史 dining 或目标类别冲突")
        if (
            target != "unknown"
            and not restore
            and not any(
                category.tenant_id == GLOBAL_TENANT_ID
                and category.code == target
                and category.deleted_at is None
                and category.enabled
                and category.layout_category == target
                for category in categories
            )
        ):
            raise RuntimeError("目标全局类别不可用")
        receipts = read_rows(
            DesignAssetReview,
            DesignAssetReview.id.in_(
                [
                    _review_receipt_id(item),
                    _review_receipt_id(item, restore=True),
                ]
            ),
        )
        for receipt in receipts:
            if (
                receipt.tenant_id != tenant_id
                or receipt.design_asset_id != asset.id
                or receipt.design_asset_version_id != version.id
                or receipt.deleted_at is not None
                or receipt.evidence_json != item
                or receipt.review_type != "category"
                or receipt.policy_version != DINING_REVIEW_SCHEMA
                or receipt.decision
                != (
                    "restored"
                    if receipt.id == _review_receipt_id(item, restore=True)
                    else "applied"
                )
            ):
                raise RuntimeError("审核凭据不匹配")
        receipt_ids = {receipt.id for receipt in receipts}
        applied = _review_receipt_id(item) in receipt_ids
        restored = _review_receipt_id(item, restore=True) in receipt_ids
        old_version = item["version"]
        if target == "unknown":
            expected_category, expected_version, action = "dining", old_version, "unknown"
        elif restore:
            if not applied:
                raise RuntimeError("缺少已执行审核凭据，不能恢复")
            expected_category = "dining" if restored else target
            expected_version = old_version + (2 if restored else 1)
            action = "already_restored" if restored else "restore"
        else:
            if restored:
                raise RuntimeError("审核已恢复，必须重新审核当前版本")
            expected_category = target if applied else "dining"
            expected_version = old_version + (1 if applied else 0)
            action = "already_applied" if applied else "apply"
        if asset.semantic_category != expected_category or asset.version != expected_version:
            raise RuntimeError(f"asset {asset.id} 类别或 version 前置条件不匹配")
        result_items.append({**item, "action": action})
        if action in {"apply", "restore"}:
            validated.append((asset, item))

    # 上面全部通过才允许修改 ORM 对象；未知条目不写类别或审核凭据。
    if apply:
        now = datetime.now(UTC)
        for asset, item in validated:
            asset.semantic_category = "dining" if restore else item["target_category"]
            asset.version += 1
            asset.updated_at = now
            asset.updated_by = actor_id
            db.add(
                DesignAssetReview(
                    id=_review_receipt_id(item, restore=restore),
                    tenant_id=tenant_id,
                    design_asset_id=asset.id,
                    design_asset_version_id=item["active_version_id"],
                    review_type="category",
                    decision="restored" if restore else "applied",
                    evidence_json=dict(item),
                    policy_version=DINING_REVIEW_SCHEMA,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )
        db.flush()
    return {
        "schema_version": "dining-review-report-v1",
        "tenant_id": tenant_id,
        "mode": "apply" if apply else "dry_run",
        "restore": restore,
        "planned_update_count": len(validated),
        "written_count": len(validated) if apply else 0,
        "items": result_items,
        "review_manifest": payload,
    }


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
    apply: bool = False,
) -> int:
    if any(
        item.get(field) in {"dining", "dining_table", "dining_set"}
        for item in manifest
        for field in ("old_semantic_category", "new_semantic_category")
    ):
        raise ValueError("历史 dining 恢复必须使用 dining-review-v1 审核清单")
    asset_ids = {str(item.get("asset_id")) for item in manifest}
    assets = list(
        db.scalars(
            select(DesignAsset)
            .where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.id.in_(asset_ids),
            )
            .with_for_update(read=not apply)
            .execution_options(populate_existing=True)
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
        if (
            asset is None
            or asset.deleted_at is not None
            or asset.semantic_category != expected
            or asset.version != new_version
        ):
            raise RuntimeError(
                f"asset {item.get('asset_id')} no longer matches the recovery precondition"
            )
        validated.append((asset, item, new_version))
    now = datetime.now(UTC)
    for asset, item, new_version in validated if apply else []:
        asset.semantic_category = str(item["old_semantic_category"])
        asset.updated_at = now
        asset.updated_by = actor_id
        asset.version = new_version + 1
    return len(manifest)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--apply", action="store_true", help="明确授权执行回填或恢复；默认只读")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--review-manifest", type=Path, help="历史 dining 显式审核清单")
    modes.add_argument(
        "--restore-manifest",
        type=Path,
        help="用原审核清单/审核报告或旧 planned_updates 复核恢复；写入须加 --apply",
    )
    parser.add_argument("--actor-id", help="写入执行人；审核迁移和恢复必须显式提供")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        if args.apply and (args.review_manifest or args.restore_manifest) and not args.actor_id:
            raise ValueError("审核迁移和恢复写入必须显式提供 --actor-id")
        payload = None
        manifest_path = args.review_manifest or args.restore_manifest
        if manifest_path:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (
                isinstance(payload, dict)
                and payload.get("schema_version") == "dining-review-report-v1"
            ):
                payload = payload.get("review_manifest")
        is_review = args.review_manifest or (
            isinstance(payload, dict) and payload.get("schema_version") == DINING_REVIEW_SCHEMA
        )
        if is_review:
            _review_items(payload, args.tenant_id)
        with SessionLocal() as db:
            if is_review:
                report = dining_review_migration(
                    db,
                    args.tenant_id,
                    payload,
                    apply=args.apply,
                    restore=args.restore_manifest is not None,
                    actor_id=args.actor_id,
                )
                if args.apply:
                    db.commit()
                print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
                return 0
            if args.restore_manifest is not None:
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
                    actor_id=args.actor_id or "semantic-layout-003",
                    apply=args.apply,
                )
                if args.apply:
                    db.commit()
                print(
                    json.dumps(
                        {
                            "status": "restored" if args.apply else "ready",
                            "mode": "restore" if args.apply else "dry_run",
                            "tenant_id": args.tenant_id,
                            "planned_restore_count": restored_count,
                            "restored_count": restored_count if args.apply else 0,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                )
                return 0
            plan = tenant_migration_report(db, args.tenant_id)
            plan["mode"] = "apply" if args.apply else "dry_run"
            if args.apply:
                code = _apply_plan(db, plan, actor_id=args.actor_id or "semantic-layout-003")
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
    except (ValueError, RuntimeError, OSError) as error:
        print(json.dumps({"status": "blocked", "message": str(error)}, ensure_ascii=False))
        return 2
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
