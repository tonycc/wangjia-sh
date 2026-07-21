"""Design asset catalog models (ASSET-001).

与 RenderAsset（渲染输出图）和 MaterialSku（供应链商品）解耦。
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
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
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    license_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unverified"
    )
    license_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    license_source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_registry: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quality_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    width_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    depth_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_orientation_deg: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )
    anchor_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    bounding_box_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    canonical_frame_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_to_canonical_matrix_json: Mapped[list | None] = mapped_column(
        JSON, nullable=True
    )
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
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    format: Mapped[str] = mapped_column(String(16), nullable=False, default="glb")
    content_version: Mapped[str] = mapped_column(String(64), nullable=False)
    uri: Mapped[str] = mapped_column(String(512), nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    triangle_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vertex_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )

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


class PbrMaterialAsset(TenantScopedBase):
    __tablename__ = "pbr_material_assets"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    semantic_category: Mapped[str] = mapped_column(String(64), nullable=False)
    content_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    license_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unverified"
    )
    license_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    license_source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_registry: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quality_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    base_color_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    normal_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    roughness_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    metallic_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ao_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    texture_set_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    physical_width_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    physical_height_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    render_params_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # StyleKit 可匹配的语义标签（可版本化；与 content_version 一并冻结）
    semantic_tags_json: Mapped[list | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "code", name="uq_pbr_material_assets_tenant_code"
        ),
        Index(
            "ix_pbr_material_assets_tenant_category",
            "tenant_id",
            "semantic_category",
        ),
        Index("ix_pbr_material_assets_tenant_status", "tenant_id", "status"),
    )


class MaterialAssetBinding(TenantScopedBase):
    __tablename__ = "material_asset_bindings"

    material_sku_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("materials_skus.id"), nullable=False
    )
    pbr_material_asset_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pbr_material_assets.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "material_sku_id",
            "pbr_material_asset_id",
            name="uq_material_asset_bindings_tenant_sku_asset",
        ),
        Index(
            "ix_material_asset_bindings_tenant_sku",
            "tenant_id",
            "material_sku_id",
        ),
        # 同一 SKU 最多一个 active primary binding
        Index(
            "uq_material_asset_bindings_active_primary",
            "tenant_id",
            "material_sku_id",
            unique=True,
            sqlite_where=text(
                "is_primary = 1 AND status = 'active' AND deleted_at IS NULL"
            ),
            postgresql_where=text(
                "is_primary = true AND status = 'active' AND deleted_at IS NULL"
            ),
        ),
    )
