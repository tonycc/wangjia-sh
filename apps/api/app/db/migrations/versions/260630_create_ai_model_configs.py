"""create AI model configurations

This schema migration targets the repository's PostgreSQL deployment. SQLite
is used by unit tests through ``Base.metadata.create_all`` rather than Alembic.

Revision ID: 260630_ai_models
Revises: 260626_kujiale_cache
Create Date: 2026-06-30 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260630_ai_models"
down_revision: str | None = "260626_kujiale_cache"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_model_configs",
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("provider_preset", sa.String(length=32), nullable=False),
        sa.Column("protocol", sa.String(length=32), nullable=False),
        sa.Column("endpoint_mode", sa.String(length=16), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("api_key_ciphertext", sa.Text(), nullable=False),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("verification_status", sa.String(length=16), nullable=False),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_message", sa.Text(), nullable=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "name",
            name="uq_ai_model_configs_tenant_name",
        ),
    )
    op.create_index(
        "ix_ai_model_configs_tenant_id",
        "ai_model_configs",
        ["tenant_id"],
    )
    op.create_index(
        "uq_ai_model_configs_tenant_default",
        "ai_model_configs",
        ["tenant_id"],
        unique=True,
        sqlite_where=sa.text("is_default = 1"),
        postgresql_where=sa.text("is_default = true"),
    )
    op.create_index(
        "ix_ai_model_configs_tenant_updated",
        "ai_model_configs",
        ["tenant_id", "updated_at"],
    )

    op.add_column(
        "render_jobs",
        sa.Column(
            "tenant_id",
            sa.String(length=64),
            nullable=False,
            server_default="system_default",
        ),
    )
    op.create_index(
        "ix_render_jobs_tenant_id",
        "render_jobs",
        ["tenant_id"],
    )
    op.alter_column(
        "render_jobs",
        "tenant_id",
        existing_type=sa.String(length=64),
        server_default=None,
    )


def downgrade() -> None:
    op.drop_index("ix_render_jobs_tenant_id", table_name="render_jobs")
    op.drop_column("render_jobs", "tenant_id")

    op.drop_index(
        "ix_ai_model_configs_tenant_updated",
        table_name="ai_model_configs",
    )
    op.drop_index(
        "uq_ai_model_configs_tenant_default",
        table_name="ai_model_configs",
    )
    op.drop_index("ix_ai_model_configs_tenant_id", table_name="ai_model_configs")
    op.drop_table("ai_model_configs")
