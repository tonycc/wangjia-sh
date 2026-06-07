from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=255)
    client_id: str = Field(min_length=1, max_length=64)
    tenant_id: str | None = None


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


class AvailableTenantsResponse(BaseModel):
    code: str = "TENANT_SELECTION_REQUIRED"
    message: str = "Please select a tenant"
    available_tenants: list[TenantOption]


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


class ErrorResponse(BaseModel):
    code: str
    message: str
