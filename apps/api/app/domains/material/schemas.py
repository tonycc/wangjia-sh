from datetime import datetime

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


class MaterialSearchItem(BaseModel):
    sku_id: str
    code: str
    name: str
    product: SearchProductInfo
    brand: SearchBrandInfo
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
    brand: DetailBrandInfo
    category_path: list[CategoryPathItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Category Tree
# ---------------------------------------------------------------------------
class CategoryTreeResponse(BaseModel):
    categories: list[CategoryResponse] = Field(default_factory=list)
