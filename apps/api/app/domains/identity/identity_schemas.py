from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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
    category: str
    category_name: str
    category_order: int
    description: str | None = None


class PermissionListResponse(BaseModel):
    permissions: list[PermissionInfo]


class PermissionCatalogItem(BaseModel):
    code: str
    scope: str
    category: str
    category_name: str
    category_order: int
    description: str | None = None
    status: Literal["active", "inactive"]
    assignable: bool
    system_roles: list[str] = Field(default_factory=list)
    custom_role_count: int = 0


class PermissionCatalogResponse(BaseModel):
    permissions: list[PermissionCatalogItem]


class TenantManagementInfo(BaseModel):
    id: str
    code: str
    name: str
    status: str
    description: str | None = None
    modules_enabled: list[str] = Field(default_factory=list)


class TenantListResponse(BaseModel):
    tenants: list[TenantManagementInfo]


class CreateTenantRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    modules_enabled: list[Literal["supply", "render", "ops"]] = Field(
        default_factory=lambda: ["supply"]
    )


class UpdateTenantRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    status: Literal["active", "suspended"] | None = None


class UserMembershipInfo(BaseModel):
    membership_id: str
    tenant_id: str
    tenant_name: str
    status: str
    roles: list[str] = Field(default_factory=list)


class IdentityUserInfo(BaseModel):
    id: str
    email: str
    username: str | None = None
    display_name: str | None = None
    status: str
    platform_roles: list[str] = Field(default_factory=list)
    memberships: list[UserMembershipInfo] = Field(default_factory=list)
    last_login_at: datetime | None = None
    mfa_enabled: bool = False


class IdentityUserListResponse(BaseModel):
    users: list[IdentityUserInfo]


class CreateIdentityUserRequest(BaseModel):
    email: str = Field(
        min_length=3,
        max_length=255,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    username: str | None = Field(default=None, min_length=1, max_length=64)
    display_name: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=8, max_length=255)


class UpdateIdentityUserRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=128)
    status: Literal["active", "disabled"] | None = None


class UpdatePlatformUserRolesRequest(BaseModel):
    role_ids: list[str]


class CreateMembershipRequest(BaseModel):
    identity_user_id: str
    role_ids: list[str] = Field(default_factory=list)


class CreateTenantUserRequest(BaseModel):
    email: str = Field(
        min_length=3,
        max_length=255,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    username: str | None = Field(default=None, min_length=1, max_length=64)
    display_name: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=8, max_length=255)
    role_ids: list[str] = Field(default_factory=list)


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
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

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
