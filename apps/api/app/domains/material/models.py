from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase

# 产品审核状态：draft 草稿 / pending 待审核 / approved 已审核 / rejected 已驳回
PRODUCT_APPROVAL_STATUSES = ("draft", "pending", "approved", "rejected")
# 提审批次来源：整批导入提交 / 手工勾选打包 / 驳回整改重提
APPROVAL_BATCH_SOURCE_KINDS = ("import", "manual", "resubmit")


def _in_clause(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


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
    # 审核状态与上架状态解耦；CHECK 约束保证只有 approved 产品才能处于 active。
    # 默认值为 draft：漏写审核状态又写 active 的代码会被数据库直接拒绝。
    approval_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default="draft"
    )
    # 模板导入来源批次（只读属性，手工新建为空）
    import_batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("materials_import_batches.id"), nullable=True
    )
    # 最近一次参与的提审批次
    latest_approval_batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("materials_approval_batches.id"), nullable=True
    )
    latest_reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_products_tenant_code"),
        Index("ix_products_tenant_category", "tenant_id", "category_id"),
        Index("ix_products_tenant_brand", "tenant_id", "brand_id"),
        Index("ix_products_tenant_valid_until", "tenant_id", "valid_until"),
        Index("ix_products_tenant_approval", "tenant_id", "approval_status"),
        Index("ix_products_tenant_import_batch", "tenant_id", "import_batch_id"),
        CheckConstraint(
            "status <> 'active' OR approval_status = 'approved'",
            name="ck_products_active_must_approved",
        ),
        CheckConstraint(
            _in_clause("approval_status", PRODUCT_APPROVAL_STATUSES),
            name="ck_products_approval_status",
        ),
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


class MaterialImportBatch(TenantScopedBase):
    """模板导入来源批次：导入成功至少 1 行才创建，创建后只读不改写。"""

    __tablename__ = "materials_import_batches"

    batch_no: Mapped[str] = mapped_column(String(64), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_party_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("brand_parties.id"), nullable=True
    )
    imported_count: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        Index(
            "uq_material_import_batches_no",
            "tenant_id",
            "batch_no",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index("ix_material_import_batches_party", "tenant_id", "source_party_id", "created_at"),
        CheckConstraint("imported_count >= 1", name="ck_material_import_batches_count"),
    )


class MaterialApprovalBatch(TenantScopedBase):
    """产品提审批次：提交审核时生成，成单后不可变；审批流转由通用 workflow 实例承载。"""

    __tablename__ = "materials_approval_batches"

    batch_no: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    import_batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("materials_import_batches.id"), nullable=True
    )
    source_party_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("brand_parties.id"), nullable=True
    )
    workflow_instance_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("workflow_instances.id"), nullable=True
    )

    __table_args__ = (
        Index(
            "uq_material_approval_batches_no",
            "tenant_id",
            "batch_no",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_material_approval_batches_party",
            "tenant_id",
            "source_party_id",
            "created_at",
        ),
        Index("ix_material_approval_batches_instance", "workflow_instance_id"),
        CheckConstraint(
            _in_clause("source_kind", APPROVAL_BATCH_SOURCE_KINDS),
            name="ck_material_approval_batches_source_kind",
        ),
    )
