"""新增云端编辑器文档和永久墓碑；无旧数据迁移，回滚会删除新方案。"""

import sqlalchemy as sa
from alembic import op

revision = "261007_plan_documents"
down_revision = "260922_product_category_nullable"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "plan_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("source_plan_id", sa.String(128)),
        sa.Column(
            "floor_plan_snapshot_id", sa.String(36), sa.ForeignKey("floor_plan_snapshots.id")
        ),
        sa.Column("structure_snapshot_id", sa.String(36), sa.ForeignKey("structure_snapshots.id")),
        sa.Column("name", sa.String(128)),
        sa.Column("schema_version", sa.Integer()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("recent_uploads", sa.JSON(), nullable=False),
        sa.Column("document", sa.JSON()),
        sa.Column("document_bytes", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_plan_documents_active",
        "plan_documents",
        ["tenant_id", "user_id", "source_plan_id"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_plan_documents_owner_updated", "plan_documents", ["tenant_id", "user_id", "updated_at"]
    )


def downgrade():
    op.drop_table("plan_documents")
