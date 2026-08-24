"""Add global style template cover assets and active pointer.

STYLE-COVER-001-P1 expand：新增平台拥有的 ``style_template_cover_assets`` 表与
``style_templates.active_cover_asset_id`` 指针，保留 legacy ``cover_reference_asset_id``
与旧 relationship（双读期间并存）。仅数据库结构，不导入 Storage、不访问网络。
contract migration（删除 legacy 列）属于 P3。

Revision ID: 260823_style_cover_global_asset
Revises: 260822_style_cover_image
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260823_style_cover_global_asset"
down_revision: str | None = "260822_style_cover_image"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "style_template_cover_assets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "style_template_id",
            sa.String(length=36),
            sa.ForeignKey("style_templates.id"),
            nullable=False,
        ),
        sa.Column("object_path", sa.String(length=512), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_name", sa.String(length=128), nullable=True),
        sa.Column("source_url", sa.String(length=512), nullable=True),
        sa.Column("license_name", sa.String(length=128), nullable=True),
        sa.Column("source_tenant_id", sa.String(length=64), nullable=True),
        sa.Column("source_reference_asset_id", sa.String(length=36), nullable=True),
        sa.Column(
            "created_by_identity_user_id",
            sa.String(length=36),
            sa.ForeignKey("identity_users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "style_template_id",
            "content_hash",
            name="uq_style_template_cover_assets_template_hash",
        ),
        sa.UniqueConstraint(
            "object_path", name="uq_style_template_cover_assets_object_path"
        ),
    )
    op.create_index(
        "ix_style_template_cover_assets_template",
        "style_template_cover_assets",
        ["style_template_id"],
    )
    op.add_column(
        "style_templates",
        sa.Column(
            "active_cover_asset_id",
            sa.String(length=36),
            sa.ForeignKey(
                "style_template_cover_assets.id",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("style_templates", "active_cover_asset_id")
    op.drop_index(
        "ix_style_template_cover_assets_template",
        table_name="style_template_cover_assets",
    )
    op.drop_table("style_template_cover_assets")
