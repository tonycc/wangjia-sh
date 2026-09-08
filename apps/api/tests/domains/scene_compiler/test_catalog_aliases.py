"""catalog 动态类别映射与名称提示的别名反向匹配测试（ASSET / 审查 P2#12）。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.domains.design_assets.semantic_categories import seed_global_categories
from app.domains.scene_compiler.catalog import (
    load_name_hints,
    load_semantic_category_map,
)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def test_alias_maps_back_to_canonical_category(db_session: Session) -> None:
    seed_global_categories(db_session)
    db_session.commit()
    mapping = load_semantic_category_map(db_session, tenant_id=DEFAULT_TENANT_ID)

    # 历史 StyleKit 值 closet/lamp/bathroom 作为别名应能解析到规范类别
    assert "wardrobe" in mapping["closet"]
    assert "lighting" in mapping["lamp"]
    assert "toilet" in mapping["bathroom"]
    # 规范 code 自身仍可命中
    assert "wardrobe" in mapping["wardrobe"]


def test_name_hints_include_text_aliases(db_session: Session) -> None:
    seed_global_categories(db_session)
    db_session.commit()
    hints = dict(load_name_hints(db_session, tenant_id=DEFAULT_TENANT_ID))

    # label 与文本别名都应成为名称提示
    assert hints["衣柜"] == "wardrobe"
    assert hints["closet"] == "wardrobe"
    assert hints["lamp"] == "lighting"


def test_standard_categories_do_not_cross_match_generic_assets(db_session: Session) -> None:
    """标准类别只匹配自身，通用 table 不再替代茶几或餐桌。"""
    seed_global_categories(db_session)
    db_session.commit()
    mapping = load_semantic_category_map(db_session, tenant_id=DEFAULT_TENANT_ID)

    assert mapping["coffee_table"] == ("coffee_table",)
    assert mapping["dining_table"] == ("dining_table",)
    assert mapping["table"] == ("table",)


@pytest.mark.parametrize("required_category", ["dining_table", "dining_chair", "dining_set"])
def test_dining_categories_exclude_legacy_and_other_members(
    db_session: Session, required_category: str,
) -> None:
    """真实目录加载后各餐区类别仅匹配自身，历史 dining 不推断成单桌或整组。"""
    seed_global_categories(db_session)
    db_session.commit()
    mapping = load_semantic_category_map(db_session, tenant_id=DEFAULT_TENANT_ID)

    assert mapping[required_category] == (required_category,)
    assert "dining" not in mapping[required_category]
    assert "餐桌椅" not in mapping[required_category]
