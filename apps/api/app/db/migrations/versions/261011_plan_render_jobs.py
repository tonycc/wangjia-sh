"""方案出图任务冻结提交文档；新增列均可空，历史任务不回填。"""

import sqlalchemy as sa
from alembic import op

revision = "261011_plan_render_jobs"
down_revision = "261008_retire_layout"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("render_jobs") as batch_op:
        batch_op.add_column(sa.Column("plan_document_json", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("plan_document_sha256", sa.String(64), nullable=True))
    with op.batch_alter_table("render_scenes") as batch_op:
        batch_op.add_column(sa.Column("plan_room_id", sa.String(128), nullable=True))


def downgrade():
    with op.batch_alter_table("render_scenes") as batch_op:
        batch_op.drop_column("plan_room_id")
    with op.batch_alter_table("render_jobs") as batch_op:
        batch_op.drop_column("plan_document_sha256")
        batch_op.drop_column("plan_document_json")
