"""create furniture layout overrides (LI-2)

This schema migration targets the repository's PostgreSQL deployment. SQLite
is used by unit tests through ``Base.metadata.create_all`` rather than Alembic.

Revision ID: 260709_layout_overrides
Revises: b6c4e1f8a072
Create Date: 2026-07-09 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260709_layout_overrides"
down_revision: str | None = "b6c4e1f8a072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "furniture_layout_overrides",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("structure_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("structure_hash", sa.String(length=64), nullable=False),
        sa.Column("layout_revision", sa.Integer(), nullable=False),
        sa.Column("overrides", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_furniture_layout_override_user",
        ),
        sa.ForeignKeyConstraint(
            ["structure_snapshot_id"], ["structure_snapshots.id"],
            name="fk_furniture_layout_override_snapshot",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "user_id", "structure_snapshot_id",
            name="uq_furniture_layout_override_scope",
        ),
    )
    op.create_index(
        "ix_furniture_layout_overrides_snapshot",
        "furniture_layout_overrides",
        ["structure_snapshot_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_furniture_layout_overrides_snapshot",
        table_name="furniture_layout_overrides",
    )
    op.drop_table("furniture_layout_overrides")
