"""add partial unique index on identity_users.username

Revision ID: 260612_username_unique
Revises: 4f4148dc07a1
Create Date: 2026-06-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260612_username_unique"
down_revision: str | None = "4f4148dc07a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Clear duplicate usernames before adding constraint: keep the
    # earliest row (by created_at) for each username, NULL the rest.
    op.execute(sa.text("""
        UPDATE identity_users u
        SET username = NULL
        FROM (
            SELECT id,
                   ROW_NUMBER() OVER (PARTITION BY username ORDER BY created_at) AS rn
            FROM identity_users
            WHERE username IS NOT NULL
        ) ranked
        WHERE u.id = ranked.id AND ranked.rn > 1
    """))

    op.create_index(
        "uq_identity_users_username",
        "identity_users",
        ["username"],
        unique=True,
        postgresql_where=sa.text("username IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_identity_users_username", table_name="identity_users")
