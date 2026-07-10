"""render_scenes failure_code + failure_origin (OPT3-2 structured failure attribution)

Structured failure fields so quota reversal (S8) attributes by origin
(user|system|provider) instead of parsing the free-text failure_reason.

This schema migration targets the repository's PostgreSQL deployment. SQLite
is used by unit tests through ``Base.metadata.create_all`` rather than Alembic.

Revision ID: 260711_scene_failure_attr
Revises: 260710_seed_bigint
Create Date: 2026-07-11 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260711_scene_failure_attr"
down_revision: str | None = "260710_seed_bigint"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "render_scenes",
        sa.Column("failure_code", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_scenes",
        sa.Column("failure_origin", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_scenes", "failure_origin")
    op.drop_column("render_scenes", "failure_code")
