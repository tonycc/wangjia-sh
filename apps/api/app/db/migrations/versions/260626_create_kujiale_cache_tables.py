"""create kujiale cache tables (communities, floorplans, structures)

Revision ID: 260626_kujiale_cache
Revises: 260618_platform_user_roles
Create Date: 2026-06-26 00:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260626_kujiale_cache"
down_revision: str | None = "e41c7a2bf903"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kujiale_communities",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("community_id", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("province_id", sa.Integer, nullable=True),
        sa.Column("province_name", sa.String(64), nullable=True),
        sa.Column("city_id", sa.Integer, nullable=False),
        sa.Column("city_name", sa.String(64), nullable=False),
        sa.Column("region_id", sa.Integer, nullable=True),
        sa.Column("region_name", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_kujiale_communities_city_id", "kujiale_communities", ["city_id"])

    op.create_table(
        "kujiale_floorplans",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("plan_id", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "community_id",
            sa.String(64),
            sa.ForeignKey("kujiale_communities.community_id"),
            nullable=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("area_square_meters", sa.Numeric(10, 2), nullable=False),
        sa.Column("room_summary", sa.String(64), nullable=False, server_default=""),
        sa.Column("thumbnail_url", sa.Text, nullable=True),
        sa.Column("province", sa.String(64), nullable=True),
        sa.Column("city", sa.String(64), nullable=True),
        sa.Column("design_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_kujiale_floorplans_community_id", "kujiale_floorplans", ["community_id"])

    op.create_table(
        "kujiale_structures",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "plan_id",
            sa.String(64),
            sa.ForeignKey("kujiale_floorplans.plan_id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("rooms", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("walls", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("openings", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("elements", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("raw_json", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("kujiale_structures")
    op.drop_table("kujiale_floorplans")
    op.drop_table("kujiale_communities")
