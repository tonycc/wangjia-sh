"""add quantity operation snapshots

Revision ID: c8f920c73eb1
Revises: 7629c1909155
Create Date: 2026-06-22 01:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c8f920c73eb1"
down_revision: str | None = "7629c1909155"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("quantities_operation_versions") as batch_op:
        batch_op.add_column(sa.Column("source_operation_version_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_quantities_operation_versions_source", "quantities_operation_versions", ["source_operation_version_id"], ["id"]
        )
    with op.batch_alter_table("quantities_material_snapshots") as batch_op:
        batch_op.alter_column("part_id", existing_type=sa.String(length=36), nullable=True)
        batch_op.add_column(sa.Column("face_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("brand_name", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("price_list_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("price_list_name", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("currency", sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column("subtotal", sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.add_column(sa.Column("notes", sa.Text(), nullable=True))
        batch_op.create_foreign_key("fk_quantities_material_snapshots_face", "quantities_faces", ["face_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("quantities_material_snapshots") as batch_op:
        batch_op.drop_constraint("fk_quantities_material_snapshots_face", type_="foreignkey")
        batch_op.drop_column("notes")
        batch_op.drop_column("subtotal")
        batch_op.drop_column("currency")
        batch_op.drop_column("price_list_name")
        batch_op.drop_column("price_list_id")
        batch_op.drop_column("brand_name")
        batch_op.drop_column("face_id")
        batch_op.alter_column("part_id", existing_type=sa.String(length=36), nullable=False)
    with op.batch_alter_table("quantities_operation_versions") as batch_op:
        batch_op.drop_constraint("fk_quantities_operation_versions_source", type_="foreignkey")
        batch_op.drop_column("source_operation_version_id")
