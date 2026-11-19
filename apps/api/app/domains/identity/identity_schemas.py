from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.domains.identity.modules import DEFAULT_TENANT_MODULES, TenantModuleCode

_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
_PHONE = r"^1[3-9]\d{9}$"


class LoginIdentifiers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str | None = Field(default=None, min_length=3, max_length=255, pattern=_EMAIL)
    phone: str | None = Field(default=None, pattern=_PHONE)

    @model_validator(mode="after")
    def require_identifier(self):
        if not self.email and not self.phone:
            raise ValueError("邮箱和手机号至少填写一项")
        return self


class TenantInfo(BaseModel):
    id: str
    name: str
    code: str


class MembershipInfo(BaseModel):
    id: str
    joined_at: datetime


class MeResponse(BaseModel):
    identity_user_id: str
    email: str | None = None
    phone: str | None = None
    display_name: str | None = None
    subject_scope: str
    tenant: TenantInfo | None = None
    membership: MembershipInfo | None = None
    organization_name: str | None = None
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
    modules_enabled: list[TenantModuleCode] = Field(
        default_factory=lambda: list(DEFAULT_TENANT_MODULES)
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
    email: str | None = None
    phone: str | None = None
    display_name: str | None = None
    status: str
    platform_roles: list[str] = Field(default_factory=list)
    memberships: list[UserMembershipInfo] = Field(default_factory=list)
    last_login_at: datetime | None = None
    mfa_enabled: bool = False


class IdentityUserListResponse(BaseModel):
    users: list[IdentityUserInfo]


class CreateIdentityUserRequest(LoginIdentifiers):
    display_name: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=8, max_length=255)


class UpdateIdentityUserRequest(BaseModel):
    email: str | None = Field(default=None, min_length=3, max_length=255, pattern=_EMAIL)
    phone: str | None = Field(default=None, pattern=_PHONE)
    display_name: str | None = Field(default=None, max_length=128)
    status: Literal["active", "disabled"] | None = None


class UpdatePlatformUserRolesRequest(BaseModel):
    role_ids: list[str]


class CreateMembershipRequest(BaseModel):
    identity_user_id: str
    role_ids: list[str] = Field(default_factory=list)
    headquarters: bool = False
    organization_id: str | None = None


class CreateTenantUserRequest(LoginIdentifiers):
    display_name: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=8, max_length=255)
    role_ids: list[str] = Field(default_factory=list)
    headquarters: bool = False
    organization_id: str | None = None


class InviteExistingUserRequest(BaseModel):
    account: str = Field(
        min_length=3, max_length=255,
        validation_alias=AliasChoices("account", "email"),
    )
    role_ids: list[str] = Field(default_factory=list)
    headquarters: bool = False
    organization_id: str | None = None

    @model_validator(mode="after")
    def validate_account(self):
        import re
        if not re.fullmatch(_EMAIL, self.account) and not re.fullmatch(_PHONE, self.account):
            raise ValueError("请输入有效的邮箱或手机号")
        return self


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
    display_name: str | None = None
    email: str | None = None
    phone: str | None = None
    status: str
    identity_status: str | None = None
    roles: list[str] = Field(default_factory=list)
    headquarters: bool = False
    organization_id: str | None = None
    organization_name: str | None = None
    joined_at: datetime
    last_login_at: datetime | None = None
    mfa_enabled: bool = False


class MembershipsResponse(BaseModel):
    members: list[MemberInfo]


class UpdateMemberRolesRequest(BaseModel):
    role_ids: list[str]


class UpdateTenantMemberRequest(LoginIdentifiers):
    display_name: str | None = Field(default=None, max_length=128)
    role_ids: list[str]
    headquarters: bool = False
    organization_id: str | None = None


class ResetMemberPasswordRequest(BaseModel):
    new_password: SecretStr = Field(min_length=8, max_length=255)
