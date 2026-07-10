"""render_attempts.seed to BIGINT (uint32 seed overflows int4)

Provider-returned seeds are uint32 (up to ~4.29e9), which overflow the int4
``render_attempts.seed`` column (max 2.15e9) and fail the attempt UPDATE with
NumericValueOutOfRange — failing an otherwise-successful render.

This schema migration targets the repository's PostgreSQL deployment. SQLite
is used by unit tests through ``Base.metadata.create_all`` rather than Alembic.

Revision ID: 260710_seed_bigint
Revises: 260709_layout_overrides
Create Date: 2026-07-10 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260710_seed_bigint"
down_revision: str | None = "260709_layout_overrides"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "render_attempts",
        "seed",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=True,
    )


def downgrade() -> None:
    # 缩回 int4 前须确保没有超 int4 的 seed 值,否则 ALTER 失败。
    op.alter_column(
        "render_attempts",
        "seed",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=True,
    )
