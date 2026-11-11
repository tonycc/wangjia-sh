from typing import Literal

from pydantic import AliasChoices, BaseModel, Field

LoginEntryRole = Literal["tenant-admin", "project-ops", "brand-party"]


class LoginRequest(BaseModel):
    account: str = Field(
        min_length=1, max_length=255,
        validation_alias=AliasChoices("account", "username"),
    )
    password: str = Field(min_length=1, max_length=255)
    client_id: str = Field(min_length=1, max_length=64)
    tenant_id: str | None = None
    entry_role: LoginEntryRole | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class SelectTenantRequest(BaseModel):
    tenant_id: str


class SwitchEntryRequest(BaseModel):
    target_client_id: str
    target_tenant_id: str | None = None


class TenantOption(BaseModel):
    tenant_id: str
    tenant_name: str
    roles: list[str] = Field(default_factory=list)


class TokenSubject(BaseModel):
    identity_user_id: str
    tenant_id: str | None = None
    membership_id: str | None = None
    subject_scope: str
    client_id: str
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    subject: TokenSubject

