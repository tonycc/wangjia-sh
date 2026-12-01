from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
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


class MaterialCategory(TenantScopedBase):
    __tablename__ = "materials_categories"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("materials_categories.id"), nullable=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_categories_tenant_code"),
        Index("ix_categories_tenant_parent", "tenant_id", "parent_id"),
    )


class MaterialBrand(TenantScopedBase):
    __tablename__ = "materials_brands"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    country: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    brand_party_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("brand_parties.id"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_brands_tenant_code"),
        Index("ix_brands_tenant_party", "tenant_id", "brand_party_id"),
    )


class MaterialProduct(TenantScopedBase):
    __tablename__ = "materials_products"

    # 导入的产品先入库存储、类目为空,后续在产品管理中批量维护
    category_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("materials_categories.id"), nullable=True
    )
    brand_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("materials_brands.id"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    primary_image_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_delivery_standard: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_centralized: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_products_tenant_code"),
        Index("ix_products_tenant_category", "tenant_id", "category_id"),
        Index("ix_products_tenant_brand", "tenant_id", "brand_id"),
        Index("ix_products_tenant_valid_until", "tenant_id", "valid_until"),
    )


class MaterialSku(TenantScopedBase):
    __tablename__ = "materials_skus"

    product_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("materials_products.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    spec: Mapped[str | None] = mapped_column(String(128), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_skus_tenant_code"),
        Index("ix_skus_tenant_product", "tenant_id", "product_id"),
    )


class MaterialTagGroup(TenantScopedBase):
    __tablename__ = "materials_tag_groups"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="active")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_tag_groups_tenant_code"),
        Index("ix_tag_groups_tenant_sort", "tenant_id", "sort_order"),
    )


class MaterialTag(TenantScopedBase):
    __tablename__ = "materials_tags"

    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("materials_tag_groups.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="active")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_tags_tenant_code"),
        Index("ix_tags_tenant_group_sort", "tenant_id", "group_id", "sort_order"),
    )


class MaterialProductTag(TenantScopedBase):
    __tablename__ = "materials_product_tags"

    product_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("materials_products.id"), nullable=False
    )
    tag_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_tags.id"), nullable=False)

    __table_args__ = (
        UniqueConstraint("product_id", "tag_id", name="uq_product_tags_product_tag"),
        Index("ix_product_tags_tenant_tag", "tenant_id", "tag_id"),
    )


class MaterialPriceList(TenantScopedBase):
    __tablename__ = "materials_price_lists"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    effective_from: Mapped[str] = mapped_column(Date, nullable=False)
    effective_to: Mapped[str | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_price_lists_tenant_code"),
        Index("ix_price_lists_tenant_effective", "tenant_id", "effective_from"),
    )


class MaterialPriceListItem(TenantScopedBase):
    __tablename__ = "materials_price_list_items"

    price_list_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("materials_price_lists.id"), nullable=False
    )
    sku_id: Mapped[str] = mapped_column(String(36), ForeignKey("materials_skus.id"), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("price_list_id", "sku_id", name="uq_price_item_list_sku"),
        Index("ix_price_items_tenant_sku", "tenant_id", "sku_id"),
    )
