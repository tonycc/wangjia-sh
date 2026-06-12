from datetime import datetime

from pydantic import BaseModel, Field


class TenantInfo(BaseModel):
    id: str
    name: str
    code: str


class MembershipInfo(BaseModel):
    id: str
    joined_at: datetime


class MeResponse(BaseModel):
    identity_user_id: str
    username: str | None = None
    display_name: str | None = None
    subject_scope: str
    tenant: TenantInfo | None = None
    membership: MembershipInfo | None = None
    client_id: str
    client_type: str
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    modules_enabled: list[str] = Field(default_factory=list)
    session_id: str
    session_expires_at: datetime


class SessionItem(BaseModel):
    id: str
    client_id: str
    client_type: str
    device_label: str | None = None
    user_agent: str | None = None
    ip_address: str | None = None
    issued_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    is_current: bool
    revoked_at: datetime | None = None


class SessionsResponse(BaseModel):
    sessions: list[SessionItem]


class RevokeSessionRequest(BaseModel):
    reason: str | None = "user_action"


class ModuleAccessItem(BaseModel):
    module_code: str
    enabled: bool
    enabled_at: datetime | None = None
    disabled_at: datetime | None = None


class ModuleAccessListResponse(BaseModel):
    modules: list[ModuleAccessItem]


class UpdateModuleAccessRequest(BaseModel):
    enabled: bool


class PermissionInfo(BaseModel):
    code: str
    scope: str
    description: str | None = None


class RoleResponse(BaseModel):
    id: str
    code: str
    scope: str
    name: str
    is_system: bool
    tenant_id: str | None = None
    description: str | None = None
    permissions: list[str] = Field(default_factory=list)


class RoleListResponse(BaseModel):
    roles: list[RoleResponse]


class CreateRoleRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    permissions: list[str] = Field(default_factory=list)


class UpdateRoleRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    permissions: list[str] | None = None


class MemberInfo(BaseModel):
    membership_id: str
    identity_user_id: str
    username: str | None = None
    display_name: str | None = None
    email: str
    status: str
    roles: list[str] = Field(default_factory=list)
    joined_at: datetime
    last_login_at: datetime | None = None
    mfa_enabled: bool = False


class MembershipsResponse(BaseModel):
    members: list[MemberInfo]


class UpdateMemberRolesRequest(BaseModel):
    role_ids: list[str]
