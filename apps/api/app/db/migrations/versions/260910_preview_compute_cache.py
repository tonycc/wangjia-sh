"""持久复用相同输入的布局求解与免费预览产物；旧服务不受新增表影响。"""

import sqlalchemy as sa
from alembic import op

revision = "260910_preview_compute_cache"
down_revision = "260909_wall_cabinet_rug"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "preview_computation_cache",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    # 仅丢弃可重建缓存，不修改用户布局或正式渲染产物。
    op.drop_table("preview_computation_cache")
