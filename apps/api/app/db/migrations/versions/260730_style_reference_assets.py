"""add versioned style reference assets

Revision ID: 260730_style_reference_assets
Revises: 260729_independent_consult_leads
Create Date: 2026-07-30
"""

import sqlalchemy as sa
from alembic import op

revision = "260730_style_reference_assets"
down_revision = "260729_independent_consult_leads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "style_reference_assets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("style_template_id", sa.String(length=36), nullable=False),
        sa.Column("room_family", sa.String(length=64), nullable=False),
        sa.Column("object_path", sa.String(length=512), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("quality_status", sa.String(length=32), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=True),
        sa.Column("source_url", sa.String(length=1024), nullable=True),
        sa.Column("license_status", sa.String(length=32), nullable=False),
        sa.Column("license_name", sa.String(length=255), nullable=True),
        sa.Column("created_by_identity_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["style_template_id"],
            ["style_templates.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "style_template_id",
            "room_family",
            "revision",
            name="uq_style_reference_asset_revision",
        ),
    )
    op.create_index(
        "ix_style_reference_asset_selection",
        "style_reference_assets",
        [
            "tenant_id",
            "style_template_id",
            "room_family",
            "status",
            "quality_status",
            "license_status",
        ],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_style_reference_asset_selection",
        table_name="style_reference_assets",
    )
    op.drop_table("style_reference_assets")
