from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class QuantitySheet(TenantScopedBase):
    __tablename__ = "quantities_sheets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "project_code", name="uq_quantities_sheets_tenant_project"),
    )
    project_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class QuantityModelVersion(TenantScopedBase):
    __tablename__ = "quantities_model_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "sheet_id", "version_no", name="uq_quantities_model_versions_sheet_version"
        ),
    )
    sheet_id: Mapped[str] = mapped_column(ForeignKey("quantities_sheets.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    model_key: Mapped[str] = mapped_column(String(128), nullable=False)
    source_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    update_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    designer_account: Mapped[str | None] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)


class QuantityComponent(TenantScopedBase):
    __tablename__ = "quantities_components"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "model_version_id", "code", name="uq_quantities_components_model_code"
        ),
    )
    model_version_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_model_versions.id"), nullable=False
    )
    project_product_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("projects_project_products.id"),
        nullable=True,
    )
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("quantities_components.id"))
    code: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    component_type: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity_tag: Mapped[str | None] = mapped_column(String(128), nullable=True)
    strategy: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)


class QuantityFace(TenantScopedBase):
    __tablename__ = "quantities_faces"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "model_version_id", "code", name="uq_quantities_faces_model_code"
        ),
    )
    model_version_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_model_versions.id"), nullable=False
    )
    component_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_components.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(128), nullable=False)
    material_tag: Mapped[str] = mapped_column(String(128), nullable=False)
    area_m2: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)


class QuantityPart(TenantScopedBase):
    __tablename__ = "quantities_parts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "model_version_id", "code", name="uq_quantities_parts_model_code"
        ),
    )
    model_version_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_model_versions.id"), nullable=False
    )
    component_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_components.id"), nullable=False
    )
    face_id: Mapped[str | None] = mapped_column(ForeignKey("quantities_faces.id"))
    code: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    material_tag: Mapped[str] = mapped_column(String(128), nullable=False)


class QuantityOperationVersion(TenantScopedBase):
    __tablename__ = "quantities_operation_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "model_version_id",
            "version_no",
            name="uq_quantities_operation_versions_model_version",
        ),
    )
    model_version_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_model_versions.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    source_operation_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("quantities_operation_versions.id")
    )


class QuantityMaterialSnapshot(TenantScopedBase):
    __tablename__ = "quantities_material_snapshots"
    operation_version_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_operation_versions.id"), nullable=False
    )
    part_id: Mapped[str | None] = mapped_column(ForeignKey("quantities_parts.id"))
    face_id: Mapped[str | None] = mapped_column(ForeignKey("quantities_faces.id"))
    sku_id: Mapped[str | None] = mapped_column(String(36))
    sku_name: Mapped[str | None] = mapped_column(String(256))
    brand_name: Mapped[str | None] = mapped_column(String(128))
    price_list_id: Mapped[str | None] = mapped_column(String(36))
    price_list_name: Mapped[str | None] = mapped_column(String(128))
    currency: Mapped[str | None] = mapped_column(String(8))
    unit_price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    quantity: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)
    subtotal: Mapped[float | None] = mapped_column(Numeric(14, 2))
    notes: Mapped[str | None] = mapped_column(Text)


class QuantityExport(TenantScopedBase):
    __tablename__ = "quantities_exports"
    operation_version_id: Mapped[str] = mapped_column(
        ForeignKey("quantities_operation_versions.id"), nullable=False
    )
    format: Mapped[str] = mapped_column(String(16), nullable=False)
    template: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    include_prices: Mapped[bool] = mapped_column(default=False, nullable=False)
    file_object_id: Mapped[str | None] = mapped_column(String(256))
    error_message: Mapped[str | None] = mapped_column(Text)
    celery_task_id: Mapped[str | None] = mapped_column(String(128))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QuantitySyncFailure(TenantScopedBase):
    __tablename__ = "quantities_sync_failures"
    __table_args__ = (
        Index("ix_quantities_sync_failures_tenant_project", "tenant_id", "project_code"),
    )
    project_code: Mapped[str] = mapped_column(String(64), nullable=False)
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    designer_account: Mapped[str | None] = mapped_column(String(255), nullable=True)
    retriable: Mapped[bool] = mapped_column(default=False, nullable=False)
    payload_json: Mapped[dict | None] = mapped_column(JSON)
