"""Add design-model source ingestion and derivation foundations.

Revision ID: 260814_design_model_ingestion
Revises: 260811_permission_categories
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260814_design_model_ingestion"
down_revision: str | None = "260811_permission_categories"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
    ]


def upgrade() -> None:
    op.add_column(
        "design_asset_versions", sa.Column("source_file_name", sa.String(255), nullable=True)
    )
    op.add_column(
        "design_asset_versions", sa.Column("source_format", sa.String(16), nullable=True)
    )
    op.add_column(
        "design_asset_versions", sa.Column("source_mime_type", sa.String(128), nullable=True)
    )

    op.create_table(
        "design_asset_source_upload_intents",
        sa.Column("design_asset_id", sa.String(36), nullable=False),
        sa.Column("design_asset_version_id", sa.String(36), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("source_format", sa.String(16), nullable=False),
        sa.Column("mime_type", sa.String(128), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("staging_object_path", sa.String(512), nullable=False),
        sa.Column("final_object_path", sa.String(512), nullable=True),
        sa.Column("source_content_hash", sa.String(64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.ForeignKeyConstraint(["design_asset_version_id"], ["design_asset_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "design_asset_version_id",
            "idempotency_key",
            name="uq_design_asset_source_intents_version_idempotency",
        ),
    )
    op.create_index(
        "ix_design_asset_source_upload_intents_tenant_id",
        "design_asset_source_upload_intents",
        ["tenant_id"],
    )
    op.create_index(
        "ix_design_asset_source_intents_tenant_version",
        "design_asset_source_upload_intents",
        ["tenant_id", "design_asset_version_id"],
    )
    op.create_index(
        "ix_design_asset_source_intents_tenant_status",
        "design_asset_source_upload_intents",
        ["tenant_id", "status"],
    )

    op.create_table(
        "design_asset_derivation_jobs",
        sa.Column("design_asset_id", sa.String(36), nullable=False),
        sa.Column("design_asset_version_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("current_stage", sa.String(24), nullable=False),
        sa.Column("source_object_path", sa.String(512), nullable=False),
        sa.Column("source_content_hash", sa.String(64), nullable=False),
        sa.Column("profile_version", sa.String(64), nullable=False),
        sa.Column("profile_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("result_manifest_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.String(2000), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.ForeignKeyConstraint(["design_asset_version_id"], ["design_asset_versions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "design_asset_version_id",
            "source_content_hash",
            "profile_hash",
            name="uq_design_asset_derivation_jobs_source_profile",
        ),
    )
    op.create_index(
        "ix_design_asset_derivation_jobs_tenant_id",
        "design_asset_derivation_jobs",
        ["tenant_id"],
    )
    op.create_index(
        "ix_design_asset_derivation_jobs_tenant_version",
        "design_asset_derivation_jobs",
        ["tenant_id", "design_asset_version_id"],
    )
    op.create_index(
        "ix_design_asset_derivation_jobs_tenant_status",
        "design_asset_derivation_jobs",
        ["tenant_id", "status"],
    )

    op.create_table(
        "design_asset_artifacts",
        sa.Column("design_asset_id", sa.String(36), nullable=False),
        sa.Column("design_asset_version_id", sa.String(36), nullable=False),
        sa.Column("derivation_job_id", sa.String(36), nullable=False),
        sa.Column("derived_from_artifact_id", sa.String(36), nullable=True),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("variant", sa.String(64), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("object_path", sa.String(512), nullable=False),
        sa.Column("mime_type", sa.String(128), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("triangle_count", sa.Integer(), nullable=True),
        sa.Column("vertex_count", sa.Integer(), nullable=True),
        sa.Column("material_count", sa.Integer(), nullable=True),
        sa.Column("draw_call_count", sa.Integer(), nullable=True),
        sa.Column("max_texture_edge_px", sa.Integer(), nullable=True),
        sa.Column("max_image_edge_px", sa.Integer(), nullable=True),
        sa.Column("profile_version", sa.String(64), nullable=False),
        sa.Column("profile_hash", sa.String(64), nullable=False),
        sa.Column("quality_status", sa.String(16), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.ForeignKeyConstraint(["design_asset_version_id"], ["design_asset_versions.id"]),
        sa.ForeignKeyConstraint(["derivation_job_id"], ["design_asset_derivation_jobs.id"]),
        sa.ForeignKeyConstraint(["derived_from_artifact_id"], ["design_asset_artifacts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "derivation_job_id",
            "purpose",
            "variant",
            name="uq_design_asset_artifacts_job_purpose_variant",
        ),
    )
    op.create_index(
        "ix_design_asset_artifacts_tenant_id", "design_asset_artifacts", ["tenant_id"]
    )
    op.create_index(
        "ix_design_asset_artifacts_tenant_version",
        "design_asset_artifacts",
        ["tenant_id", "design_asset_version_id"],
    )
    op.create_index(
        "ix_design_asset_artifacts_tenant_purpose",
        "design_asset_artifacts",
        ["tenant_id", "purpose"],
    )

    op.create_table(
        "design_asset_validation_reports",
        sa.Column("design_asset_id", sa.String(36), nullable=False),
        sa.Column("design_asset_version_id", sa.String(36), nullable=False),
        sa.Column("derivation_job_id", sa.String(36), nullable=False),
        sa.Column("artifact_id", sa.String(36), nullable=True),
        sa.Column("report_key", sa.String(128), nullable=False),
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("profile_version", sa.String(64), nullable=False),
        sa.Column("profile_hash", sa.String(64), nullable=False),
        sa.Column("issues_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(["design_asset_id"], ["design_assets.id"]),
        sa.ForeignKeyConstraint(["design_asset_version_id"], ["design_asset_versions.id"]),
        sa.ForeignKeyConstraint(["derivation_job_id"], ["design_asset_derivation_jobs.id"]),
        sa.ForeignKeyConstraint(["artifact_id"], ["design_asset_artifacts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "derivation_job_id",
            "report_key",
            name="uq_design_asset_validation_reports_job_key",
        ),
    )
    op.create_index(
        "ix_design_asset_validation_reports_tenant_id",
        "design_asset_validation_reports",
        ["tenant_id"],
    )
    op.create_index(
        "ix_design_asset_validation_reports_tenant_job",
        "design_asset_validation_reports",
        ["tenant_id", "derivation_job_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_design_asset_validation_reports_tenant_job",
        table_name="design_asset_validation_reports",
    )
    op.drop_index(
        "ix_design_asset_validation_reports_tenant_id",
        table_name="design_asset_validation_reports",
    )
    op.drop_table("design_asset_validation_reports")
    op.drop_index("ix_design_asset_artifacts_tenant_purpose", table_name="design_asset_artifacts")
    op.drop_index("ix_design_asset_artifacts_tenant_version", table_name="design_asset_artifacts")
    op.drop_index("ix_design_asset_artifacts_tenant_id", table_name="design_asset_artifacts")
    op.drop_table("design_asset_artifacts")
    op.drop_index(
        "ix_design_asset_derivation_jobs_tenant_status",
        table_name="design_asset_derivation_jobs",
    )
    op.drop_index(
        "ix_design_asset_derivation_jobs_tenant_version",
        table_name="design_asset_derivation_jobs",
    )
    op.drop_index(
        "ix_design_asset_derivation_jobs_tenant_id",
        table_name="design_asset_derivation_jobs",
    )
    op.drop_table("design_asset_derivation_jobs")
    op.drop_index(
        "ix_design_asset_source_intents_tenant_status",
        table_name="design_asset_source_upload_intents",
    )
    op.drop_index(
        "ix_design_asset_source_intents_tenant_version",
        table_name="design_asset_source_upload_intents",
    )
    op.drop_index(
        "ix_design_asset_source_upload_intents_tenant_id",
        table_name="design_asset_source_upload_intents",
    )
    op.drop_table("design_asset_source_upload_intents")
    op.drop_column("design_asset_versions", "source_mime_type")
    op.drop_column("design_asset_versions", "source_format")
    op.drop_column("design_asset_versions", "source_file_name")
