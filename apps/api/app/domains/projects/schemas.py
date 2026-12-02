from datetime import datetime

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    client_name: str | None = Field(default=None, max_length=128)
    address: str | None = Field(default=None, max_length=255)
    designer_name: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)
    remark: str | None = Field(default=None, max_length=2000)
    headquarters: bool = False
    organization_id: str | None = None
    design_supplier_id: str | None = Field(default=None, max_length=36)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    client_name: str | None = Field(default=None, max_length=128)
    address: str | None = Field(default=None, max_length=255)
    designer_name: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)
    remark: str | None = Field(default=None, max_length=2000)
    headquarters: bool | None = None
    organization_id: str | None = None
    design_supplier_id: str | None = Field(default=None, max_length=36)


class DesignSupplierOption(BaseModel):
    id: str
    name: str
    status: str


class ProjectResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    code: str
    name: str
    client_name: str
    address: str
    designer_name: str
    phone: str
    remark: str
    headquarters: bool = False
    organization_id: str | None = None
    organization_name: str | None = None
    design_supplier_id: str | None = None
    design_supplier_name: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectCodePreviewResponse(BaseModel):
    code: str


class ProjectProductResponse(BaseModel):
    id: str
    project_id: str
    product_id: str
    catalog_code: str
    product_name: str
    category_id: str | None = None
    category_parent_id: str | None = None
    category_parent_name: str = ""
    category_name: str
    brand_name: str
    tag_names: list[str] = Field(default_factory=list)
    project_product_code: str
    spec: str | None = None
    unit: str | None = None
    primary_image_url: str | None = None
    added_at: datetime


class ProductCatalogItemResponse(BaseModel):
    id: str
    code: str
    name: str
    category_parent_name: str = ""
    category_name: str
    brand_name: str
    tag_names: list[str] = Field(default_factory=list)


class ProductCategoryGroupResponse(BaseModel):
    name: str
    children: list[str] = Field(default_factory=list)


class ProductCatalogFilterOptionsResponse(BaseModel):
    categories: list[str] = Field(default_factory=list)
    category_groups: list[ProductCategoryGroupResponse] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class ProjectProductAdd(BaseModel):
    product_id: str = Field(min_length=1, max_length=36)
    project_product_code: str = Field(default="", max_length=64)


class ProjectProductBatchAdd(BaseModel):
    items: list[ProjectProductAdd] = Field(min_length=1, max_length=100)


class ProjectProductCodeUpdate(BaseModel):
    project_product_code: str = Field(default="", max_length=64)
