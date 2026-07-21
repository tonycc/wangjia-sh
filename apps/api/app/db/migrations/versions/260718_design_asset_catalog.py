"""add design asset catalog tables

Revision ID: 260718_design_asset
Revises: 260718_scene_spec
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260718_design_asset"
down_revision: str | None = "260718_scene_spec"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "design_assets",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("semantic_category", sa.String(length=64), nullable=False),
        sa.Column("asset_kind", sa.String(length=32), nullable=False),
        sa.Column("content_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("license_status", sa.String(length=16), nullable=False),
        sa.Column("license_name", sa.String(length=128), nullable=True),
        sa.Column("license_source_url", sa.String(length=512), nullable=True),
        sa.Column("source_uri", sa.String(length=512), nullable=True),
        sa.Column("source_registry", sa.String(length=64), nullable=True),
        sa.Column("quality_status", sa.String(length=16), nullable=False),
        sa.Column("width_mm", sa.Float(), nullable=True),
        sa.Column("depth_mm", sa.Float(), nullable=True),
        sa.Column("height_mm", sa.Float(), nullable=True),
        sa.Column("default_orientation_deg", sa.Float(), nullable=False),
        sa.Column("anchor_json", sa.JSON(), nullable=True),
        sa.Column("bounding_box_json", sa.JSON(), nullable=True),
        sa.Column("thumbnail_url", sa.String(length=512), nullable=True),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "code", name="uq_design_assets_tenant_code"
        ),
    )
    op.create_index("ix_design_assets_tenant_id", "design_assets", ["tenant_id"])
    op.create_index(
        "ix_design_assets_tenant_category",
        "design_assets",
        ["tenant_id", "semantic_category"],
    )
    op.create_index(
        "ix_design_assets_tenant_status",
        "design_assets",
        ["tenant_id", "status"],
    )

    op.create_table(
        "design_asset_lods",
        sa.Column("design_asset_id", sa.String(length=36), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("content_version", sa.String(length=64), nullable=False),
        sa.Column("uri", sa.String(length=512), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("byte_size", sa.Integer(), nullable=True),
        sa.Column("triangle_count", sa.Integer(), nullable=True),
        sa.Column("vertex_count", sa.Integer(), nullable=True),
        sa.Column("quality_status", sa.String(length=16), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "design_asset_id",
            "purpose",
            "content_version",
            name="uq_design_asset_lods_asset_purpose_version",
        ),
    )
    op.create_index(
        "ix_design_asset_lods_tenant_id", "design_asset_lods", ["tenant_id"]
    )
    op.create_index(
        "ix_design_asset_lods_tenant_asset",
        "design_asset_lods",
        ["tenant_id", "design_asset_id"],
    )

    op.create_table(
        "pbr_material_assets",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("semantic_category", sa.String(length=64), nullable=False),
        sa.Column("content_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("license_status", sa.String(length=16), nullable=False),
        sa.Column("license_name", sa.String(length=128), nullable=True),
        sa.Column("license_source_url", sa.String(length=512), nullable=True),
        sa.Column("source_uri", sa.String(length=512), nullable=True),
        sa.Column("source_registry", sa.String(length=64), nullable=True),
        sa.Column("quality_status", sa.String(length=16), nullable=False),
        sa.Column("base_color_uri", sa.String(length=512), nullable=True),
        sa.Column("normal_uri", sa.String(length=512), nullable=True),
        sa.Column("roughness_uri", sa.String(length=512), nullable=True),
        sa.Column("metallic_uri", sa.String(length=512), nullable=True),
        sa.Column("ao_uri", sa.String(length=512), nullable=True),
        sa.Column("texture_set_hash", sa.String(length=64), nullable=True),
        sa.Column("physical_width_mm", sa.Float(), nullable=True),
        sa.Column("physical_height_mm", sa.Float(), nullable=True),
        sa.Column("render_params_json", sa.JSON(), nullable=True),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "code", name="uq_pbr_material_assets_tenant_code"
        ),
    )
    op.create_index(
        "ix_pbr_material_assets_tenant_id", "pbr_material_assets", ["tenant_id"]
    )
    op.create_index(
        "ix_pbr_material_assets_tenant_category",
        "pbr_material_assets",
        ["tenant_id", "semantic_category"],
    )
    op.create_index(
        "ix_pbr_material_assets_tenant_status",
        "pbr_material_assets",
        ["tenant_id", "status"],
    )

    op.create_table(
        "material_asset_bindings",
        sa.Column("material_sku_id", sa.String(length=36), nullable=False),
        sa.Column("pbr_material_asset_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["material_sku_id"], ["materials_skus.id"]),
        sa.ForeignKeyConstraint(
            ["pbr_material_asset_id"], ["pbr_material_assets.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "material_sku_id",
            "pbr_material_asset_id",
            name="uq_material_asset_bindings_tenant_sku_asset",
        ),
    )
    op.create_index(
        "ix_material_asset_bindings_tenant_id",
        "material_asset_bindings",
        ["tenant_id"],
    )
    op.create_index(
        "ix_material_asset_bindings_tenant_sku",
        "material_asset_bindings",
        ["tenant_id", "material_sku_id"],
    )
    op.create_index(
        "uq_material_asset_bindings_active_primary",
        "material_asset_bindings",
        ["tenant_id", "material_sku_id"],
        unique=True,
        sqlite_where=sa.text(
            "is_primary = 1 AND status = 'active' AND deleted_at IS NULL"
        ),
        postgresql_where=sa.text(
            "is_primary = true AND status = 'active' AND deleted_at IS NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_material_asset_bindings_active_primary",
        table_name="material_asset_bindings",
    )
    op.drop_index(
        "ix_material_asset_bindings_tenant_sku",
        table_name="material_asset_bindings",
    )
    op.drop_index(
        "ix_material_asset_bindings_tenant_id",
        table_name="material_asset_bindings",
    )
    op.drop_table("material_asset_bindings")

    op.drop_index(
        "ix_pbr_material_assets_tenant_status", table_name="pbr_material_assets"
    )
    op.drop_index(
        "ix_pbr_material_assets_tenant_category", table_name="pbr_material_assets"
    )
    op.drop_index("ix_pbr_material_assets_tenant_id", table_name="pbr_material_assets")
    op.drop_table("pbr_material_assets")

    op.drop_index(
        "ix_design_asset_lods_tenant_asset", table_name="design_asset_lods"
    )
    op.drop_index("ix_design_asset_lods_tenant_id", table_name="design_asset_lods")
    op.drop_table("design_asset_lods")

    op.drop_index("ix_design_assets_tenant_status", table_name="design_assets")
    op.drop_index("ix_design_assets_tenant_category", table_name="design_assets")
    op.drop_index("ix_design_assets_tenant_id", table_name="design_assets")
    op.drop_table("design_assets")
