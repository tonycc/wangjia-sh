"""Add lineage and idempotency metadata to structure snapshots.

Revision ID: 260803_floorplan_wall_lineage
Revises: 260803_reconcile_asset_state
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260803_floorplan_wall_lineage"
down_revision: str | None = "260803_reconcile_asset_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("structure_snapshots") as batch_op:
        batch_op.add_column(
            sa.Column(
                "source_structure_snapshot_id",
                sa.String(length=36),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column("created_by_user_id", sa.String(length=36), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "edit_revision",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.add_column(
            sa.Column("edit_request_id", sa.String(length=128), nullable=True)
        )
        batch_op.add_column(sa.Column("edit_operations", sa.JSON(), nullable=True))
        batch_op.create_foreign_key(
            "fk_structure_snapshots_source_structure_snapshot",
            "structure_snapshots",
            ["source_structure_snapshot_id"],
            ["id"],
        )
        batch_op.create_foreign_key(
            "fk_structure_snapshots_created_by_user",
            "users",
            ["created_by_user_id"],
            ["id"],
        )
        batch_op.create_unique_constraint(
            "uq_structure_snapshots_user_edit_request",
            ["created_by_user_id", "edit_request_id"],
        )

    op.create_index(
        "ix_structure_snapshots_source_structure_snapshot_id",
        "structure_snapshots",
        ["source_structure_snapshot_id"],
    )
    op.create_index(
        "ix_structure_snapshots_created_by_user_id",
        "structure_snapshots",
        ["created_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_structure_snapshots_created_by_user_id",
        table_name="structure_snapshots",
    )
    op.drop_index(
        "ix_structure_snapshots_source_structure_snapshot_id",
        table_name="structure_snapshots",
    )
    with op.batch_alter_table("structure_snapshots") as batch_op:
        batch_op.drop_constraint(
            "uq_structure_snapshots_user_edit_request",
            type_="unique",
        )
        batch_op.drop_constraint(
            "fk_structure_snapshots_created_by_user",
            type_="foreignkey",
        )
        batch_op.drop_constraint(
            "fk_structure_snapshots_source_structure_snapshot",
            type_="foreignkey",
        )
        batch_op.drop_column("edit_operations")
        batch_op.drop_column("edit_request_id")
        batch_op.drop_column("edit_revision")
        batch_op.drop_column("created_by_user_id")
        batch_op.drop_column("source_structure_snapshot_id")
