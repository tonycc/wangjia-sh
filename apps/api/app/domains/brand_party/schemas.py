from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

StockStatus = Literal["in_stock", "not_in_stock"]
SupplierCategory = Literal["product", "design"]
UsageBasis = Literal["quantity", "project"]


class BrandPartyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    region: str | None = Field(default=None, max_length=128)
    contact_name: str = Field(min_length=1, max_length=64)
    contact_phone: str = Field(min_length=11, max_length=32)
    description: str | None = None
    supplier_category: SupplierCategory = "product"
    stock_status: StockStatus = "in_stock"
    is_annual_standard: bool = False
    account_name: str = Field(min_length=1, max_length=128)
    account: str = Field(min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=128)


class BrandPartyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    region: str | None = Field(default=None, max_length=128)
    contact_name: str | None = Field(default=None, min_length=1, max_length=64)
    contact_phone: str | None = Field(default=None, min_length=11, max_length=32)
    description: str | None = None
    supplier_category: SupplierCategory | None = None
    stock_status: StockStatus | None = None
    is_annual_standard: bool | None = None


class BrandPartyAccountCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=128)
    account: str = Field(min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=128)


class BrandPartyAccountResponse(BaseModel):
    id: str
    display_name: str | None
    account: str
    status: str
    is_admin: bool
    last_login_at: datetime | None = None


class BrandPartyResponse(BaseModel):
    id: str
    name: str
    region: str | None
    contact_name: str | None
    contact_phone: str | None
    description: str | None
    supplier_category: SupplierCategory
    stock_status: StockStatus
    is_annual_standard: bool
    status: str
    primary_account: str | None
    created_at: datetime


class BrandPartyDetailResponse(BrandPartyResponse):
    accounts: list[BrandPartyAccountResponse]


class BrandPartyCreatedResponse(BrandPartyDetailResponse):
    initial_password: str


class BrandPartyAccountCreatedResponse(BrandPartyAccountResponse):
    initial_password: str


class OwnSupplierAccountResponse(BrandPartyAccountResponse):
    is_self: bool


class OwnSupplierResponse(BaseModel):
    id: str
    name: str
    supplier_category: SupplierCategory
    accounts: list[OwnSupplierAccountResponse]


class PasswordResetResponse(BaseModel):
    initial_password: str


class SupplierModelUsage(BaseModel):
    product_id: str
    code: str
    name: str
    brand_name: str
    project_count: int
    quantity: float
    share_percent: float


class SupplierBrandUsage(BaseModel):
    brand_id: str
    name: str
    product_count: int
    project_count: int
    share_percent: float


class SupplierAnalysisResponse(BaseModel):
    product_count: int
    active_product_count: int
    project_count: int
    used_model_count: int
    basis: UsageBasis
    models: list[SupplierModelUsage]
    brands: list[SupplierBrandUsage]
