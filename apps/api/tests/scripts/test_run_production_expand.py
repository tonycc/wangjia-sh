from __future__ import annotations

from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domains.design_assets.models import DesignAssetSemanticCategory
from app.domains.design_assets.semantic_categories import (
    GLOBAL_CATEGORY_SEED,
    GLOBAL_TENANT_ID,
    seed_global_categories,
)
from scripts.run_production_expand import (
    TARGET_REVISION,
    ProductionExpandBlocked,
    _alembic_config,
    contract_gate_state,
    schema_errors,
    semantic_catalog_errors,
)


def test_contract_gate_allows_only_empty_unversioned_database() -> None:
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        assert contract_gate_state(connection) == "empty_database"

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE unexpected (id INTEGER PRIMARY KEY)"))
    with engine.connect() as connection:
        with pytest.raises(ProductionExpandBlocked, match="has no alembic_version"):
            contract_gate_state(connection)
    engine.dispose()


def test_contract_gate_blocks_existing_database_until_legacy_column_is_removed() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(64))"))
        connection.execute(
            text(
                "CREATE TABLE style_templates ("
                "id VARCHAR(36) PRIMARY KEY, cover_reference_asset_id VARCHAR(36))"
            )
        )
    with engine.connect() as connection:
        with pytest.raises(ProductionExpandBlocked, match="contract migration is required"):
            contract_gate_state(connection)
    engine.dispose()


def test_contract_gate_passes_after_legacy_column_is_removed() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(64))"))
        connection.execute(text("CREATE TABLE style_templates (id VARCHAR(36) PRIMARY KEY)"))
    with engine.connect() as connection:
        assert contract_gate_state(connection) == "contract_complete"
    engine.dispose()


