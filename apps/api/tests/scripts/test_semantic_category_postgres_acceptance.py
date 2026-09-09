"""006 的显式隔离 PostgreSQL 验收；默认跳过，绝不回退到业务连接配置。"""

import importlib
import os
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.domains.design_assets.models import DesignAsset, DesignAssetSemanticCategory
from scripts.migrate_semantic_layout_categories import (
    _apply_plan,
    _restore_manifest,
    tenant_migration_report,
)


@pytest.fixture
def isolated_db():
    dsn = os.environ.get("SEM_LAYOUT_REHEARSAL_DATABASE_URL")
    if not dsn:
        pytest.skip("需显式提供已迁移的隔离 PostgreSQL 验收库")
    url = make_url(dsn)
    assert url.get_backend_name() == "postgresql"
    assert url.host in {"127.0.0.1", "localhost"}
    assert url.database == "semantic_acceptance"
    engine = create_engine(url)
    try:
        with engine.connect() as connection, connection.begin():
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                "260909_wall_cabinet_rug"
            )
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db
                db.rollback()
    finally:
        engine.dispose()


@pytest.mark.parametrize("code,aliases", [
    ("desk", []), ("custom-book", ["bookshelf"]),
    ("rug", []), ("custom-wall-cabinet", ["kitchen_wall_cabinet"]),
])
def test_registry_conflict_does_not_change_global_rows(isolated_db, code, aliases):
    db = isolated_db
    db.add(DesignAssetSemanticCategory(
        id=str(uuid4()), tenant_id="sem006-conflict", code=code,
        label="隔离冲突样本", aliases_json=aliases,
    ))
    db.flush()
    table = DesignAssetSemanticCategory.__table__
    query = select(table).where(table.c.tenant_id == "*").order_by(table.c.id)
    before = list(db.execute(query))
    migration = importlib.import_module(
        "app.db.migrations.versions.260909_wall_cabinet_rug"
        if code in {"rug", "custom-wall-cabinet"}
        else "app.db.migrations.versions.260907_semantic_category_registry"
    )
    with Operations.context(MigrationContext.configure(db.connection())):
        with pytest.raises(RuntimeError, match="aborted before writes|冲突"):
            migration.upgrade()
    assert list(db.execute(query)) == before
    assert len(before) == 42


def test_postgres_backfill_preserves_custom_and_checks_restore_version(isolated_db):
    db = isolated_db
    tenant = "sem006-backfill"
    db.add(DesignAssetSemanticCategory(
        id=str(uuid4()), tenant_id=tenant, code="storage", label="合法自定义",
        aliases_json=[],
    ))
    assets = []
    for category in ("closet", "storage"):
        asset = DesignAsset(
            id=str(uuid4()), tenant_id=tenant, code=category, name="隔离模型",
            semantic_category=category, asset_kind="model", content_version="v1",
            status="draft", license_status="unverified", quality_status="pending",
            default_orientation_deg=0, version=1,
        )
        db.add(asset)
        assets.append(asset)
    db.flush()
    plan = tenant_migration_report(db, tenant)
    assert plan["planned_update_count"] == 1
    assert _apply_plan(db, plan, actor_id="sem006-test") == 0
    db.flush()
    assert (assets[0].semantic_category, assets[0].version) == ("wardrobe", 2)
    assert (assets[1].semantic_category, assets[1].version) == ("storage", 1)
    manifest = plan["planned_updates"]
    assert _restore_manifest(db, tenant, manifest, actor_id="sem006-test") == 1
    assert assets[0].semantic_category == "wardrobe"
    assert _restore_manifest(db, tenant, manifest, actor_id="sem006-test", apply=True) == 1
    db.flush()
    assert (assets[0].semantic_category, assets[0].version) == ("closet", 3)
    with pytest.raises(RuntimeError, match="recovery precondition"):
        _restore_manifest(db, tenant, manifest, actor_id="sem006-test", apply=True)
    newer_plan = tenant_migration_report(db, tenant)
    assets[0].version = 4
    db.flush()
    with pytest.raises(RuntimeError, match="changed since dry-run"):
        _apply_plan(db, newer_plan, actor_id="sem006-test")
    assert (assets[0].semantic_category, assets[0].version) == ("closet", 4)
