"""allow independent consult leads without render context

Revision ID: 260729_independent_consult_leads
Revises: 260727_drop_legacy_protocols
Create Date: 2026-07-29
"""

import sqlalchemy as sa
from alembic import op

revision = "260729_independent_consult_leads"
down_revision = "260727_drop_legacy_protocols"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("consult_leads") as batch_op:
        batch_op.alter_column(
            "floor_plan_snapshot_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )
        batch_op.alter_column(
            "style_template_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )


def downgrade() -> None:
    # 旧结构要求两项关联均非空；回滚时只能移除升级后产生的独立咨询线索。
    op.execute(
        sa.text(
            "DELETE FROM consult_leads "
            "WHERE floor_plan_snapshot_id IS NULL OR style_template_id IS NULL"
        )
    )
    with op.batch_alter_table("consult_leads") as batch_op:
        batch_op.alter_column(
            "style_template_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
        batch_op.alter_column(
            "floor_plan_snapshot_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
