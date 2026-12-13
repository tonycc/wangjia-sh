"""2D 户型布局自定义家具数据模型。"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class PlanFurnitureItem(TenantScopedBase):
    """后台人工上传的 2D 透明俯视家具条目（管理端与小程序共用 768px 透明 WebP）。"""

    __tablename__ = "plan_furniture_items"
    __table_args__ = (
        Index(
            "uq_plan_furniture_items_tenant_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=sa.text("deleted_at IS NULL"),
            sqlite_where=sa.text("deleted_at IS NULL"),
        ),
        Index("ix_plan_furniture_items_tenant_status", "tenant_id", "status"),
        Index("ix_plan_furniture_items_tenant_category", "tenant_id", "semantic_category"),
        Index("ix_plan_furniture_items_tenant_source", "tenant_id", "source_kind"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    semantic_category: Mapped[str] = mapped_column(String(64), nullable=False)
    space_group: Mapped[str] = mapped_column(String(32), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="custom")
    width_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    depth_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    height_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    resize_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="proportional")
    design_asset_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("design_assets.id"), nullable=True
    )
    image_object_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    image_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    image_byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
