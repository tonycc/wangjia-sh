from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_COMPONENTS_PER_PUSH = 5000
MAX_FACES_PER_COMPONENT = 5000
MAX_PARTS_PER_COMPONENT = 5000
MAX_TOTAL_ITEMS_PER_PUSH = 50000


def _validate_identifier_code(value: str) -> str:
    if value != value.strip() or not value.strip():
        raise ValueError("code must not be blank or have leading/trailing whitespace")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise ValueError("code must not contain control characters")
    return value


class SuQuantityFace(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    material_tag: str | None = Field(default=None, max_length=128)
    area_m2: Decimal

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        return _validate_identifier_code(value)


class SuQuantityPart(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    name: str = Field(max_length=256)
    quantity: Decimal
    unit: str = Field(min_length=1, max_length=16)
    material_tag: str | None = Field(default=None, max_length=128)

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        return _validate_identifier_code(value)


class SuQuantityComponent(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    parent_code: str | None = Field(default=None, min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=256)
    component_type: str = Field(min_length=1, max_length=64)
    quantity_tag: str | None = Field(default=None, min_length=1, max_length=128)
    strategy: str | None = Field(default=None, max_length=64)
    confidence: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("1"))
    project_product_id: str | None = Field(default=None, max_length=36)
    faces: list[SuQuantityFace] = Field(
        default_factory=list, max_length=MAX_FACES_PER_COMPONENT
    )
    parts: list[SuQuantityPart] = Field(
        default_factory=list, max_length=MAX_PARTS_PER_COMPONENT
    )

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        return _validate_identifier_code(value)

    @field_validator("parent_code")
    @classmethod
    def validate_parent_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_identifier_code(value)


class SuQuantityProject(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=256)

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        return _validate_identifier_code(value)


class SuQuantityPayload(BaseModel):
    protocol_version: int
    idempotency_key: str = Field(min_length=1, max_length=128)
    project: SuQuantityProject
    model_key: str = Field(min_length=1, max_length=128)
    source_version: str = Field(min_length=1, max_length=64)
    # 由插件用户在发起推送时填写；允许缺省以兼容尚未升级的旧插件。
    model_version_no: str | None = Field(default=None, min_length=1, max_length=64)
    update_content: str | None = Field(default=None, min_length=1, max_length=2000)
    # 以下元数据仅用于同步记录展示与排查，不参与算量；允许缺省以兼容旧插件。
    su_plugin_version: str | None = Field(default=None, max_length=64)
    design_id: str | None = Field(default=None, max_length=128)
    design_name: str | None = Field(default=None, max_length=256)
    file_size_kb: int | None = Field(default=None, ge=0)
    checksum: str | None = Field(default=None, max_length=256)
    # 值类型放宽为任意 JSON，读取同步记录时统一转为字符串。
    extras: dict[str, Any] | None = None
    components: list[SuQuantityComponent] = Field(max_length=MAX_COMPONENTS_PER_PUSH)

    @field_validator("idempotency_key", "model_key", "source_version")
    @classmethod
    def validate_top_level_codes(cls, value: str) -> str:
        return _validate_identifier_code(value)

    @model_validator(mode="after")
    def validate_structure(self):
        total_items = len(self.components)
        component_codes: set[str] = set()
        face_codes: set[str] = set()
        part_codes: set[str] = set()
        parent_map: dict[str, str] = {}

        for component in self.components:
            if component.code in component_codes:
                raise ValueError("duplicate component code")
            component_codes.add(component.code)
            if component.parent_code is not None:
                if component.parent_code == component.code:
                    raise ValueError(
                        f"component cannot reference itself as parent: {component.code}"
                    )
                parent_map[component.code] = component.parent_code

            total_items += len(component.faces) + len(component.parts)
            if total_items > MAX_TOTAL_ITEMS_PER_PUSH:
                raise ValueError(
                    f"total items exceed single-push limit ({MAX_TOTAL_ITEMS_PER_PUSH})"
                )

            for face in component.faces:
                if face.code in face_codes:
                    raise ValueError(f"duplicate face code: {face.code}")
                face_codes.add(face.code)
            for part in component.parts:
                if part.code in part_codes:
                    raise ValueError(f"duplicate part code: {part.code}")
                part_codes.add(part.code)

        for code, parent_code in parent_map.items():
            if parent_code not in component_codes:
                raise ValueError(f"unknown parent_code '{parent_code}' for component '{code}'")
            visited: set[str] = {code}
            cursor: str | None = parent_code
            while cursor is not None:
                if cursor in visited:
                    raise ValueError(f"circular parent_code reference detected at '{code}'")
                visited.add(cursor)
                cursor = parent_map.get(cursor)

        return self


class SuQuantityIngestResponse(BaseModel):
    sheet_id: str
    model_version_id: str
    deduplicated: bool = False
