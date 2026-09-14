"""受控+租户可扩展的设计资产语义类别目录。

全局类别（``tenant_id == DesignAssetSemanticCategory.GLOBAL_TENANT_ID``）由迁移播种，
租户可在全局之上新增自定义类别；租户自定义类别通过 ``layout_category`` 绑定受控
布局词汇，保证场景编译与风格匹配仍然可用。
"""

from __future__ import annotations

from typing import Any
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets.category_registry import (
    CATEGORY_REGISTRY_VERSION,
    ROOM_TYPE_BY_CODE,
    ROOM_TYPES,
    SPATIAL_VOCABULARY_VERSION,
    ZONE_TYPE_BY_CODE,
    normalize_registry_category,
    registry_category,
    registry_codes,
    registry_seed_rows,
)
from app.domains.design_assets.models import DesignAssetSemanticCategory

SEMANTIC_CATEGORY_CATALOG_VERSION = "design-asset-semantic-categories-v2"

# 受控布局词汇（StyleKit/场景编译的空间语义），不开放自定义。
LAYOUT_CATEGORIES: tuple[str, ...] = registry_codes()
LAYOUT_CATEGORY_CODES = frozenset(LAYOUT_CATEGORIES)

GLOBAL_TENANT_ID = DesignAssetSemanticCategory.GLOBAL_TENANT_ID

# (code, label, layout_category, aliases, sort_order)
GLOBAL_CATEGORY_SEED = registry_seed_rows()


def pending_global_seed_conflicts(db: Session) -> dict[str, dict[str, list[str]]]:
    """返回会被新增全局 code/alias 遮蔽的租户值，供迁移与报告共用。"""

    tenant_owners: dict[str, set[str]] = {}
    for row in db.scalars(
        select(DesignAssetSemanticCategory).where(
            DesignAssetSemanticCategory.tenant_id != GLOBAL_TENANT_ID
        )
    ).all():
        for value in (row.code, *(row.aliases_json or [])):
            normalized = str(value).strip().lower()
            if normalized:
                tenant_owners.setdefault(normalized, set()).add(row.code)

    registry_owners: dict[str, set[str]] = {}
    for code, _label, _layout, aliases, _sort_order in GLOBAL_CATEGORY_SEED:
        for value in (code, *aliases):
            normalized = str(value).strip().lower()
            if normalized:
                registry_owners.setdefault(normalized, set()).add(code)

    return {
        value: {
            "registry_codes": sorted(registry_owners[value]),
            "existing_tenant_codes": sorted(tenant_owners[value]),
        }
        for value in sorted(tenant_owners.keys() & registry_owners.keys())
    }


def seed_global_categories(db: Session) -> None:
    """播种并校正全局类别（migration 与测试建库共用，幂等）。"""
    conflicts = pending_global_seed_conflicts(db)
    if conflicts:
        raise ValueError(f"global semantic category seed conflicts: {conflicts}")

    existing = {
        row.code: row
        for row in db.scalars(
            select(DesignAssetSemanticCategory).where(
                DesignAssetSemanticCategory.tenant_id == GLOBAL_TENANT_ID
            )
        ).all()
    }
    for code, label, layout_category, aliases, sort_order in GLOBAL_CATEGORY_SEED:
        row = existing.get(code)
        if row is None:
            row = DesignAssetSemanticCategory(
                id=(str(uuid5(NAMESPACE_URL, f"semantic-category-{code}"))
                    if len(f"semantic-category-{code}") > 36 else f"semantic-category-{code}"),
                tenant_id=GLOBAL_TENANT_ID,
                code=code,
            )
            db.add(row)
        row.label = label
        row.layout_category = layout_category
        row.aliases_json = aliases
        row.enabled = True
        row.sort_order = sort_order
    db.flush()


def _rows(db: Session, tenant_id: str, *, enabled_only: bool) -> list[DesignAssetSemanticCategory]:
    stmt = select(DesignAssetSemanticCategory).where(
        DesignAssetSemanticCategory.tenant_id.in_([GLOBAL_TENANT_ID, tenant_id]),
        DesignAssetSemanticCategory.deleted_at.is_(None),
    )
    if enabled_only:
        stmt = stmt.where(DesignAssetSemanticCategory.enabled.is_(True))
    return list(
        db.scalars(
            stmt.order_by(
                DesignAssetSemanticCategory.sort_order,
                DesignAssetSemanticCategory.created_at,
                # 同 sort_order/created_at 行由 id 消歧，保证 resolver 消费顺序稳定
                DesignAssetSemanticCategory.id,
            )
        ).all()
    )


def resolve_category(
    db: Session, tenant_id: str, value: str, *, enabled_only: bool = True
) -> DesignAssetSemanticCategory | None:
    """按 code 或别名解析类别；租户自定义优先于全局同 code（理论上唯一约束已挡）。"""
    normalized = value.strip().lower()
    if not normalized:
        return None
    for row in _rows(db, tenant_id, enabled_only=enabled_only):
        if row.code == normalized:
            return row
    for row in _rows(db, tenant_id, enabled_only=enabled_only):
        aliases = [str(item).lower() for item in (row.aliases_json or [])]
        if normalized in aliases:
            return row
    return None


def normalize_semantic_category(db: Session, tenant_id: str, value: str) -> str:
    row = resolve_category(db, tenant_id, value)
    if row is None:
        raise ValueError(f"unsupported semantic category: {value!r}")
    return row.code


def semantic_category_catalog_document(db: Session, tenant_id: str) -> dict[str, Any]:
    def recommendation_projection(row: DesignAssetSemanticCategory) -> dict[str, Any]:
        target = normalize_registry_category(row.layout_category or row.code)
        definition = registry_category(target) if target else None
        contexts: list[dict[str, Any]] = []
        if definition is not None:
            for context in definition.recommended_contexts:
                room = ROOM_TYPE_BY_CODE[context.room_type_code]
                zone = ZONE_TYPE_BY_CODE.get(context.zone_type_code or "")
                contexts.append(
                    {
                        "room_type_code": room.code,
                        "room_type_label": room.label,
                        "zone_type_code": zone.code if zone else None,
                        "zone_type_label": zone.label if zone else None,
                        "priority": context.priority,
                    }
                )
        return {
            "recommended_contexts": contexts,
            "recommendation_source": (
                "system_registry"
                if target == row.code
                else "layout_category_mapping"
                if target
                else "none"
            ),
            "recommendation_status": "provided" if definition else "unmapped",
            "recommendation_version": (
                f"{CATEGORY_REGISTRY_VERSION}+{SPATIAL_VOCABULARY_VERSION}"
                if definition
                else CATEGORY_REGISTRY_VERSION
            ),
        }

    categories = [
        {
            "code": row.code,
            "label": row.label,
            "layout_category": row.layout_category,
            "aliases": list(row.aliases_json or []),
            "enabled": row.enabled,
            "custom": row.tenant_id != GLOBAL_TENANT_ID,
            **recommendation_projection(row),
        }
        for row in _rows(db, tenant_id, enabled_only=False)
    ]
    return {
        "schema_version": SEMANTIC_CATEGORY_CATALOG_VERSION,
        "layout_categories": list(LAYOUT_CATEGORIES),
        "room_types": [{"code": item.code, "label": item.label} for item in ROOM_TYPES],
        "categories": categories,
    }
