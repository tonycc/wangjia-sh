from sqlalchemy import CheckConstraint, UniqueConstraint

from app.db import models as _models  # noqa: F401
from app.db.base import Base


def test_metadata_contains_core_tables() -> None:
    assert set(Base.metadata.tables) >= {
        "users",
        "daily_quota_ledger",
        "floor_plan_snapshots",
        "structure_snapshots",
        "style_templates",
        "style_reference_assets",
        "render_jobs",
        "render_scenes",
        "render_assets",
        "render_quality_reports",
        "scene_spec_snapshots",
        "design_assets",
        "compiled_scene_artifacts",
        "consult_leads",
        "consult_lead_followups",
        "projects_projects",
        "projects_project_products",
    }


def test_quantity_model_versions_include_plugin_model_metadata() -> None:
    model_versions = Base.metadata.tables["quantities_model_versions"]

    assert model_versions.columns["model_version_no"].nullable is True
    assert model_versions.columns["update_content"].nullable is True


def test_metadata_contains_phone_privacy_columns() -> None:
    users = Base.metadata.tables["users"]
    consult_leads = Base.metadata.tables["consult_leads"]

    assert "phone_hash" in users.columns
    assert "phone_hash" in consult_leads.columns


def test_consult_leads_allow_independent_submissions() -> None:
    consult_leads = Base.metadata.tables["consult_leads"]

    assert consult_leads.columns["render_job_id"].nullable is True
    assert consult_leads.columns["floor_plan_snapshot_id"].nullable is True
    assert consult_leads.columns["style_template_id"].nullable is True


def test_style_templates_include_style_kit_columns() -> None:
    style_templates = Base.metadata.tables["style_templates"]
    assert "style_kit_schema_version" in style_templates.columns
    assert "style_kit_revision" in style_templates.columns
    assert "style_kit_config" in style_templates.columns
    assert "style_kit_content_hash" in style_templates.columns


