from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class BomItemUpdate(BaseModel):
    quantity: Decimal | None = None
    notes: str | None = None


class MapSkuRequest(BaseModel):
    sku_id: str


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------
class QuoteProjectListItem(BaseModel):
    model_config = {"from_attributes": True}
    id: str
    code: str
    name: str
    client_name: str
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QuoteImportInfo(BaseModel):
    model_config = {"from_attributes": True}
    id: str
    status: str
    protocol_version: str
    plugin_version: str
    su_version: str
    created_at: datetime | None = None


class BomItemResponse(BaseModel):
    model_config = {"from_attributes": True}
    id: str
    scene_id: str
    surface_type: str
    material_tag: str
    quantity: Decimal
    unit: str
    mapped_sku_id: str | None = None
    sku_code_snapshot: str | None = None
    sku_name_snapshot: str | None = None
    brand_name_snapshot: str | None = None
    unit_price_snapshot: Decimal | None = None
    subtotal: Decimal | None = None
    notes: str | None = None


class QuoteSceneResponse(BaseModel):
    model_config = {"from_attributes": True}
    id: str
    code: str
    name: str
    area_m2: Decimal
    sort_order: int
    bom_items: list[BomItemResponse] = Field(default_factory=list)


class QuoteDetailResponse(BaseModel):
    id: str
    code: str
    name: str
    client_name: str
    address: str
    status: str
    active_import: QuoteImportInfo | None = None
    scenes: list[QuoteSceneResponse] = Field(default_factory=list)
    total_amount: Decimal | None = None
    unmapped_count: int = 0
    bom_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QuoteListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[QuoteProjectListItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Export request / response
# ---------------------------------------------------------------------------
class CreateExportRequest(BaseModel):
    format: str  # "excel" or "pdf"
    template: str = "detailed"  # "detailed", "summary", "simple"


class ExportStatusResponse(BaseModel):
    model_config = {"from_attributes": True}
    id: str
    quote_project_id: str
    format: str
    template: str
    status: str
    file_url: str | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None
