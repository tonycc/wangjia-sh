"""persist quantity sync payload and processing metadata

Revision ID: 260806_qty_sync_meta
Revises: 260805_qty_project_product
Create Date: 2026-08-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260806_qty_sync_meta"
down_revision: str | None = "260805_qty_project_product"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "quantities_model_versions",
        sa.Column("payload_json", sa.JSON(), nullable=True),
    )
    op.add_column(
        "quantities_model_versions",
        sa.Column("duration_ms", sa.Integer(), nullable=True),
    )
    op.add_column(
        "quantities_sync_failures",
        sa.Column("duration_ms", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quantities_sync_failures", "duration_ms")
    op.drop_column("quantities_model_versions", "duration_ms")
    op.drop_column("quantities_model_versions", "payload_json")