def test_schema_verifier_requires_asset_room_type_column() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE design_assets (id VARCHAR(36) PRIMARY KEY)"))
        assert schema_errors(connection) == [
            "missing design_assets column applicable_room_type_codes_json"
        ]
        connection.execute(
            text(
                "ALTER TABLE design_assets "
                "ADD COLUMN applicable_room_type_codes_json JSON NOT NULL DEFAULT '[]'"
            )
        )
        connection.execute(text("CREATE TABLE render_jobs (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE render_scenes (id VARCHAR(36) PRIMARY KEY)"))
        pending = schema_errors(connection)
        assert pending[:3] == [
            "missing render_jobs column plan_document_json",
            "missing render_jobs column plan_document_sha256",
            "missing render_scenes column plan_room_id",
        ]
        assert "missing table identity_users" in pending
        assert "missing table tenant_system_role_overrides" in pending
        connection.execute(text("ALTER TABLE render_jobs ADD COLUMN plan_document_json JSON"))
        connection.execute(
            text("ALTER TABLE render_jobs ADD COLUMN plan_document_sha256 VARCHAR(64)")
        )
        connection.execute(text("ALTER TABLE render_scenes ADD COLUMN plan_room_id VARCHAR(128)"))
        connection.execute(
            text("CREATE TABLE identity_users (id VARCHAR(36) PRIMARY KEY, phone VARCHAR(32))")
        )
        connection.execute(
            text(
                "CREATE TABLE materials_products ("
                "id VARCHAR(36) PRIMARY KEY, primary_image_key VARCHAR(512), model VARCHAR(128), "
                "valid_until DATE, approval_status VARCHAR(16), import_batch_id VARCHAR(36), "
                "latest_approval_batch_id VARCHAR(36), latest_reject_reason TEXT)"
            )
        )
        connection.execute(text("CREATE TABLE ops_plan_layouts (id VARCHAR(36) PRIMARY KEY)"))
        connection.execute(
            text(
                "CREATE TABLE brand_parties ("
                "id VARCHAR(36) PRIMARY KEY, stock_status VARCHAR(16), "
                "is_annual_standard BOOLEAN)"
            )
        )
        assert "missing brand_parties column supplier_category" in schema_errors(connection)
        connection.execute(
            text("ALTER TABLE brand_parties ADD COLUMN supplier_category VARCHAR(16)")
        )
        connection.execute(
            text(
                "CREATE TABLE identity_organizations ("
                "id VARCHAR(36) PRIMARY KEY, kind VARCHAR(16))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE tenant_memberships ("
                "id VARCHAR(36) PRIMARY KEY, headquarters BOOLEAN NOT NULL DEFAULT 0, "
                "organization_id VARCHAR(36))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE projects_projects ("
                "id VARCHAR(36) PRIMARY KEY, headquarters BOOLEAN NOT NULL DEFAULT 0, "
                "organization_id VARCHAR(36), design_supplier_id VARCHAR(36))"
            )
        )
        connection.execute(
            text("CREATE TABLE support_tickets (id VARCHAR(36) PRIMARY KEY, status VARCHAR(16))")
        )
        connection.execute(
            text(
                "CREATE TABLE tenant_system_role_overrides ("
                "id VARCHAR(36) PRIMARY KEY, role_id VARCHAR(36))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE brand_party_accounts ("
                "id VARCHAR(36) PRIMARY KEY, is_admin BOOLEAN NOT NULL DEFAULT 0)"
            )
        )
        assert "missing table workflow_definitions" in schema_errors(connection)
        connection.execute(
            text(
                "CREATE TABLE quantities_components ("
                "id VARCHAR(36) PRIMARY KEY, strategy VARCHAR(64), confidence NUMERIC(5, 4))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_definitions ("
                "id VARCHAR(36) PRIMARY KEY, scope_type VARCHAR(32))"
            )
        )
        assert "missing workflow_definitions column scope_id" in schema_errors(connection)
        connection.execute(
            text("ALTER TABLE workflow_definitions ADD COLUMN scope_id VARCHAR(36)")
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_definition_nodes ("
                "id VARCHAR(36) PRIMARY KEY, approver_role_id VARCHAR(36))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_definition_node_approvers ("
                "id VARCHAR(36) PRIMARY KEY, node_id VARCHAR(36), identity_user_id VARCHAR(36))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_instances ("
                "id VARCHAR(36) PRIMARY KEY, status VARCHAR(32))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_instance_items ("
                "id VARCHAR(36) PRIMARY KEY, item_status VARCHAR(16))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_tasks ("
                "id VARCHAR(36) PRIMARY KEY, status VARCHAR(16))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_task_assignees ("
                "id VARCHAR(36) PRIMARY KEY, task_id VARCHAR(36), identity_user_id VARCHAR(36))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE workflow_actions ("
                "id VARCHAR(36) PRIMARY KEY, detail_json JSON)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE materials_import_batches ("
                "id VARCHAR(36) PRIMARY KEY, batch_no VARCHAR(64))"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE materials_approval_batches ("
                "id VARCHAR(36) PRIMARY KEY, batch_no VARCHAR(64), "
                "workflow_instance_id VARCHAR(36))"
            )
        )
        assert schema_errors(connection) == [
            "missing table users",
            "missing table user_plans",
            "missing table kujiale_floorplans",
        ]
        connection.execute(
            text("CREATE TABLE user_plans (id VARCHAR(36), document JSON, version INTEGER)")
        )
        connection.execute(
            text("CREATE TABLE kujiale_floorplans (id INTEGER, community_name VARCHAR(128))")
        )
        users = "id VARCHAR(36), login_phone_hash VARCHAR(64), plan_web_session_version INTEGER"
        connection.execute(text(f"CREATE TABLE users ({users}, openid VARCHAR(128) NOT NULL)"))
        assert schema_errors(connection) == ["users.openid must be nullable"]
        connection.execute(text("DROP TABLE users"))
        connection.execute(text(f"CREATE TABLE users ({users}, openid VARCHAR(128))"))
        assert schema_errors(connection) == []
    engine.dispose()


def test_target_revision_matches_alembic_head() -> None:
    heads = ScriptDirectory.from_config(_alembic_config()).get_heads()
    assert heads == [TARGET_REVISION]


def test_semantic_catalog_verifier_detects_and_clears_seed_drift(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'production-expand.db'}")
    Base.metadata.create_all(engine, tables=[DesignAssetSemanticCategory.__table__])

    with Session(engine) as db:
        assert semantic_catalog_errors(db) == [
            "missing global categories: "
            + ",".join(sorted(row[0] for row in GLOBAL_CATEGORY_SEED))
        ]
        seed_global_categories(db)
        db.commit()
        assert semantic_catalog_errors(db) == []

        rug = db.scalar(
            select(DesignAssetSemanticCategory).where(
                DesignAssetSemanticCategory.tenant_id == GLOBAL_TENANT_ID,
                DesignAssetSemanticCategory.code == "rug",
            )
        )
        assert rug is not None
        rug.enabled = False
        db.flush()
        assert semantic_catalog_errors(db) == ["global category rug mismatch: enabled"]

    engine.dispose()
