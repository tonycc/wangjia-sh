"""C 端网站账号：openid 可空，新增登录手机号哈希与网站会话版本。

只放宽约束和加列，旧版本应用可继续运行。出现没有 openid 的用户后不能降级。

Revision ID: 261223_plan_web_accounts
Revises: 261219_wall_decor_categories
"""

import sqlalchemy as sa
from alembic import op

revision = "261223_plan_web_accounts"
down_revision = "261219_wall_decor_categories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("openid", existing_type=sa.String(length=128), nullable=True)
        batch_op.add_column(sa.Column("login_phone_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column(
                "plan_web_session_version", sa.Integer(), nullable=False, server_default="0"
            )
        )
        batch_op.create_unique_constraint("uq_users_login_phone_hash", ["login_phone_hash"])
        batch_op.create_index("ix_users_phone_hash", ["phone_hash"])


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_phone_hash")
        batch_op.drop_constraint("uq_users_login_phone_hash", type_="unique")
        batch_op.drop_column("plan_web_session_version")
        batch_op.drop_column("login_phone_hash")
        batch_op.alter_column("openid", existing_type=sa.String(length=128), nullable=False)
