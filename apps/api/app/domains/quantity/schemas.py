from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class OperationVersionCreate(BaseModel):
    model_version_id: str
    source_operation_version_id: str | None = None


class PartOperationUpdate(BaseModel):
    sku_id: str | None = None
    quantity: Decimal | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=1000)


class QuantityExportCreate(BaseModel):
    operation_version_id: str
    format: str = "excel"
    template: str = "detailed"
    include_prices: bool = False


class QuantityExportResponse(BaseModel):
    id: str
    operation_version_id: str
    format: str
    template: str
    status: str
    include_prices: bool
    file_object_id: str | None = None
    error_message: str | None = None


class QuantitySyncFailureResponse(BaseModel):
    id: str
    project_code: str
    designer_account: str | None = None
    error_code: str
    error_message: str
    retriable: bool


class QuantitySyncModelFaceResponse(BaseModel):
    id: str
    code: str
    material_tag: str
    area_m2: Decimal


class QuantitySyncModelPartResponse(BaseModel):
    id: str
    face_id: str | None = None
    code: str
    name: str
    quantity: Decimal
    unit: str
    material_tag: str


class QuantitySyncModelComponentResponse(BaseModel):
    id: str
    code: str = ""
    name: str
    component_type: str = ""
    quantity_tag: str | None = None
    project_product_id: str | None = None
    project_product_code: str | None = None
    catalog_code: str | None = None
    product_name: str | None = None
    primary_image_url: str | None = None
    spec: str | None = None
    model: str | None = None
    category_name: str | None = None
    brand_name: str | None = None
    tag_names: list[str] = Field(default_factory=list)
    unit_price: Decimal | None = None
    subtotal: Decimal | None = None
    faces: list[QuantitySyncModelFaceResponse] = Field(default_factory=list)
    parts: list[QuantitySyncModelPartResponse] = Field(default_factory=list)


class QuantitySyncPayloadResponse(BaseModel):
    su_plugin_version: str = ""
    design_id: str = ""
    design_name: str
    model_key: str = ""
    source_version: str = ""
    file_size_kb: int | None = None
    component_count: int
    face_count: int
    part_count: int
    checksum: str = ""
    extras: dict[str, str] = Field(default_factory=dict)
    model: list[QuantitySyncModelComponentResponse] = Field(default_factory=list)


class QuantitySyncRecordResponse(BaseModel):
    id: str
    project_code: str
    sheet_id: str | None = None
    status: str
    model_source_version: str
    model_version_no: str | None = None
    update_content: str | None = None
    designer_account: str | None = None
    component_count: int
    face_count: int
    part_count: int
    duration_ms: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    retriable: bool
    synced_at: datetime
    payload: QuantitySyncPayloadResponse
    raw_payload: dict[str, object] | None = None


class QuantitySyncRecordListResponse(BaseModel):
    total: int
    items: list[QuantitySyncRecordResponse]


class QuantitySheetListItem(BaseModel):
    id: str
    project_code: str
    name: str
    status: str
    linked_design_name: str | None = None
    latest_model_version_no: int | None = None
    latest_model_source_version: str | None = None
    latest_operation_version_no: int | None = None
    latest_operation_status: str | None = None
    part_count: int = 0
    matched_part_count: int = 0
    unmatched_part_count: int = 0
    match_rate: int = 0
    total_amount: Decimal | None = None
    last_synced_at: datetime | None = None
    updated_at: datetime | None = None


class QuantitySheetListResponse(BaseModel):
    total: int
    items: list[QuantitySheetListItem]


class QuantityModelVersionResponse(BaseModel):
    id: str
    version_no: int
    model_key: str
    source_version: str
    status: str


class QuantityOperationVersionResponse(BaseModel):
    id: str
    model_version_id: str
    version_no: int
    status: str


class QuantityPartResponse(BaseModel):
    id: str
    component_id: str
    component_name: str | None = None
    face_id: str | None = None
    code: str
    name: str
    quantity: Decimal
    unit: str
    material_tag: str
    project_product_id: str | None = None
    project_product_code: str | None = None
    catalog_code: str | None = None
    product_name: str | None = None
    primary_image_url: str | None = None
    spec: str | None = None
    model: str | None = None
    mapped_sku_id: str | None = None
    mapped_sku_name: str | None = None
    notes: str | None = None
    unit_price: Decimal | None = None
    subtotal: Decimal | None = None
    price_list_name: str | None = None


class QuantityFaceResponse(BaseModel):
    id: str
    component_id: str
    component_name: str | None = None
    code: str
    material_tag: str
    area_m2: Decimal


class QuantitySheetDetailResponse(BaseModel):
    id: str
    project_code: str
    name: str
    status: str
    model_versions: list[QuantityModelVersionResponse]
    operation_versions: list[QuantityOperationVersionResponse]
    parts: list[QuantityPartResponse]
    faces: list[QuantityFaceResponse] = Field(default_factory=list)
    total_amount: Decimal | None = None


class QuantityComparisonResponse(BaseModel):
    added: list[dict] = Field(default_factory=list)
    deleted: list[dict] = Field(default_factory=list)
    changed: list[dict] = Field(default_factory=list)
