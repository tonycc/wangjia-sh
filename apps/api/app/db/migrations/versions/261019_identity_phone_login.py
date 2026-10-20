"""allow IAM users to sign in with an email address or phone number

Revision ID: 261019_identity_phone_login
Revises: 261012_drop_plan_documents
"""

import sqlalchemy as sa
from alembic import op

revision = "261019_identity_phone_login"
down_revision = "261012_drop_plan_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("identity_users") as batch_op:
        batch_op.alter_column("email", existing_type=sa.String(length=255), nullable=True)
        batch_op.add_column(sa.Column("phone", sa.String(length=32), nullable=True))
        batch_op.create_unique_constraint("uq_identity_users_phone", ["phone"])
        batch_op.create_check_constraint(
            "ck_identity_users_login_identifier", "email IS NOT NULL OR phone IS NOT NULL"
        )


def downgrade() -> None:
    # Phone-only accounts have no legacy email value; a downgrade must not invent one.
    connection = op.get_bind()
    if connection.execute(sa.text("SELECT 1 FROM identity_users WHERE email IS NULL LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while phone-only IAM users exist")
    with op.batch_alter_table("identity_users") as batch_op:
        batch_op.drop_constraint("ck_identity_users_login_identifier", type_="check")
        batch_op.drop_constraint("uq_identity_users_phone", type_="unique")
        batch_op.drop_column("phone")
        batch_op.alter_column("email", existing_type=sa.String(length=255), nullable=False)
