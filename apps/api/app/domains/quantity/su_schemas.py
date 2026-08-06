from decimal import Decimal

from pydantic import BaseModel, Field, model_validator


class SuQuantityFace(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    material_tag: str | None = Field(default=None, max_length=128)
    area_m2: Decimal


class SuQuantityPart(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    name: str = Field(max_length=256)
    quantity: Decimal
    unit: str = Field(min_length=1, max_length=16)
    material_tag: str | None = Field(default=None, max_length=128)


class SuQuantityComponent(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=256)
    component_type: str = Field(min_length=1, max_length=64)
    quantity_tag: str | None = Field(default=None, min_length=1, max_length=128)
    project_product_id: str | None = Field(default=None, max_length=36)
    faces: list[SuQuantityFace] = Field(default_factory=list)
    parts: list[SuQuantityPart] = Field(default_factory=list)


class SuQuantityProject(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)


class SuQuantityPayload(BaseModel):
    protocol_version: int
    idempotency_key: str = Field(min_length=1)
    project: SuQuantityProject
    model_key: str = Field(min_length=1)
    source_version: str = Field(min_length=1)
    # 由插件用户在发起推送时填写；允许缺省以兼容尚未升级的旧插件。
    model_version_no: str | None = Field(default=None, min_length=1, max_length=64)
    update_content: str | None = Field(default=None, min_length=1, max_length=2000)
    components: list[SuQuantityComponent]

    @model_validator(mode="after")
    def validate_component_codes(self):
        codes = [component.code for component in self.components]
        if len(codes) != len(set(codes)):
            raise ValueError("duplicate component code")
        return self
