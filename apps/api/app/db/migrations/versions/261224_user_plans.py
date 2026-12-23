"""C 端网站的用户方案表；户型缓存记录搜索结果中的小区名。

只建新表和加可空列，旧版本应用可继续运行。降级会删除全部用户方案。

Revision ID: 261224_user_plans
Revises: 261223_plan_web_accounts
"""

import sqlalchemy as sa
from alembic import op

revision = "261224_user_plans"
down_revision = "261223_plan_web_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "kujiale_floorplans", sa.Column("community_name", sa.String(length=128), nullable=True)
    )
    op.create_table(
        "user_plans",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "structure_snapshot_id",
            sa.String(length=36),
            sa.ForeignKey("structure_snapshots.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_user_plans_version_positive"),
    )
    op.create_index("ix_user_plans_user_updated", "user_plans", ["user_id", "updated_at"])


def downgrade() -> None:
    op.drop_table("user_plans")
    op.drop_column("kujiale_floorplans", "community_name")
