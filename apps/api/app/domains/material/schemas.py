from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

MaterialEntityStatus = Literal["active", "inactive"]
ProductStatus = Literal["active", "discontinued"]


# ---------------------------------------------------------------------------
# Category
# ---------------------------------------------------------------------------
class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    parent_id: str | None = None
    sort_order: int = 0
    description: str | None = None


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    parent_id: str | None = None
    sort_order: int | None = None
    description: str | None = None


class CategoryResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    parent_id: str | None = None
    sort_order: int = 0
    description: str | None = None
    children: list["CategoryResponse"] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Brand
# ---------------------------------------------------------------------------
class BrandCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    country: str | None = None
    description: str | None = None


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    country: str | None = None
    description: str | None = None
    status: MaterialEntityStatus | None = None


class BrandResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    country: str | None = None
    description: str | None = None
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Custom tag groups and tags
# ---------------------------------------------------------------------------
class TagGroupCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    sort_order: int = 0


class TagGroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    sort_order: int | None = None
    status: MaterialEntityStatus | None = None


class TagCreate(BaseModel):
    group_id: str
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    sort_order: int = 0


class TagUpdate(BaseModel):
    group_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    sort_order: int | None = None
    status: MaterialEntityStatus | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_group(cls, data):
        if isinstance(data, dict) and "group_id" in data and data["group_id"] is None:
            raise ValueError("group_id cannot be null")
        return data


class TagResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    group_id: str
    code: str
    name: str
    description: str | None = None
    sort_order: int = 0
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TagGroupResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    description: str | None = None
    sort_order: int = 0
    status: str
    tags: list[TagResponse] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Product
# ---------------------------------------------------------------------------
class InitialSkuCreate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    spec: str | None = Field(default=None, max_length=128)
    unit: str = Field(min_length=1, max_length=16)


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    category_id: str
    brand_id: str | None = None
    description: str | None = None
    is_delivery_standard: bool | None = None
    is_centralized: bool | None = None
    remark: str | None = Field(default=None, max_length=500)
    price: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=12,
        decimal_places=2,
        description="首个 SKU 的初始价格，按人民币写入系统生成的初始价目表",
    )
    valid_until: date | None = Field(
        default=None,
        description="产品有效期（含当日），过了该日期即为过期产品",
    )
    tag_ids: list[str] = Field(default_factory=list)
    initial_sku: InitialSkuCreate


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    category_id: str | None = None
    brand_id: str | None = None
    description: str | None = None
    # 三态语义:字段缺省=不修改,显式传 null=清空
    is_delivery_standard: bool | None = None
    is_centralized: bool | None = None
    remark: str | None = Field(default=None, max_length=500)
    valid_until: date | None = None
    status: ProductStatus | None = None
    tag_ids: list[str] | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_references(cls, data):
        if isinstance(data, dict):
            if "category_id" in data and data["category_id"] is None:
                raise ValueError("category_id cannot be null")
        return data


class ProductResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    model: str | None = None
    # 导入的产品允许暂不设置类目,后续在产品列表中批量维护
    category_id: str | None = None
    brand_id: str | None = None
    description: str | None = None
    is_delivery_standard: bool | None = None
    is_centralized: bool | None = None
    remark: str | None = None
    image_url: str | None = None
    status: str
    tags: list[TagResponse] = Field(default_factory=list)
    price: str | None = Field(
        default=None,
        description="当前生效价格；产品包含多个 SKU 且价格不同时返回价格区间",
    )
    specs: str | None = Field(
        default=None,
        description="产品下 SKU 规格去重摘要，多规格以中文分号分隔",
    )
    valid_until: date | None = Field(
        default=None,
        description="产品有效期（含当日），过了该日期即为过期产品",
    )
    is_expired: bool = Field(
        default=False,
        description="产品是否已过有效期",
    )
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Product import (p1-ext-01)
# ---------------------------------------------------------------------------
class ProductImportRow(BaseModel):
    """导入预览中的一条物料行,row_no 为 Excel 原始行号(1 起)。"""

    row_no: int
    source_code: str | None = None
    section: str | None = None
    name: str | None = None
    model: str | None = None
    usage: str | None = None
    brand_name: str | None = None
    spec: str | None = None
    price: str | None = None
    valid_until: str | None = None
    is_delivery_standard: bool | None = None
    is_centralized: bool | None = None
    remark: str | None = None
    image_filename: str | None = None
    image_preview_url: str | None = None
    temp_image_key: str | None = None
    error: str | None = None


