from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class QuoteProject(TenantScopedBase):
    __tablename__ = "quotes_projects"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    client_name: Mapped[str] = mapped_column(String(256), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_quotes_projects_tenant_code"),
    )


class QuoteImport(TenantScopedBase):
    __tablename__ = "quotes_imports"

    quote_project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quotes_projects.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")
    protocol_version: Mapped[str] = mapped_column(String(16), nullable=False)
    plugin_version: Mapped[str] = mapped_column(String(32), nullable=False)
    su_version: Mapped[str] = mapped_column(String(32), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_quotes_imports_tenant_idemkey"),
        Index("ix_quotes_imports_tenant_project", "tenant_id", "quote_project_id"),
    )


class QuoteScene(TenantScopedBase):
    __tablename__ = "quotes_scenes"

    import_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quotes_imports.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    area_m2: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (
        Index("ix_quotes_scenes_tenant_import", "tenant_id", "import_id"),
    )


class BomItem(TenantScopedBase):
    __tablename__ = "quotes_bom_items"

    scene_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quotes_scenes.id"), nullable=False
    )
    import_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quotes_imports.id"), nullable=False
    )
    surface_type: Mapped[str] = mapped_column(String(32), nullable=False)
    material_tag: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    mapped_sku_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sku_code_snapshot: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sku_name_snapshot: Mapped[str | None] = mapped_column(String(256), nullable=True)
    brand_name_snapshot: Mapped[str | None] = mapped_column(String(128), nullable=True)
    unit_price_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    price_list_id_snapshot: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_quotes_bom_items_tenant_scene", "tenant_id", "scene_id"),
        Index("ix_quotes_bom_items_tenant_import", "tenant_id", "import_id"),
        Index("ix_quotes_bom_items_tenant_sku", "tenant_id", "mapped_sku_id"),
    )


class QuoteExport(TenantScopedBase):
    __tablename__ = "quotes_exports"

    quote_project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quotes_projects.id"), nullable=False
    )
    format: Mapped[str] = mapped_column(String(16), nullable=False)
    template: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    file_object_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_quotes_exports_tenant_project", "tenant_id", "quote_project_id"),
    )
