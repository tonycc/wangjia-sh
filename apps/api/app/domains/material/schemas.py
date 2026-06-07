from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Category
# ---------------------------------------------------------------------------
class CategoryCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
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
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    country: str | None = None
    description: str | None = None


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    country: str | None = None
    description: str | None = None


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
# Product
# ---------------------------------------------------------------------------
class ProductCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    category_id: str
    brand_id: str
    description: str | None = None


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    category_id: str | None = None
    brand_id: str | None = None
    description: str | None = None
    status: str | None = None


class ProductResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    category_id: str
    brand_id: str
    description: str | None = None
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# SKU
# ---------------------------------------------------------------------------
class SkuCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    product_id: str
    spec: str | None = None
    unit: str = Field(default="piece", min_length=1, max_length=16)


class SkuUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    spec: str | None = None
    unit: str | None = None
    status: str | None = None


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
# Price List Item
# ---------------------------------------------------------------------------
class PriceListItemCreate(BaseModel):
    sku_id: str
    unit_price: Decimal = Field(max_digits=12, decimal_places=2, ge=0)
    currency: str = "CNY"
    notes: str | None = None


class PriceListItemUpdate(BaseModel):
    unit_price: Decimal | None = Field(default=None, max_digits=12, decimal_places=2, ge=0)
    currency: str | None = None
    notes: str | None = None


class PriceListItemResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    price_list_id: str
    sku_id: str
    unit_price: Decimal
    currency: str
    notes: str | None = None
    created_at: datetime | None = None


# ---------------------------------------------------------------------------
# Price List
# ---------------------------------------------------------------------------
class PriceListCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    effective_from: date
    effective_to: date | None = None
    items: list[PriceListItemCreate] = Field(default_factory=list)


class PriceListUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    effective_from: date | None = None
    effective_to: date | None = None


class PriceListResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    effective_from: date
    effective_to: date | None = None
    status: str
    items: list[PriceListItemResponse] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Search & Detail
# ---------------------------------------------------------------------------
class SearchProductInfo(BaseModel):
    id: str
    name: str
    code: str


class SearchBrandInfo(BaseModel):
    id: str
    name: str


class SearchCategoryPathItem(BaseModel):
    id: str
    name: str


class SearchPriceInfo(BaseModel):
    amount: Decimal
    currency: str
    price_list_id: str


class MaterialSearchItem(BaseModel):
    sku_id: str
    code: str
    name: str
    product: SearchProductInfo
    brand: SearchBrandInfo
    category_path: list[SearchCategoryPathItem] = Field(default_factory=list)
    spec: str | None = None
    unit: str
    current_price: SearchPriceInfo | None = None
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


class MaterialPriceInfo(BaseModel):
    price_list_id: str
    price_list_name: str
    unit_price: Decimal
    currency: str
    effective_from: date
    effective_to: date | None = None


class MaterialDetailResponse(BaseModel):
    # SKU
    sku_id: str
    sku_code: str
    sku_name: str
    spec: str | None = None
    unit: str
    sku_status: str
    # Product
    product_id: str
    product_code: str
    product_name: str
    product_status: str
    product_description: str | None = None
    # Brand
    brand_id: str
    brand_code: str
    brand_name: str
    brand_country: str | None = None
    # Category path
    category_id: str
    category_path: list[CategoryPathItem] = Field(default_factory=list)
    # Current price
    current_price: MaterialPriceInfo | None = None
    # Timestamps
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Category Tree
# ---------------------------------------------------------------------------
class CategoryTreeResponse(BaseModel):
    categories: list[CategoryResponse] = Field(default_factory=list)
