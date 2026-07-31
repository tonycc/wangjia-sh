from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import Tenant
from app.domains.material.models import (
    MaterialCategory,
    MaterialTag,
    MaterialTagGroup,
)
from app.domains.material.seed import (
    DEFAULT_MATERIAL_CATEGORIES,
    DEFAULT_MATERIAL_TAG_GROUPS,
    material_seed_id,
    seed_default_material_catalog,
)

TENANT_ID = "material-seed-tenant"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        session.add(
            Tenant(
                id=TENANT_ID,
                code=TENANT_ID,
                name="Material Seed Tenant",
                status="active",
            )
        )
        session.commit()
        yield session


def test_seed_imports_two_level_categories_and_tags(
    db_session: Session,
) -> None:
    seed_default_material_catalog(db_session, tenant_id=TENANT_ID)

    roots = db_session.scalars(
        select(MaterialCategory)
        .where(
            MaterialCategory.tenant_id == TENANT_ID,
            MaterialCategory.parent_id.is_(None),
            MaterialCategory.deleted_at.is_(None),
        )
        .order_by(MaterialCategory.sort_order)
    ).all()
    children = db_session.scalars(
        select(MaterialCategory).where(
            MaterialCategory.tenant_id == TENANT_ID,
            MaterialCategory.parent_id.is_not(None),
            MaterialCategory.deleted_at.is_(None),
        )
    ).all()
    groups = db_session.scalars(
        select(MaterialTagGroup)
        .where(
            MaterialTagGroup.tenant_id == TENANT_ID,
            MaterialTagGroup.deleted_at.is_(None),
        )
        .order_by(MaterialTagGroup.sort_order)
    ).all()
    tags = db_session.scalars(
        select(MaterialTag).where(
            MaterialTag.tenant_id == TENANT_ID,
            MaterialTag.deleted_at.is_(None),
        )
    ).all()

    assert [root.name for root in roots] == [
        "卫浴五金",
        "厨卫电器",
        "室内装修材料/硬装",
    ]
    assert len(children) == 27
    assert {child.name for child in children} >= {
        "卫浴五金龙头",
        "进口洁具",
        "油烟机",
        "进口厨电",
        "木地板",
        "室内墙地面砖",
    }
    assert [group.name for group in groups] == ["来源属性", "物料部类"]
    assert {tag.name for tag in tags} == {
        "国产",
        "进口",
        "墙面",
        "地面",
        "五金",
        "电器",
        "门",
        "床品",
        "智能",
    }


def test_seed_is_idempotent_and_preserves_tenant_changes(
    db_session: Session,
) -> None:
    seed_default_material_catalog(db_session, tenant_id=TENANT_ID)
    category = db_session.scalar(
        select(MaterialCategory).where(
            MaterialCategory.tenant_id == TENANT_ID,
            MaterialCategory.code == "sanitary_hardware",
        )
    )
    tag = db_session.scalar(
        select(MaterialTag).where(
            MaterialTag.tenant_id == TENANT_ID,
            MaterialTag.code == "imported",
        )
    )
    assert category is not None
    assert tag is not None
    category.name = "自定义卫浴五金"
    tag.deleted_at = datetime.now(UTC)
    db_session.commit()

    seed_default_material_catalog(db_session, tenant_id=TENANT_ID)

    category_count = db_session.scalar(
        select(func.count()).select_from(MaterialCategory).where(
            MaterialCategory.tenant_id == TENANT_ID
        )
    )
    group_count = db_session.scalar(
        select(func.count()).select_from(MaterialTagGroup).where(
            MaterialTagGroup.tenant_id == TENANT_ID
        )
    )
    tag_count = db_session.scalar(
        select(func.count()).select_from(MaterialTag).where(
            MaterialTag.tenant_id == TENANT_ID
        )
    )
    db_session.refresh(category)
    db_session.refresh(tag)

    expected_category_count = len(DEFAULT_MATERIAL_CATEGORIES) + sum(
        len(category_data["children"])
        for category_data in DEFAULT_MATERIAL_CATEGORIES
    )
    expected_tag_count = sum(
        len(group_data["tags"])
        for group_data in DEFAULT_MATERIAL_TAG_GROUPS
    )
    assert category_count == expected_category_count
    assert group_count == len(DEFAULT_MATERIAL_TAG_GROUPS)
    assert tag_count == expected_tag_count
    assert category.name == "自定义卫浴五金"
    assert tag.deleted_at is not None


def test_seed_ids_are_stable_and_tenant_scoped() -> None:
    first = material_seed_id("tenant-a", "category", "sanitary_hardware")
    repeated = material_seed_id(
        "tenant-a", "category", "sanitary_hardware"
    )
    another_tenant = material_seed_id(
        "tenant-b", "category", "sanitary_hardware"
    )

    assert first == repeated
    assert first != another_tenant
