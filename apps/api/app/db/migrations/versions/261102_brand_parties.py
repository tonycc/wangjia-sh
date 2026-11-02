"""品牌方、登录账号，以及品牌归属。

Revision ID: 261102_brand_parties
Revises: 261020_ops_plan_layouts

回滚删除品牌方表，并去掉品牌上的归属字段。已有品牌的归属为空，代表平台目录。
"""

import sqlalchemy as sa
from alembic import op

revision = "261102_brand_parties"
down_revision = "261020_ops_plan_layouts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brand_parties",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("region", sa.String(length=128), nullable=True),
        sa.Column("contact_name", sa.String(length=64), nullable=True),
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_brand_parties_tenant_id", "brand_parties", ["tenant_id"])
    op.create_index(
        "ix_brand_parties_tenant_status",
        "brand_parties",
        ["tenant_id", "status"],
    )
    op.create_table(
        "brand_party_accounts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("brand_party_id", sa.String(length=36), nullable=False),
        sa.Column("identity_user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["brand_party_id"], ["brand_parties.id"]),
        sa.ForeignKeyConstraint(["identity_user_id"], ["identity_users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_brand_party_accounts_tenant_id", "brand_party_accounts", ["tenant_id"])
    op.create_index(
        "ix_brand_party_accounts_party",
        "brand_party_accounts",
        ["brand_party_id", "status"],
    )
    op.create_index(
        "uq_brand_party_accounts_user",
        "brand_party_accounts",
        ["identity_user_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.add_column(
        "materials_brands",
        sa.Column("brand_party_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_brands_tenant_party",
        "materials_brands",
        ["tenant_id", "brand_party_id"],
    )
    op.create_foreign_key(
        "fk_materials_brands_brand_party",
        "materials_brands",
        "brand_parties",
        ["brand_party_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_materials_brands_brand_party", "materials_brands", type_="foreignkey")
    op.drop_index("ix_brands_tenant_party", table_name="materials_brands")
    op.drop_column("materials_brands", "brand_party_id")
    op.drop_index("uq_brand_party_accounts_user", table_name="brand_party_accounts")
    op.drop_index("ix_brand_party_accounts_party", table_name="brand_party_accounts")
    op.drop_index("ix_brand_party_accounts_tenant_id", table_name="brand_party_accounts")
    op.drop_table("brand_party_accounts")
    op.drop_index("ix_brand_parties_tenant_status", table_name="brand_parties")
    op.drop_index("ix_brand_parties_tenant_id", table_name="brand_parties")
    op.drop_table("brand_parties")
