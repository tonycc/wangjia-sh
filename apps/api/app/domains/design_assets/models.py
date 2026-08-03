"""Design asset catalog models (ASSET-001)."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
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


class DesignAssetLod(TenantScopedBase):
    __tablename__ = "design_asset_lods"

    design_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=False
    )
    design_asset_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("design_asset_versions.id"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    format: Mapped[str] = mapped_column(String(16), nullable=False, default="glb")
    content_version: Mapped[str] = mapped_column(String(64), nullable=False)
    uri: Mapped[str] = mapped_column(String(512), nullable=False)
    object_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pixel_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pixel_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    triangle_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vertex_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "design_asset_id",
            "purpose",
            "content_version",
            name="uq_design_asset_lods_asset_purpose_version",
        ),
        Index("ix_design_asset_lods_tenant_asset", "tenant_id", "design_asset_id"),
    )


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
