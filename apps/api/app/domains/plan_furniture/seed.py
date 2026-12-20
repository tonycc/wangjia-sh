"""内置 2D 家具幂等同步种子（不覆盖运营已修改的配置与自定义覆盖图）。"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.domains.identity.models import Tenant
from app.domains.plan_furniture import constants as C
from app.domains.plan_furniture.models import PlanFurnitureItem

SEED_ACTOR = "system:plan-furniture-seed"


def ensure_builtin_plan_furniture(db: Session, tenant_id: str) -> int:
    """确保指定租户拥有全部内置 2D 家具记录；仅补建缺失项，绝不覆盖已有配置。"""
    if not tenant_id:
        return 0
    existing_categories = set(
        db.scalars(
            select(PlanFurnitureItem.semantic_category).where(
                PlanFurnitureItem.tenant_id == tenant_id,
                PlanFurnitureItem.source_kind == C.SOURCE_KIND_BUILTIN,
                PlanFurnitureItem.deleted_at.is_(None),
            )
        ).all()
    )
    rows = [
        {
            "id": str(uuid4()),
            "tenant_id": tenant_id,
            "code": C.builtin_code_for_category(meta.code),
            "name": meta.label,
            "semantic_category": meta.code,
            "space_group": meta.space_group,
            "source_kind": C.SOURCE_KIND_BUILTIN,
            "width_mm": meta.default_width_mm,
            "depth_mm": meta.default_depth_mm,
            "height_mm": meta.default_height_mm,
            "resize_mode": C.RESIZE_MODE_PROPORTIONAL,
            "status": C.STATUS_ACTIVE,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
        for meta in C.BUILTIN_CATEGORY_META_LIST
        if meta.code not in existing_categories
    ]
    if not rows:
        return 0
    # 其他进程或请求可能同时补建，已存在的跳过。
    insert = postgresql.insert if db.get_bind().dialect.name == "postgresql" else sqlite.insert
    statement = (
        insert(PlanFurnitureItem)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "code"],
            index_where=PlanFurnitureItem.deleted_at.is_(None),
        )
        .returning(PlanFurnitureItem.id)
    )
    return len(db.scalars(statement).all())


def seed_builtin_plan_furniture(db: Session) -> int:
    """为所有未删除租户幂等补建内置 2D 家具记录。"""
    tenant_ids = db.scalars(select(Tenant.id).where(Tenant.deleted_at.is_(None))).all()
    return sum(ensure_builtin_plan_furniture(db, tenant_id) for tenant_id in tenant_ids)
