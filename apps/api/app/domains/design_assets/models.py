"""Design asset catalog models (ASSET-001)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class DesignAsset(TenantScopedBase):
    __tablename__ = "design_assets"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    semantic_category: Mapped[str] = mapped_column(String(64), nullable=False)
    applicable_room_type_codes_json: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    asset_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    content_version: Mapped[str] = mapped_column(String(64), nullable=False)
    active_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    license_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified")
    license_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    license_source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_registry: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quality_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    width_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    depth_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_orientation_deg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    anchor_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    bounding_box_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    canonical_frame_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_to_canonical_matrix_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    canonical_bounds_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    canonical_forward_axis: Mapped[str | None] = mapped_column(String(8), nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_design_assets_tenant_code"),
        Index("ix_design_assets_tenant_category", "tenant_id", "semantic_category"),
        Index("ix_design_assets_tenant_status", "tenant_id", "status"),
    )

    @property
    def applicable_room_type_codes(self) -> list[str]:
        return [str(code) for code in (self.applicable_room_type_codes_json or [])]


class DesignAssetSemanticCategory(TenantScopedBase):
    """Customizable semantic category catalog (global rows use tenant_id='*').

    ``layout_category`` binds a custom asset-side category back to the controlled
    layout vocabulary used by StyleKit and the scene compiler, so custom categories
    stay matchable in scenes.
    """

    __tablename__ = "design_asset_semantic_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_design_asset_semantic_categories_code"),
        Index("ix_design_asset_semantic_categories_tenant", "tenant_id", "enabled"),
    )

    GLOBAL_TENANT_ID = "*"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    layout_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    aliases_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class DesignAssetStyleBinding(TenantScopedBase):
    """Many-to-many binding between a design asset and style templates.

    Metadata-only: acts as a style applicability gate in scene matching, never
    bypasses category/room/size/quality gates. Unbound assets act as generic fallback.
    """

    __tablename__ = "design_asset_style_bindings"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "design_asset_id",
            "style_template_id",
            name="uq_design_asset_style_bindings",
        ),
        Index("ix_design_asset_style_bindings_asset", "tenant_id", "design_asset_id"),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    style_template_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("style_templates.id"), nullable=False
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class DesignAssetVersion(TenantScopedBase):
    """Immutable content snapshot used by the operations workflow."""

    __tablename__ = "design_asset_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "design_asset_id",
            "content_version",
            name="uq_design_asset_versions_asset_version",
        ),
        Index("ix_design_asset_versions_tenant_asset", "tenant_id", "design_asset_id"),
        Index("ix_design_asset_versions_tenant_status", "tenant_id", "status"),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    content_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    license_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified")
    license_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    license_source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    quality_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    width_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    depth_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_orientation_deg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    anchor_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    bounding_box_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    canonical_frame_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_to_canonical_matrix_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    canonical_bounds_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    canonical_forward_axis: Mapped[str | None] = mapped_column(String(8), nullable=True)
    source_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_registry: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_object_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)


class DesignAssetReview(TenantScopedBase):
    """Append-only human review evidence for a content version."""

    __tablename__ = "design_asset_reviews"
    __table_args__ = (
        Index("ix_design_asset_reviews_tenant_version", "tenant_id", "design_asset_version_id"),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    design_asset_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=False
    )
    review_type: Mapped[str] = mapped_column(String(16), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    evidence_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    policy_version: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DesignAssetSourceUploadIntent(TenantScopedBase):
    """One-time direct-upload authorization for a version source package."""

    __tablename__ = "design_asset_source_upload_intents"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "design_asset_version_id",
            "idempotency_key",
            name="uq_design_asset_source_intents_version_idempotency",
        ),
        Index(
            "ix_design_asset_source_intents_tenant_version",
            "tenant_id",
            "design_asset_version_id",
        ),
        Index("ix_design_asset_source_intents_tenant_status", "tenant_id", "status"),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    design_asset_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_format: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    staging_object_path: Mapped[str] = mapped_column(String(512), nullable=False)
    final_object_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DesignAssetDerivationJob(TenantScopedBase):
    """Version-level derivation job; M2 workers consume queued rows."""

    __tablename__ = "design_asset_derivation_jobs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "design_asset_version_id",
            "source_content_hash",
            "profile_hash",
            name="uq_design_asset_derivation_jobs_source_profile",
        ),
        Index(
            "ix_design_asset_derivation_jobs_tenant_version",
            "tenant_id",
            "design_asset_version_id",
        ),
        Index("ix_design_asset_derivation_jobs_tenant_status", "tenant_id", "status"),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    design_asset_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    current_stage: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    source_object_path: Mapped[str] = mapped_column(String(512), nullable=False)
    source_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_version: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_manifest_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DesignAssetArtifact(TenantScopedBase):
    """Immutable derived artifact emitted by one derivation job."""

    __tablename__ = "design_asset_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "derivation_job_id",
            "purpose",
            "variant",
            name="uq_design_asset_artifacts_job_purpose_variant",
        ),
        Index(
            "ix_design_asset_artifacts_tenant_version",
            "tenant_id",
            "design_asset_version_id",
        ),
        Index("ix_design_asset_artifacts_tenant_purpose", "tenant_id", "purpose"),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    design_asset_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=False
    )
    derivation_job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_derivation_jobs.id"), nullable=False
    )
    derived_from_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("design_asset_artifacts.id"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    variant: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    format: Mapped[str] = mapped_column(String(16), nullable=False)
    object_path: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    triangle_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vertex_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    material_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    draw_call_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_texture_edge_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_image_edge_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profile_version: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    quality_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")


class DesignAssetValidationReport(TenantScopedBase):
    """Immutable validation facts for a source, version, or derived artifact."""

    __tablename__ = "design_asset_validation_reports"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "derivation_job_id",
            "report_key",
            name="uq_design_asset_validation_reports_job_key",
        ),
        Index(
            "ix_design_asset_validation_reports_tenant_job",
            "tenant_id",
            "derivation_job_id",
        ),
    )

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    design_asset_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=False
    )
    derivation_job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_asset_derivation_jobs.id"), nullable=False
    )
    artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("design_asset_artifacts.id"), nullable=True
    )
    report_key: Mapped[str] = mapped_column(String(128), nullable=False)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    profile_version: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    issues_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    metrics_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
