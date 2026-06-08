from decimal import Decimal

from pydantic import BaseModel, Field


class SuBomItem(BaseModel):
    surface: str = Field(min_length=1)
    material_tag: str = Field(min_length=1)
    quantity: Decimal
    unit: str = Field(min_length=1)


class SuScene(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    area_m2: Decimal
    sort_order: int = 0
    bom: list[SuBomItem] = Field(default_factory=list)


class SuProject(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    client_name: str = Field(min_length=1)
    address: str = Field(min_length=1)


class SuPluginMeta(BaseModel):
    su_version: str = Field(min_length=1)
    plugin_version: str = Field(min_length=1)


class SuIngestPayload(BaseModel):
    idempotency_key: str = Field(min_length=1)
    protocol_version: str = Field(min_length=1)
    project: SuProject
    plugin_meta: SuPluginMeta
    scenes: list[SuScene]
