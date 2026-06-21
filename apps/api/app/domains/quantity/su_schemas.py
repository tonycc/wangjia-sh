from decimal import Decimal

from pydantic import BaseModel, Field, model_validator


class SuQuantityFace(BaseModel):
    code: str = Field(min_length=1)
    material_tag: str = Field(min_length=1)
    area_m2: Decimal


class SuQuantityPart(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: Decimal
    unit: str = Field(min_length=1)
    material_tag: str = Field(min_length=1)


class SuQuantityComponent(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    component_type: str = Field(min_length=1)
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
    components: list[SuQuantityComponent]

    @model_validator(mode="after")
    def validate_component_codes(self):
        codes = [component.code for component in self.components]
        if len(codes) != len(set(codes)):
            raise ValueError("duplicate component code")
        return self
