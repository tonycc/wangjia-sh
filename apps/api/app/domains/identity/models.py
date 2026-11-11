from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import PlatformBase, now_utc


class IdentityUser(PlatformBase):
    __tablename__ = "identity_users"

    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    platform_permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        CheckConstraint(
            "email IS NOT NULL OR phone IS NOT NULL",
            name="ck_identity_users_login_identifier",
        ),
        UniqueConstraint("email", name="uq_identity_users_email"),
        UniqueConstraint("phone", name="uq_identity_users_phone"),
        Index(
            "uq_identity_users_username",
            "username",
            unique=True,
            postgresql_where=text("username IS NOT NULL"),
        ),
        Index("ix_identity_users_status", "status"),
    )


class Tenant(PlatformBase):
    __tablename__ = "tenants"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (UniqueConstraint("code", name="uq_tenants_code"),)


class TenantMembership(PlatformBase):
    __tablename__ = "tenant_memberships"

    identity_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")
    permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    headquarters: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("identity_organizations.id"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("identity_user_id", "tenant_id", name="uq_membership_user_tenant"),
        CheckConstraint(
            "NOT (headquarters AND organization_id IS NOT NULL)",
            name="ck_membership_org_exclusive",
        ),
        Index("ix_membership_tenant_status", "tenant_id", "status"),
        Index("ix_membership_organization", "organization_id"),
    )


class Organization(PlatformBase):
    """总公司以下的公司。总公司不是一行，租户本身就是总公司。

    直接挂在总公司下的记录 kind 为 branch，再往下为 project。
    管理端不再区分这两种，统一按下级公司展示和新建。
    """

    __tablename__ = "identity_organizations"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("identity_organizations.id"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('branch', 'project')", name="ck_organizations_kind"),
        CheckConstraint("status IN ('active', 'disabled')", name="ck_organizations_status"),
        CheckConstraint(
            "(kind = 'branch' AND parent_id IS NULL) OR "
            "(kind = 'project' AND parent_id IS NOT NULL)",
            name="ck_organizations_parent",
        ),
        Index("ix_organizations_tenant", "tenant_id", "parent_id"),
    )


class TenantModuleAccess(PlatformBase):
    __tablename__ = "tenant_module_access"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    module_code: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "module_code", name="uq_module_access_tenant_module"),
    )


class AppClient(PlatformBase):
    __tablename__ = "app_clients"

    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_type: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (UniqueConstraint("client_id", name="uq_app_clients_client_id"),)


class Role(PlatformBase):
    __tablename__ = "roles"

    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        Index(
            "uq_roles_platform_code",
            "code",
            unique=True,
            postgresql_where=text("tenant_id IS NULL AND deleted_at IS NULL"),
            sqlite_where=text("tenant_id IS NULL AND deleted_at IS NULL"),
        ),
        Index(
            "uq_roles_tenant_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("tenant_id IS NOT NULL AND deleted_at IS NULL"),
            sqlite_where=text("tenant_id IS NOT NULL AND deleted_at IS NULL"),
        ),
        Index("ix_roles_tenant", "tenant_id"),
    )


class Permission(PlatformBase):
    __tablename__ = "permissions"

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    category_name: Mapped[str] = mapped_column(String(64), nullable=False, default="其他")
    category_order: Mapped[int] = mapped_column(Integer, nullable=False, default=999)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("code", name="uq_permissions_code"),)


class RolePermission(PlatformBase):
    __tablename__ = "role_permissions"

    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id"), nullable=False)
    permission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("permissions.id"), nullable=False
    )

    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),)


class TenantSystemRoleOverride(PlatformBase):
    """本租户对可编辑系统角色的权限覆盖。没有这一行时沿用全局模板。"""

    __tablename__ = "tenant_system_role_overrides"

    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id"), nullable=False)

    __table_args__ = (
        Index(
            "uq_tenant_system_role_override",
            "tenant_id",
            "role_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index("ix_tenant_system_role_override_tenant", "tenant_id"),
    )


class TenantSystemRoleOverridePermission(PlatformBase):
    __tablename__ = "tenant_system_role_override_permissions"

    override_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenant_system_role_overrides.id"), nullable=False
    )
    permission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("permissions.id"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "override_id",
            "permission_id",
            name="uq_tenant_system_role_override_permission",
        ),
    )


class TenantMembershipRole(PlatformBase):
    __tablename__ = "tenant_membership_roles"

    membership_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenant_memberships.id"), nullable=False
    )
    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id"), nullable=False)

    __table_args__ = (
        UniqueConstraint("membership_id", "role_id", name="uq_membership_role"),
        Index("ix_membership_role_membership", "membership_id"),
        Index("ix_membership_role_role", "role_id"),
    )


class PlatformUserRole(PlatformBase):
    """Binds an identity_user to a platform-scope role.

    Platform subjects are membership-less, so platform role grants cannot live
    in tenant_membership_roles. This is the only mechanism that designates a
    platform administrator; a user with no row here gets no platform access.
    """

    __tablename__ = "platform_user_roles"

    identity_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id"), nullable=False)

    __table_args__ = (
        UniqueConstraint("identity_user_id", "role_id", name="uq_platform_user_role"),
        Index("ix_platform_user_role_user", "identity_user_id"),
        Index("ix_platform_user_role_role", "role_id"),
    )


class UserSession(PlatformBase):
    __tablename__ = "user_sessions"

    identity_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id"), nullable=True
    )
    membership_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenant_memberships.id"), nullable=True
    )
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_type: Mapped[str] = mapped_column(String(16), nullable=False)
    device_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_sessions_user_revoked", "identity_user_id", "revoked_at"),
        Index("ix_sessions_tenant", "tenant_id"),
    )


class RefreshToken(PlatformBase):
    __tablename__ = "refresh_tokens"

    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("user_sessions.id"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_token_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("refresh_tokens.id"), nullable=True
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_refresh_tokens_hash"),
        Index("ix_refresh_session", "session_id"),
    )


class IdentityAuditEvent(PlatformBase):
    __tablename__ = "identity_audit_events"

    subject_scope: Mapped[str] = mapped_column(String(16), nullable=False)
    identity_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=True
    )
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_type: Mapped[str] = mapped_column(String(16), nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenants.id"), nullable=True
    )
    membership_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tenant_memberships.id"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    payload_diff: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index(
            "ix_identity_audit_subject_time",
            "subject_scope",
            "identity_user_id",
            "created_at",
        ),
        Index("ix_identity_audit_tenant_time", "tenant_id", "created_at"),
        Index("ix_identity_audit_action_time", "action", "created_at"),
        Index("ix_identity_audit_trace", "trace_id"),
    )
