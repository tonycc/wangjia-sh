"""Add direct render pipeline & multi-turn refinement columns (non-destructive Expand).

Revision ID: 261227_direct_render_expand
Revises: 261224_user_plans
Create Date: 2026-12-27 22:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261227_direct_render_expand"
down_revision: str | Sequence[str] | None = "261224_user_plans"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("render_jobs", sa.Column("user_plan_id", sa.String(length=36), nullable=True))
    op.add_column("render_jobs", sa.Column("parent_job_id", sa.String(length=36), nullable=True))
    op.add_column("render_jobs", sa.Column("root_job_id", sa.String(length=36), nullable=True))
    op.add_column(
        "render_jobs",
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("render_jobs", sa.Column("room_id", sa.String(length=128), nullable=True))
    op.add_column("render_jobs", sa.Column("room_type", sa.String(length=64), nullable=True))
    op.add_column("render_jobs", sa.Column("room_label", sa.String(length=128), nullable=True))
    op.add_column("render_jobs", sa.Column("focal_zone", sa.String(length=32), nullable=True))
    op.add_column("render_jobs", sa.Column("user_prompt", sa.Text(), nullable=True))
    op.add_column("render_jobs", sa.Column("clay_categories_json", sa.JSON(), nullable=True))
    op.add_column(
        "render_jobs",
        sa.Column("base_image_object_path", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "render_jobs",
        sa.Column("base_image_sha256", sa.String(length=64), nullable=True),
    )
    op.add_column("render_jobs", sa.Column("failure_code", sa.String(length=64), nullable=True))
    op.add_column("render_jobs", sa.Column("failure_origin", sa.String(length=16), nullable=True))

    op.create_index("ix_render_jobs_user_plan_id", "render_jobs", ["user_plan_id"])
    op.create_index("ix_render_jobs_parent_job_id", "render_jobs", ["parent_job_id"])
    op.create_index("ix_render_jobs_root_job_id", "render_jobs", ["root_job_id"])

    op.add_column("consult_leads", sa.Column("user_plan_id", sa.String(length=36), nullable=True))
    op.create_index("ix_consult_leads_user_plan_id", "consult_leads", ["user_plan_id"])


def downgrade() -> None:
    op.drop_index("ix_consult_leads_user_plan_id", table_name="consult_leads")
    op.drop_column("consult_leads", "user_plan_id")

    op.drop_index("ix_render_jobs_root_job_id", table_name="render_jobs")
    op.drop_index("ix_render_jobs_parent_job_id", table_name="render_jobs")
    op.drop_index("ix_render_jobs_user_plan_id", table_name="render_jobs")

    for col in (
        "failure_origin",
        "failure_code",
        "base_image_sha256",
        "base_image_object_path",
        "clay_categories_json",
        "user_prompt",
        "focal_zone",
        "room_label",
        "room_type",
        "room_id",
        "version",
        "root_job_id",
        "parent_job_id",
        "user_plan_id",
    ):
        op.drop_column("render_jobs", col)