class ProductImportSkippedRow(BaseModel):
    row_no: int
    reason: str


class ProductImportPreviewResponse(BaseModel):
    file_name: str
    sheet_name: str
    rows: list[ProductImportRow] = Field(default_factory=list)
    skipped: list[ProductImportSkippedRow] = Field(default_factory=list)
    total: int


class ProductImportItem(BaseModel):
    """确认导入的一行;导入时类目保持为空,后续在列表中批量维护。"""

    row_no: int = Field(ge=1)
    # 字段空值/长度校验在 service 层逐行进行:单行非法输入记为该行失败
    # 并回执行号,而非让整单 422
    name: str = ""
    model: str | None = None
    brand_name: str | None = None
    sku_name: str | None = None
    spec: str | None = None
    unit: str = "piece"
    price: str | None = None
    valid_until: str | None = None
    usage: str | None = None
    remark: str | None = None
    is_delivery_standard: bool | None = None
    is_centralized: bool | None = None
    temp_image_key: str | None = None


class ProductImportRequest(BaseModel):
    items: list[ProductImportItem] = Field(min_length=1, max_length=1000)


class ProductImportRowResult(BaseModel):
    row_no: int
    status: Literal["created", "failed"]
    product_id: str | None = None
    code: str | None = None
    error: str | None = None


class ProductBatchCategoryUpdate(BaseModel):
    """批量维护产品类目;category_id 必须是二级类目。"""

    product_ids: list[str] = Field(min_length=1, max_length=500)
    category_id: str = Field(min_length=1)


class ProductBatchCategoryRowResult(BaseModel):
    product_id: str
    status: Literal["updated", "failed"]
    error: str | None = None


class ProductBatchCategoryResponse(BaseModel):
    total: int
    updated: int
    failed: int
    results: list[ProductBatchCategoryRowResult] = Field(default_factory=list)


class ProductImportResponse(BaseModel):
    total: int
    created: int
    failed: int
    results: list[ProductImportRowResult] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Product batch image upload (p1-ext-02)
# ---------------------------------------------------------------------------
class ProductBatchImageItem(BaseModel):
    filename: str
    product_id: str
    product_name: str
    product_code: str
    status: Literal["updated", "failed"]
    error: str | None = None


class ProductBatchImagesUnmatched(BaseModel):
    filename: str
    reason: str


class ProductBatchImagesResponse(BaseModel):
    total_images: int
    matched_count: int
    unmatched_count: int
    matched: list[ProductBatchImageItem] = Field(default_factory=list)
    unmatched: list[ProductBatchImagesUnmatched] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# SKU
# ---------------------------------------------------------------------------
class SkuCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    product_id: str
    spec: str | None = None
    unit: str = Field(default="piece", min_length=1, max_length=16)


class SkuUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    spec: str | None = None
    unit: str | None = None
    status: ProductStatus | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_null_unit(cls, data):
        if isinstance(data, dict) and "unit" in data and data["unit"] is None:
            raise ValueError("unit cannot be null")
        return data


class SkuResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    product_id: str
    spec: str | None = None
    unit: str
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Search & Detail
# ---------------------------------------------------------------------------
class SearchProductInfo(BaseModel):
    id: str
    name: str
    code: str
    model: str | None = None


class SearchBrandInfo(BaseModel):
    id: str
    name: str


class SearchCategoryPathItem(BaseModel):
    id: str
    name: str


class MaterialSearchItem(BaseModel):
    sku_id: str
    code: str
    name: str
    product: SearchProductInfo
    brand: SearchBrandInfo | None = None
    category_path: list[SearchCategoryPathItem] = Field(default_factory=list)
    spec: str | None = None
    unit: str
    primary_image_url: str | None = None
    status: str


class MaterialSearchResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[MaterialSearchItem] = Field(default_factory=list)


class CategoryPathItem(BaseModel):
    id: str
    code: str
    name: str


class DetailProductInfo(BaseModel):
    id: str
    code: str
    name: str
    status: str
    valid_until: date | None = None
    is_expired: bool = False


class DetailBrandInfo(BaseModel):
    id: str
    name: str
    code: str


class MaterialDetailResponse(BaseModel):
    sku_id: str
    code: str
    name: str
    spec: str | None = None
    unit: str
    status: str
    product: DetailProductInfo
    brand: DetailBrandInfo | None = None
    category_path: list[CategoryPathItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Category Tree
# ---------------------------------------------------------------------------
class CategoryTreeResponse(BaseModel):
    categories: list[CategoryResponse] = Field(default_factory=list)
