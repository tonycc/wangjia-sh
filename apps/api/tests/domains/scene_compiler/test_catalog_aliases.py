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


def test_static_fallback_preserved_for_generic_assets(db_session: Session) -> None:
    """仅存在通用 table 资产时，coffee_table/dining slot 应回退到 table（审查 P1）。"""
    seed_global_categories(db_session)
    db_session.commit()
    mapping = load_semantic_category_map(db_session, tenant_id=DEFAULT_TENANT_ID)

    # 静态跨类别回退应保留：coffee_table/dining 候选包含 table
    assert "table" in mapping["coffee_table"]
    assert "table" in mapping["dining"]
    # table 自身也可命中 coffee_table
    assert "coffee_table" in mapping["table"]
