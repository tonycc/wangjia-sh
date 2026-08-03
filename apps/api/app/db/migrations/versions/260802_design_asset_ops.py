"""Add versioned design asset operations metadata.

Revision ID: 260802_design_asset_ops
Revises: 260730_optional_product_brand
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "260802_design_asset_ops"
down_revision: str | None = "260730_optional_product_brand"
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
    op.add_column(
        "design_assets",
        sa.Column("active_version_id", sa.String(length=36), nullable=True),
    )

    op.create_table(
        "design_asset_versions",
        sa.Column("design_asset_id", sa.String(length=36), nullable=False),
        sa.Column("content_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("license_status", sa.String(length=16), nullable=False),
        sa.Column("license_name", sa.String(length=128), nullable=True),
        sa.Column("license_source_url", sa.String(length=512), nullable=True),
        sa.Column("quality_status", sa.String(length=16), nullable=False),
        sa.Column("width_mm", sa.Float(), nullable=True),
        sa.Column("depth_mm", sa.Float(), nullable=True),
        sa.Column("height_mm", sa.Float(), nullable=True),
        sa.Column("default_orientation_deg", sa.Float(), nullable=False),
        sa.Column("anchor_json", sa.JSON(), nullable=True),
        sa.Column("bounding_box_json", sa.JSON(), nullable=True),
        sa.Column("canonical_frame_version", sa.Integer(), nullable=True),
        sa.Column("source_to_canonical_matrix_json", sa.JSON(), nullable=True),
        sa.Column("canonical_bounds_json", sa.JSON(), nullable=True),
        sa.Column("canonical_forward_axis", sa.String(length=8), nullable=True),
        sa.Column("source_uri", sa.String(length=512), nullable=True),
        sa.Column("source_registry", sa.String(length=64), nullable=True),
        sa.Column("source_object_path", sa.String(length=512), nullable=True),
        sa.Column("source_content_hash", sa.String(length=64), nullable=True),
        sa.Column("source_byte_size", sa.Integer(), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "design_asset_id",
            "content_version",
            name="uq_design_asset_versions_asset_version",
        ),
    )
    op.create_foreign_key(
        "fk_design_assets_active_version",
        "design_assets",
        "design_asset_versions",
        ["active_version_id"],
        ["id"],
    )
    op.create_index(
        "ix_design_asset_versions_tenant_id",
        "design_asset_versions",
        ["tenant_id"],
    )
    op.create_index(
        "ix_design_asset_versions_tenant_asset",
        "design_asset_versions",
        ["tenant_id", "design_asset_id"],
    )
    op.create_index(
        "ix_design_asset_versions_tenant_status",
        "design_asset_versions",
        ["tenant_id", "status"],
    )

    for column in (
        sa.Column("design_asset_version_id", sa.String(length=36), nullable=True),
        sa.Column("object_path", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("pixel_width", sa.Integer(), nullable=True),
        sa.Column("pixel_height", sa.Integer(), nullable=True),
    ):
        op.add_column("design_asset_lods", column)
    op.create_foreign_key(
        "fk_design_asset_lods_version",
        "design_asset_lods",
        "design_asset_versions",
        ["design_asset_version_id"],
        ["id"],
    )

    op.create_table(
        "design_asset_reviews",
        sa.Column("design_asset_id", sa.String(length=36), nullable=False),
        sa.Column("design_asset_version_id", sa.String(length=36), nullable=False),
        sa.Column("review_type", sa.String(length=16), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=2000), nullable=True),
        sa.Column("evidence_json", sa.JSON(), nullable=True),
        sa.Column("policy_version", sa.String(length=64), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.ForeignKeyConstraint(["design_asset_version_id"], ["design_asset_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_design_asset_reviews_tenant_id",
        "design_asset_reviews",
        ["tenant_id"],
    )
    op.create_index(
        "ix_design_asset_reviews_tenant_version",
        "design_asset_reviews",
        ["tenant_id", "design_asset_version_id"],
    )

    # 将已存在的逻辑资产投影为 v1 工作版本；不改变旧资产生命周期，也不伪造
    # plan_2d/质量/授权通过状态。后续运营人员可在新版本中补齐交付文件。
    connection = op.get_bind()
    version_table = sa.Table(
        "design_asset_versions", sa.MetaData(), autoload_with=connection
    )
    rows = connection.execute(
        sa.text(
            """
            SELECT id, tenant_id, content_version, status, license_status,
                   license_name, license_source_url, quality_status, width_mm,
                   depth_mm, height_mm, default_orientation_deg, source_uri,
                   source_registry, canonical_frame_version,
                   source_to_canonical_matrix_json, canonical_bounds_json,
                   canonical_forward_axis
            FROM design_assets
            WHERE deleted_at IS NULL
            """
        )
    ).mappings()
    for row in rows:
        version_id = str(uuid4())
        now = datetime.now(UTC)
        connection.execute(
            version_table.insert().values(
                tenant_id=row["tenant_id"],
                id=version_id,
                created_at=now,
                created_by=None,
                updated_at=now,
                updated_by=None,
                deleted_at=None,
                version=1,
                design_asset_id=row["id"],
                content_version=row["content_version"],
                status=row["status"],
                license_status=row["license_status"],
                license_name=row["license_name"],
                license_source_url=row["license_source_url"],
                quality_status=row["quality_status"],
                width_mm=row["width_mm"],
                depth_mm=row["depth_mm"],
                height_mm=row["height_mm"],
                default_orientation_deg=row["default_orientation_deg"],
                source_uri=row["source_uri"],
                source_registry=row["source_registry"],
                canonical_frame_version=row["canonical_frame_version"],
                source_to_canonical_matrix_json=row["source_to_canonical_matrix_json"],
                canonical_bounds_json=row["canonical_bounds_json"],
                canonical_forward_axis=row["canonical_forward_axis"],
            )
        )
        connection.execute(
            sa.text(
                "UPDATE design_assets SET active_version_id = :version_id "
                "WHERE id = :asset_id AND status = 'active'"
            ),
            {"version_id": version_id, "asset_id": row["id"]},
        )
        connection.execute(
            sa.text(
                "UPDATE design_asset_lods SET design_asset_version_id = :version_id "
                "WHERE design_asset_id = :asset_id AND content_version = :content_version"
            ),
            {
                "version_id": version_id,
                "asset_id": row["id"],
                "content_version": row["content_version"],
            },
        )


def downgrade() -> None:
    op.drop_index("ix_design_asset_reviews_tenant_version", table_name="design_asset_reviews")
    op.drop_index("ix_design_asset_reviews_tenant_id", table_name="design_asset_reviews")
    op.drop_table("design_asset_reviews")
    op.drop_constraint("fk_design_asset_lods_version", "design_asset_lods", type_="foreignkey")
    for name in (
        "pixel_height",
        "pixel_width",
        "mime_type",
        "object_path",
        "design_asset_version_id",
    ):
        op.drop_column("design_asset_lods", name)
    op.drop_index("ix_design_asset_versions_tenant_status", table_name="design_asset_versions")
    op.drop_index("ix_design_asset_versions_tenant_asset", table_name="design_asset_versions")
    op.drop_index("ix_design_asset_versions_tenant_id", table_name="design_asset_versions")
    op.drop_constraint("fk_design_assets_active_version", "design_assets", type_="foreignkey")
    op.drop_table("design_asset_versions")
    op.drop_column("design_assets", "active_version_id")
