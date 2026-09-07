#!/usr/bin/env python3
"""输出统一物品类别与空间布局的只读盘点报告。

默认只读查询数据库，不执行迁移、补数据、提交事务或加载对象存储。报告只输出
类别编码、状态和计数，不输出资产名称、对象路径、签名 URL 或用户标识。

在 ``apps/api`` 目录运行：

```sh
uv run python scripts/audit_semantic_layout_categories.py --tenant-id <tenant-id>
uv run python scripts/audit_semantic_layout_categories.py --metadata-only
```
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402,F401
from app.db.session import SessionLocal  # noqa: E402
from app.domains.design_assets.category_registry import (  # noqa: E402
    BASELINE_REVIEW_NOTES,
    CATEGORY_BY_CODE,
    CATEGORY_REGISTRY,
    CATEGORY_REGISTRY_VERSION,
    LEGACY_CONTROLLED_CATEGORY_CODES,
    LEGACY_FURNITURE_NAME_TO_CATEGORY,
    ROOM_TYPES,
    SPATIAL_VOCABULARY_VERSION,
    ZONE_TYPES,
    registry_codes,
    validate_category_registry,
    validate_compatibility_projection,
)
from app.domains.design_assets.models import (  # noqa: E402
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetSemanticCategory,
)
from app.domains.rendering.furniture_layout import FURNITURE_CATALOG  # noqa: E402

SOURCE_INVENTORY = (
    {
        "dimension": "category_catalog",
        "source": "app.domains.design_assets.semantic_categories",
        "status": "legacy_production_source",
        "finding": "当前 13 个 layout_category 与全局种子仍由旧模块维护",
        "next_task": "SEM-LAYOUT-003",
    },
    {
        "dimension": "room_type",
        "source": (
            "app.domains.rendering.furniture_layout._normalize_room_key; "
            "app.domains.scene_compiler.assets._categories_for_instance"
        ),
        "status": "mixed_heuristics",
        "finding": "中文显示名、英文片段和‘含厅即客厅’并存，规范化入口尚未统一",
        "next_task": "SEM-LAYOUT-002",
    },
    {
        "dimension": "zone",
        "source": "app.domains.rendering.furniture_layout._slot_zone",
        "status": "legacy_coarse_vocabulary",
        "finding": "living/dining/sleeping/kitchen/bath/general 与标准功能区不是同一词表",
        "next_task": "SEM-LAYOUT-002",
    },
    {
        "dimension": "model_spatial_applicability",
        "source": "design_assets.DesignAsset",
        "status": "not_persisted",
        "finding": "现有资产模型没有结构化空间适用、安装证据或 zone 适用字段",
        "next_task": "SEM-LAYOUT-004",
    },
    {
        "dimension": "anchor_and_support",
        "source": "design_assets.DesignAsset.anchor_json/bounding_box_json",
        "status": "partial_geometry_only",
        "finding": "锚点和包围盒可盘点，但不能单独证明墙面、台面或设备安装条件",
        "next_task": "SEM-LAYOUT-004",
    },
)

ROOM_TYPE_CONFLICT_BASELINE = (
    {
        "value": "餐厅",
        "legacy_behavior": "家具目录保留为餐厅，但资产匹配层按‘厅’片段进入 living_room",
        "risk": "餐区候选可能被客厅 StyleKit 或名称提示影响",
    },
    {
        "value": "客餐厅",
        "legacy_behavior": "布局目录有独立客餐厅分支，资产匹配层仍使用 living_room 兼容键",
        "risk": "会客区与就餐区的推荐和缓存身份无法只靠旧 room_label 区分",
    },
    {
        "value": "未知/空值",
        "legacy_behavior": "不同入口分别回退到 room name、general 或无 StyleKit 规则",
        "risk": "未知被不同模块解释为中性或客厅，不能作为已满足空间条件",
    },
)

RULE_PARAMETER_BASELINE = {
    "unit": "mm",
    "observed_layout_parameters": {
        "wall_gap": 50.0,
        "door_clearance": 900.0,
        "bedroom_entry_turn_clearance": 650.0,
        "living_dining_min_zone_distance": 2500.0,
        "dining_clearance": 700.0,
        "dining_use_clearance": 450.0,
        "wardrobe_front_clearance": 500.0,
        "kitchen_front_clearance": 400.0,
        "bath_front_clearance": 650.0,
        "kitchen_min_sink_stove_distance": 450.0,
    },
    "source": "app.domains.rendering.furniture_layout module constants",
    "status": "observed_legacy_baseline",
    "policy": "硬条件优先；未知条件不能被推荐空间或风格分数视为满足",
    "next_task": "SEM-LAYOUT-004",
}

FAILURE_REPRODUCTION_BASELINE = (
    {
        "case": "generic_table_cross_category_fallback",
        "observed": (
            "catalog alias loader 当前允许 coffee_table/dining 看到 table；"
            "既有回归测试固定了该旧行为"
        ),
        "evidence": (
            "tests/domains/scene_compiler/test_catalog_aliases.py::"
            "test_static_fallback_preserved_for_generic_assets"
        ),
        "target": "SEM-LAYOUT-002",
    },
    {
        "case": "room_label_contains_hall",
        "observed": "scene_compiler.assets 使用 room_type 包含‘厅’作为 living_room 兼容判断",
        "evidence": "app/domains/scene_compiler/assets.py::_categories_for_instance",
        "target": "SEM-LAYOUT-002",
    },
    {
        "case": "stylekit_room_key_is_not_zone_context",
        "observed": (
            "StyleKit 旧路径只读取 living_room/bedroom 等房间族键，"
            "不能表达书房办公、客餐厅会客/就餐等独立用途"
        ),
        "evidence": "app/domains/scene_compiler/assets.py::_categories_for_instance",
        "target": "SEM-LAYOUT-002",
    },
    {
        "case": "historical_dining_is_ambiguous",
        "observed": "历史 dining 同时可能代表单桌或完整餐桌椅，当前目录没有可靠的形态证据字段",
        "evidence": "app/domains/design_assets.semantic_categories and DesignAsset fields",
        "target": "SEM-LAYOUT-005",
    },
)


def _context_document(context) -> dict[str, Any]:
    return {
        "room_type_code": context.room_type_code,
        "zone_type_code": context.zone_type_code,
        "priority": context.priority,
    }


def registry_baseline_report() -> dict[str, Any]:
    """构建不依赖数据库的注册表、词表和现有目录覆盖报告。"""

    catalog_names = sorted({name for entries in FURNITURE_CATALOG.values() for name, _ in entries})
    mapped_names = {name: LEGACY_FURNITURE_NAME_TO_CATEGORY.get(name) for name in catalog_names}
    category_matrix = [
        {
            "code": item.code,
            "label": item.label,
            "aliases": list(item.aliases),
            "placement_profile": item.placement_profile,
            "mounting_modes": list(item.mounting_modes),
            "composition_role": item.composition_role,
            "auto_layout_support": item.auto_layout_support,
            "legacy_furniture_name": item.legacy_furniture_name,
            "recommended_contexts": [
                _context_document(context) for context in item.recommended_contexts
            ],
            "required_conditions": list(item.required_conditions),
        }
        for item in CATEGORY_REGISTRY
    ]
    support_counts = Counter(item.auto_layout_support for item in CATEGORY_REGISTRY)
    placement_profile_counts = Counter(item.placement_profile for item in CATEGORY_REGISTRY)
    composition_role_counts = Counter(item.composition_role for item in CATEGORY_REGISTRY)
    return {
        "registry_version": CATEGORY_REGISTRY_VERSION,
        "spatial_vocabulary_version": SPATIAL_VOCABULARY_VERSION,
        "category_count": len(CATEGORY_REGISTRY),
        "category_codes": list(registry_codes()),
        "category_support_counts": dict(sorted(support_counts.items())),
        "placement_profile_counts": dict(sorted(placement_profile_counts.items())),
        "composition_role_counts": dict(sorted(composition_role_counts.items())),
        "source_inventory": list(SOURCE_INVENTORY),
        "room_type_conflict_baseline": list(ROOM_TYPE_CONFLICT_BASELINE),
        "rule_parameter_baseline": RULE_PARAMETER_BASELINE,
        "failure_reproduction_baseline": list(FAILURE_REPRODUCTION_BASELINE),
        "room_types": [
            {"code": item.code, "label": item.label, "legacy_aliases": list(item.legacy_aliases)}
            for item in ROOM_TYPES
        ],
        "zone_types": [{"code": item.code, "label": item.label} for item in ZONE_TYPES],
        "category_matrix": category_matrix,
        "legacy_layout_projection": {
            "codes": sorted(LEGACY_CONTROLLED_CATEGORY_CODES),
            "validation_errors": list(
                validate_compatibility_projection(LEGACY_CONTROLLED_CATEGORY_CODES)
            ),
        },
        "furniture_catalog_coverage": {
            "catalog_room_count": len(FURNITURE_CATALOG),
            "catalog_item_name_count": len(catalog_names),
            "mapped": {name: mapped_names[name] for name in catalog_names if mapped_names[name]},
            "unmapped_names": [name for name in catalog_names if not mapped_names[name]],
        },
        "review_notes": list(BASELINE_REVIEW_NOTES),
        "registry_validation_errors": list(validate_category_registry()),
    }


def _visible_category_rows(db_session: Session, tenant_id: str):
    return list(
        db_session.scalars(
            select(DesignAssetSemanticCategory).where(
                DesignAssetSemanticCategory.tenant_id.in_(
                    [DesignAssetSemanticCategory.GLOBAL_TENANT_ID, tenant_id]
                ),
                DesignAssetSemanticCategory.deleted_at.is_(None),
            )
        ).all()
    )


def _category_conflicts(rows) -> dict[str, list[str]]:
    owners: defaultdict[str, set[str]] = defaultdict(set)
    for row in rows:
        for value in (row.code, *(row.aliases_json or [])):
            normalized = str(value).strip().lower()
            if normalized:
                owners[normalized].add(row.code)
    return {key: sorted(values) for key, values in sorted(owners.items()) if len(values) > 1}


def _pending_registry_conflicts(rows, tenant_id: str) -> dict[str, dict[str, Any]]:
    """比较待播种标准目录与租户现有 code/alias，避免迁移时静默遮蔽。"""

    tenant_owners: defaultdict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row.tenant_id != tenant_id:
            continue
        for value in (row.code, *(row.aliases_json or [])):
            normalized = str(value).strip().lower()
            if normalized:
                tenant_owners[normalized].add(row.code)

    registry_owners: defaultdict[str, set[str]] = defaultdict(set)
    for item in CATEGORY_REGISTRY:
        for value in (item.code, *item.aliases):
            normalized = str(value).strip().lower()
            if normalized:
                registry_owners[normalized].add(item.code)

    conflicts: dict[str, dict[str, Any]] = {}
    for normalized, existing_codes in sorted(tenant_owners.items()):
        registry_codes_for_value = registry_owners.get(normalized)
        if not registry_codes_for_value:
            continue
        conflicts[normalized] = {
            "registry_codes": sorted(registry_codes_for_value),
            "existing_tenant_codes": sorted(existing_codes),
        }
    return conflicts


def _asset_artifact_coverage(db_session: Session, tenant_id: str, assets) -> dict[str, Any]:
    asset_ids = [asset.id for asset in assets]
    if not asset_ids:
        return {
            "passed_artifact_count_by_purpose": {},
            "assets_with_passed_artifact_by_purpose": {},
        }
    artifacts = list(
        db_session.scalars(
            select(DesignAssetArtifact).where(
                DesignAssetArtifact.tenant_id == tenant_id,
                DesignAssetArtifact.design_asset_id.in_(asset_ids),
                DesignAssetArtifact.deleted_at.is_(None),
                DesignAssetArtifact.quality_status == "passed",
            )
        ).all()
    )
    purpose_counts = Counter(artifact.purpose for artifact in artifacts)
    asset_ids_by_purpose: defaultdict[str, set[str]] = defaultdict(set)
    for artifact in artifacts:
        asset_ids_by_purpose[artifact.purpose].add(artifact.design_asset_id)
    return {
        "passed_artifact_count_by_purpose": dict(sorted(purpose_counts.items())),
        "assets_with_passed_artifact_by_purpose": {
            purpose: len(ids) for purpose, ids in sorted(asset_ids_by_purpose.items())
        },
    }


def _style_kit_references(db_session: Session) -> dict[str, Any]:
    references: defaultdict[str, set[str]] = defaultdict(set)
    templates = list(db_session.scalars(select(db_models.StyleTemplate)).all())
    for template in templates:
        config = template.style_kit_config or {}
        furniture_sets = config.get("furniture_sets_by_room") if isinstance(config, dict) else None
        if not isinstance(furniture_sets, dict):
            continue
        for room, rules in furniture_sets.items():
            if not isinstance(rules, list):
                continue
            for rule in rules:
                if isinstance(rule, dict) and rule.get("semantic_category"):
                    references[str(rule["semantic_category"])].add(str(room))
    return {
        "template_count": len(templates),
        "furniture_category_references": {
            code: sorted(rooms) for code, rooms in sorted(references.items())
        },
        "unregistered_references": sorted(
            code for code in references if code not in CATEGORY_BY_CODE
        ),
    }


def _layout_history_references(db_session: Session, tenant_id: str) -> dict[str, Any]:
    overrides = list(
        db_session.scalars(
            select(db_models.FurnitureLayoutOverride).where(
                db_models.FurnitureLayoutOverride.tenant_id == tenant_id,
            )
        ).all()
    )
    preparations = list(
        db_session.scalars(
            select(db_models.RenderBindingPreparationSnapshot).where(
                db_models.RenderBindingPreparationSnapshot.tenant_id == tenant_id,
            )
        ).all()
    )
    scene_specs = list(
        db_session.scalars(
            select(db_models.SceneSpecSnapshot).where(
                db_models.SceneSpecSnapshot.tenant_id == tenant_id
            )
        ).all()
    )
    return {
        "layout_overrides": {
            "count": len(overrides),
            "solver_versions": sorted(
                {row.solver_version for row in overrides if row.solver_version}
            ),
        },
        "prepare_snapshots": {
            "count": len(preparations),
            "solver_versions": sorted(
                {row.solver_version for row in preparations if row.solver_version}
            ),
            "resolver_context_hash_count": len({row.resolver_context_hash for row in preparations}),
        },
        "scene_spec_snapshots": {
            "count": len(scene_specs),
            "schema_versions": sorted({row.schema_version for row in scene_specs}),
            "canonical_rules_versions": sorted(
                {row.canonical_rules_version for row in scene_specs if row.canonical_rules_version}
            ),
        },
    }


def database_audit_report(db_session: Session, tenant_id: str) -> dict[str, Any]:
    """只读盘点当前租户可见目录、资产覆盖和历史引用。"""

    rows = _visible_category_rows(db_session, tenant_id)
    rows_by_code: dict[str, list[Any]] = defaultdict(list)
    for row in rows:
        rows_by_code[row.code].append(row)
    category_rows = {
        "total": len(rows),
        "global": sum(
            row.tenant_id == DesignAssetSemanticCategory.GLOBAL_TENANT_ID for row in rows
        ),
        "custom": sum(row.tenant_id == tenant_id for row in rows),
        "enabled": sum(row.enabled for row in rows),
        "disabled": sum(not row.enabled for row in rows),
        "codes_with_global_and_custom_rows": sorted(
            code for code, matches in rows_by_code.items() if len(matches) > 1
        ),
        "unmapped_custom_codes": sorted(
            row.code for row in rows if row.tenant_id == tenant_id and not row.layout_category
        ),
        "invalid_layout_category_codes": sorted(
            {
                row.layout_category
                for row in rows
                if row.layout_category and row.layout_category not in CATEGORY_BY_CODE
            }
        ),
        "alias_or_code_conflicts": _category_conflicts(rows),
        "pending_registry_conflicts": _pending_registry_conflicts(rows, tenant_id),
        "registry_codes_missing_from_visible_catalog": sorted(
            CATEGORY_BY_CODE.keys() - rows_by_code.keys()
        ),
    }

    assets = list(
        db_session.scalars(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
            )
        ).all()
    )
    assets_by_category = Counter(asset.semantic_category for asset in assets)
    assets_without_category_row = sorted(
        code for code in assets_by_category if code not in rows_by_code
    )
    assets_with_unmapped_category = sorted(
        code
        for code in assets_by_category
        if any(
            row.layout_category is None and row.tenant_id == tenant_id
            for row in rows_by_code.get(code, ())
        )
    )
    asset_coverage = {
        "asset_count": len(assets),
        "asset_count_by_semantic_category": dict(sorted(assets_by_category.items())),
        "active_asset_count": sum(asset.status == "active" for asset in assets),
        "assets_missing_active_version": sum(asset.active_version_id is None for asset in assets),
        "assets_missing_dimensions": sum(
            any(value is None for value in (asset.width_mm, asset.depth_mm, asset.height_mm))
            for asset in assets
        ),
        "assets_without_visible_category_row": assets_without_category_row,
        "assets_with_unmapped_custom_category": assets_with_unmapped_category,
        "spatial_applicability_evidence": {
            "assets_with_anchor_metadata": sum(asset.anchor_json is not None for asset in assets),
            "assets_with_bounding_box_metadata": sum(
                asset.bounding_box_json is not None for asset in assets
            ),
            "assets_with_canonical_orientation": sum(
                asset.canonical_forward_axis is not None for asset in assets
            ),
            "unknown_asset_spatial_applicability_count": len(assets),
            "unknown_installation_condition_count": len(assets),
            "note": "当前 DesignAsset 没有结构化空间适用和安装证据字段，未知不视为满足",
        },
        "artifact_coverage": _asset_artifact_coverage(db_session, tenant_id, assets),
    }

    findings: list[dict[str, Any]] = []
    for error in validate_category_registry():
        findings.append({"severity": "error", "code": "registry_invalid", "message": error})
    for name in registry_baseline_report()["furniture_catalog_coverage"]["unmapped_names"]:
        findings.append(
            {
                "severity": "error",
                "code": "legacy_catalog_name_unmapped",
                "message": f"现有家具目录名称未映射到标准类别：{name}",
            }
        )
    if category_rows["alias_or_code_conflicts"]:
        findings.append(
            {
                "severity": "error",
                "code": "category_alias_conflict",
                "message": "可见类别的编码或别名存在多归属冲突",
                "details": category_rows["alias_or_code_conflicts"],
            }
        )
    if category_rows["pending_registry_conflicts"]:
        findings.append(
            {
                "severity": "error",
                "code": "pending_registry_conflict",
                "message": "待播种标准类别与租户现有 code 或 alias 冲突，迁移前需要人工审核",
                "details": category_rows["pending_registry_conflicts"],
            }
        )
    if category_rows["invalid_layout_category_codes"]:
        findings.append(
            {
                "severity": "error",
                "code": "invalid_layout_category_projection",
                "message": "数据库类别包含未注册的 layout_category",
                "details": category_rows["invalid_layout_category_codes"],
            }
        )
    if assets_without_category_row:
        findings.append(
            {
                "severity": "warning",
                "code": "asset_category_row_missing",
                "message": "资产引用了当前租户不可见的类别编码",
                "details": assets_without_category_row,
            }
        )
    if assets_with_unmapped_category:
        findings.append(
            {
                "severity": "warning",
                "code": "asset_category_unmapped",
                "message": "资产所属的租户自定义类别没有 layout_category 映射",
                "details": assets_with_unmapped_category,
            }
        )

    return {
        "status": "available",
        "tenant_id": tenant_id,
        "category_rows": category_rows,
        "asset_coverage": asset_coverage,
        "style_kit_references": _style_kit_references(db_session),
        "layout_history_references": _layout_history_references(db_session, tenant_id),
        "findings": findings,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument(
        "--metadata-only",
        action="store_true",
        help="只输出注册表和现有代码目录覆盖，不连接数据库",
    )
    parser.add_argument(
        "--fail-on-error",
        action="store_true",
        help="发现 error 级问题时以退出码 2 结束",
    )
    return parser.parse_args(argv)


def _baseline_findings(baseline: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for error in baseline["registry_validation_errors"]:
        findings.append({"severity": "error", "code": "registry_invalid", "message": error})
    for error in baseline["legacy_layout_projection"]["validation_errors"]:
        findings.append(
            {
                "severity": "error",
                "code": "legacy_projection_invalid",
                "message": error,
            }
        )
    for name in baseline["furniture_catalog_coverage"]["unmapped_names"]:
        findings.append(
            {
                "severity": "error",
                "code": "legacy_catalog_name_unmapped",
                "message": f"现有家具目录名称未映射到标准类别：{name}",
            }
        )
    return findings


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    baseline = registry_baseline_report()
    report: dict[str, Any] = {
        "baseline": baseline,
        "findings": _baseline_findings(baseline),
    }
    if args.metadata_only:
        report["database"] = {"status": "skipped", "reason": "metadata_only"}
    else:
        try:
            with SessionLocal() as db_session:
                report["database"] = database_audit_report(db_session, args.tenant_id)
        except SQLAlchemyError as error:
            report["database"] = {
                "status": "unavailable",
                "error_type": type(error).__name__,
                "message": "数据库不可访问；未执行任何写操作",
            }
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 1

    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    findings = report["findings"]
    findings.extend(report.get("database", {}).get("findings", []))
    if args.fail_on_error and any(item.get("severity") == "error" for item in findings):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
