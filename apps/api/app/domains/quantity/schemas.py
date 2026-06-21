from decimal import Decimal

from pydantic import BaseModel, Field


class OperationVersionCreate(BaseModel):
    model_version_id: str
    source_operation_version_id: str | None = None


class PartOperationUpdate(BaseModel):
    sku_id: str | None = None
    quantity: Decimal | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=1000)


class QuantitySheetListItem(BaseModel):
    id: str
    project_code: str
    name: str
    status: str
    latest_model_version_no: int | None = None
    latest_operation_version_no: int | None = None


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
    face_id: str | None = None
    code: str
    name: str
    quantity: Decimal
    unit: str
    material_tag: str
    mapped_sku_id: str | None = None
    mapped_sku_name: str | None = None
    notes: str | None = None


class QuantitySheetDetailResponse(BaseModel):
    id: str
    project_code: str
    name: str
    status: str
    model_versions: list[QuantityModelVersionResponse]
    operation_versions: list[QuantityOperationVersionResponse]
    parts: list[QuantityPartResponse]


class QuantityComparisonResponse(BaseModel):
    added: list[dict] = Field(default_factory=list)
    deleted: list[dict] = Field(default_factory=list)
    changed: list[dict] = Field(default_factory=list)
