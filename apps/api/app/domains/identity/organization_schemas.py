from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_PHONE = r"^1[3-9]\d{9}$"


class TenantProfile(BaseModel):
    id: str
    code: str
    name: str
    contact_name: str | None = None
    phone: str | None = None
    address: str | None = None
    description: str | None = None


class UpdateTenantProfileRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=128)
    contact_name: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("contact_name", "phone", "address", "description", mode="before")
    @classmethod
    def blank_to_none(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        import re

        if not re.fullmatch(_PHONE, value):
            raise ValueError("请输入 11 位手机号")
        return value


class OrganizationNode(BaseModel):
    id: str
    parent_id: str | None = None
    kind: Literal["headquarters", "branch", "project"]
    name: str
    status: Literal["active", "disabled"]
    remark: str | None = None
    direct_member_count: int = 0


class OrganizationTreeResponse(BaseModel):
    nodes: list[OrganizationNode]
    can_select_headquarters: bool


class CreateOrganizationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    kind: Literal["branch", "project"]
    name: str = Field(min_length=1, max_length=128)
    parent_id: str | None = None
    remark: str | None = Field(default=None, max_length=2000)

    @field_validator("remark", mode="before")
    @classmethod
    def blank_remark(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value


class UpdateOrganizationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=128)
    remark: str | None = Field(default=None, max_length=2000)
    status: Literal["active", "disabled"] | None = None

    @field_validator("remark", mode="before")
    @classmethod
    def blank_remark(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value