def test_structure_snapshots_include_wall_edit_lineage_contract() -> None:
    snapshots = Base.metadata.tables["structure_snapshots"]

    assert {
        "source_structure_snapshot_id",
        "created_by_user_id",
        "edit_revision",
        "edit_request_id",
        "edit_operations",
    }.issubset(snapshots.columns.keys())
    assert snapshots.columns["source_structure_snapshot_id"].nullable is True
    assert snapshots.columns["created_by_user_id"].nullable is True
    assert snapshots.columns["edit_revision"].nullable is False
    assert snapshots.columns["edit_request_id"].nullable is True
    assert snapshots.columns["edit_operations"].nullable is True

    unique_columns = {
        tuple(column.name for column in constraint.columns)
        for constraint in snapshots.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("created_by_user_id", "edit_request_id") in unique_columns

    foreign_key_targets = {
        foreign_key.parent.name: (
            f"{foreign_key.column.table.name}.{foreign_key.column.name}"
        )
        for foreign_key in snapshots.foreign_keys
    }
    assert foreign_key_targets["source_structure_snapshot_id"] == "structure_snapshots.id"
    assert foreign_key_targets["created_by_user_id"] == "users.id"

    indexes = {
        index.name: tuple(column.name for column in index.columns)
        for index in snapshots.indexes
    }
    assert indexes["ix_structure_snapshots_source_structure_snapshot_id"] == (
        "source_structure_snapshot_id",
    )
    assert indexes["ix_structure_snapshots_created_by_user_id"] == (
        "created_by_user_id",
    )


def test_style_reference_assets_include_versioned_review_contract() -> None:
    assets = Base.metadata.tables["style_reference_assets"]
    assert {
        "tenant_id",
        "style_template_id",
        "room_family",
        "object_path",
        "content_hash",
        "mime_type",
        "width",
        "height",
        "byte_size",
        "revision",
        "status",
    }.issubset(assets.columns.keys())
    # 质量/授权审核列已随 260822_drop_style_ref_review 移除
    assert "quality_status" not in assets.columns.keys()
    assert "license_status" not in assets.columns.keys()
    unique_columns = {
        tuple(column.name for column in constraint.columns)
        for constraint in assets.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert (
        "tenant_id",
        "style_template_id",
        "room_family",
        "revision",
    ) in unique_columns


def test_render_002_identity_columns_are_declared() -> None:
    design_assets = Base.metadata.tables["design_assets"]
    render_assets = Base.metadata.tables["render_assets"]
    render_attempts = Base.metadata.tables["render_attempts"]

    for name in {
        "applicable_room_type_codes_json",
        "canonical_frame_version",
        "source_to_canonical_matrix_json",
        "canonical_bounds_json",
        "canonical_forward_axis",
    }:
        assert name in design_assets.columns

    assert "renderer_config_snapshot_json" in Base.metadata.tables["render_jobs"].columns

    for name in {
        "variant",
        "object_path",
        "content_hash",
        "mime_type",
        "provenance_manifest_json",
    }:
        assert name in render_assets.columns

    for name in {
        "input_hash",
        "output_manifest_hash",
        "runtime_version_json",
    }:
        assert name in render_attempts.columns


def test_unique_constraints_are_declared() -> None:
    users = Base.metadata.tables["users"]
    style_templates = Base.metadata.tables["style_templates"]
    daily_quota_ledger = Base.metadata.tables["daily_quota_ledger"]
    render_jobs = Base.metadata.tables["render_jobs"]

    user_unique_columns = {
        tuple(constraint.columns.keys())
        for constraint in users.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    style_unique_columns = {
        tuple(constraint.columns.keys())
        for constraint in style_templates.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    quota_unique_columns = {
        tuple(constraint.columns.keys())
        for constraint in daily_quota_ledger.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    render_job_unique_columns = {
        tuple(constraint.columns.keys())
        for constraint in render_jobs.constraints
        if isinstance(constraint, UniqueConstraint)
    }

    assert ("openid",) in user_unique_columns
    assert ("code",) in style_unique_columns
    assert ("user_id", "quota_date", "render_job_id", "entry_type") in quota_unique_columns
    assert ("user_id", "idempotency_key") in render_job_unique_columns


def test_render_job_status_check_constraint_matches_contract() -> None:
    render_jobs = Base.metadata.tables["render_jobs"]
    check_constraints = [
        constraint
        for constraint in render_jobs.constraints
        if isinstance(constraint, CheckConstraint)
    ]

    assert any("status" in str(constraint.sqltext) for constraint in check_constraints)
    assert any("PARTIAL_READY" in str(constraint.sqltext) for constraint in check_constraints)


def test_core_foreign_keys_are_declared() -> None:
    metadata = Base.metadata

    expected_foreign_keys = {
        "daily_quota_ledger": {"users.id", "render_jobs.id"},
        "structure_snapshots": {
            "floor_plan_snapshots.id",
            "structure_snapshots.id",
            "users.id",
        },
        "render_jobs": {
            "users.id",
            "floor_plan_snapshots.id",
            "structure_snapshots.id",
            "style_templates.id",
        },
        "render_scenes": {"render_jobs.id", "scene_spec_snapshots.id"},
        "scene_spec_snapshots": {"structure_snapshots.id"},
        "render_assets": {"render_scenes.id"},
        "render_quality_reports": {
            "render_scenes.id",
            "render_assets.id",
            "render_attempts.id",
        },
        "consult_leads": {
            "users.id",
            "render_jobs.id",
            "floor_plan_snapshots.id",
            "style_templates.id",
        },
        "consult_lead_followups": {"consult_leads.id"},
    }

    for table_name, expected_targets in expected_foreign_keys.items():
        actual_targets = {
            f"{foreign_key.column.table.name}.{foreign_key.column.name}"
            for foreign_key in metadata.tables[table_name].foreign_keys
        }
        assert expected_targets.issubset(actual_targets)


def test_quantity_components_reference_project_products() -> None:
    components = Base.metadata.tables["quantities_components"]

    assert components.columns["project_product_id"].nullable is True
    assert components.columns["quantity_tag"].nullable is True
    foreign_key_targets = {
        f"{foreign_key.column.table.name}.{foreign_key.column.name}"
        for foreign_key in components.foreign_keys
    }
    assert "projects_project_products.id" in foreign_key_targets


def test_retired_pbr_and_shadow_tables_are_not_declared() -> None:
    retired_tables = {
        "pbr_material_assets",
        "material_asset_bindings",
        "shadow_evaluation_runs",
        "shadow_evaluation_cases",
    }

    assert retired_tables.isdisjoint(Base.metadata.tables)


def test_consult_lead_followups_table_contains_tracking_columns() -> None:
    followups = Base.metadata.tables["consult_lead_followups"]

    assert followups.columns["tenant_id"].nullable is False
    assert followups.columns["lead_id"].nullable is False
    assert followups.columns["operator_id"].nullable is False
    assert followups.columns["status"].nullable is False
    assert "note" in followups.columns
    assert "created_at" in followups.columns
    assert "updated_at" in followups.columns


def test_consult_lead_followups_declares_tenant_lead_created_index() -> None:
    followups = Base.metadata.tables["consult_lead_followups"]

    index_columns = {
        index.name: tuple(column.name for column in index.columns)
        for index in followups.indexes
    }

    assert index_columns["ix_consult_lead_followups_tenant_lead_created"] == (
        "tenant_id",
        "lead_id",
        "created_at",
    )
