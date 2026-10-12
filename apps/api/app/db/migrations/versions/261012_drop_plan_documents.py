"""删除云端方案文档表：2026-10-10 取消云端同步，2026-10-12 删除对应接口。

小程序只在本机保存方案，方案出图请求自带文档正文。表从未随发布上线，无数据迁移；
回滚只重建空表。
"""

from importlib import import_module

from alembic import op

revision = "261012_drop_plan_documents"
down_revision = "261011_plan_render_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table("plan_documents")


def downgrade():
    import_module("app.db.migrations.versions.261007_plan_documents").upgrade()
