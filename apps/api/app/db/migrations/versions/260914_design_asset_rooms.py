"""Store applicable room types on design assets.

Revision ID: 260914_asset_room_types
Revises: 260910_preview_compute_cache
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260914_asset_room_types"
down_revision: str | None = "260910_preview_compute_cache"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "design_assets",
        sa.Column(
            "applicable_room_type_codes_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("design_assets", "applicable_room_type_codes_json")
