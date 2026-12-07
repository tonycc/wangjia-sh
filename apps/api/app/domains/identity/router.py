from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_current_trace_id, new_trace_id
from app.db.session import get_db_session
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.identity.auth_schemas import (
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    SelectTenantRequest,
    SwitchEntryRequest,
)
from app.domains.identity.auth_service import AuthError, AuthService, hash_password
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_any_permission,
    require_permission,
    require_platform_permission,
    require_subject,
)
from app.domains.identity.identity_schemas import (
    CreateIdentityUserRequest,
    CreateMembershipRequest,
    CreateRoleRequest,
    CreateTenantRequest,
    CreateTenantUserRequest,
    IdentityUserInfo,
    IdentityUserListResponse,
    InviteExistingUserRequest,
    MemberInfo,
    MembershipsResponse,
    MeResponse,
    ModuleAccessItem,
    ModuleAccessListResponse,
    PermissionCatalogResponse,
    PermissionListResponse,
    ResetMemberPasswordRequest,
    RoleListResponse,
    SessionsResponse,
    TenantListResponse,
    TenantManagementInfo,
    UpdateIdentityUserRequest,
    UpdateMemberRolesRequest,
    UpdateModuleAccessRequest,
    UpdatePlatformUserRolesRequest,
    UpdateRoleRequest,
    UpdateTenantMemberRequest,
    UpdateTenantRequest,
)
from app.domains.identity.identity_service import IdentityService
from app.domains.identity.models import IdentityUser, UserSession

router = APIRouter(tags=["auth-identity"])


def get_auth_service(
    db: Annotated[Session, Depends(get_db_session)],
    s: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    return AuthService(db, s)


def get_identity_service(
    db: Annotated[Session, Depends(get_db_session)],
) -> IdentityService:
    return IdentityService(db)


def get_identity_audit_service(
    db: Annotated[Session, Depends(get_db_session)],
) -> IdentityAuditService:
    return IdentityAuditService(db)


def _raise_from_auth_error(exc: AuthError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail=exc.detail or {"code": exc.code, "message": exc.message},
    ) from exc


def _raise_identity_error(msg: str) -> None:
    if msg.startswith("PERMISSION_PROMOTION_DENIED"):
        raise HTTPException(
            status_code=403,
            detail={"code": "PERMISSION_PROMOTION_DENIED", "message": msg},
        )
    if msg == "SYSTEM_ROLE_IMMUTABLE":
        raise HTTPException(
            status_code=403,
            detail={"code": "SYSTEM_ROLE_IMMUTABLE", "message": msg},
        )
    if msg == "SYSTEM_ROLE_PERMISSION_LOCKED":
        raise HTTPException(
            status_code=403,
            detail={"code": "SYSTEM_ROLE_PERMISSION_LOCKED", "message": msg},
        )
    if msg == "CROSS_TENANT_ROLE":
        raise HTTPException(
            status_code=403,
            detail={"code": "CROSS_TENANT_ROLE", "message": msg},
        )
    if msg == "LAST_TENANT_ADMIN_REQUIRED":
        raise HTTPException(
            status_code=409,
            detail={"code": "LAST_TENANT_ADMIN_REQUIRED", "message": msg},
        )
    if msg == "CANNOT_DELETE_SELF":
        raise HTTPException(
            status_code=409,
            detail={"code": "CANNOT_DELETE_SELF", "message": "不能删除当前登录账号。"},
        )
    if msg == "LAST_PLATFORM_ADMIN_REQUIRED":
        raise HTTPException(
            status_code=409,
            detail={"code": "LAST_PLATFORM_ADMIN_REQUIRED", "message": msg},
        )
    if msg.startswith("INVALID_ROLE_IDS"):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_ROLE_IDS", "message": msg},
        )
    if msg.startswith("INVALID_PERMISSIONS"):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PERMISSIONS", "message": msg},
        )
    if msg in ("Role not found", "Member not found", "Tenant not found", "User not found"):
        raise HTTPException(status_code=404)
    if msg in ("TENANT_CODE_EXISTS", "IDENTITY_USER_EXISTS", "MEMBERSHIP_EXISTS"):
        raise HTTPException(
            status_code=409,
            detail={"code": msg, "message": msg},
        )
    if msg == "IDENTITY_USER_INACTIVE":
        raise HTTPException(
            status_code=409,
            detail={"code": msg, "message": msg},
        )
    if msg == "GLOBAL_IDENTITY_PASSWORD_RESET_DENIED":
        raise HTTPException(
            status_code=403,
            detail={
                "code": msg,
                "message": "该账号还属于其他租户或具有平台角色，请联系平台管理员重置密码。",
            },
        )
    if msg == "GLOBAL_IDENTITY_PROFILE_EDIT_DENIED":
        raise HTTPException(
            status_code=403,
            detail={
                "code": msg,
                "message": "该账号还属于其他租户或具有平台角色，请联系平台管理员修改账号资料。",
            },
        )
    if msg == "LOGIN_IDENTIFIER_REQUIRED":
        raise HTTPException(
            status_code=400,
            detail={"code": msg, "message": "邮箱和手机号至少保留一项。"},
        )
    if msg.startswith("INVALID_MODULES"):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_MODULES", "message": msg},
        )
    raise HTTPException(
        status_code=400, detail={"code": "BAD_REQUEST", "message": msg},
    )


def _require_same_tenant(subject: CurrentSubject, tenant_id: str) -> None:
    if subject.tenant_id != tenant_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Tenant not found"},
        )


def _require_claim_permission(subject: CurrentSubject, permission: str) -> None:
    if permission not in subject.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PERMISSION_DENIED",
                "message": f"Missing permission: {permission}",
            },
        )


def _require_tenant_or_platform_permission(
    subject: CurrentSubject,
    tenant_id: str,
    *,
    tenant_permission: str,
    platform_permission: str,
    extra_tenant_permissions: tuple[str, ...] = (),
) -> bool:
    if subject.subject_scope == "platform":
        _require_claim_permission(subject, platform_permission)
        return True
    if subject.subject_scope != "tenant":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "WRONG_SCOPE", "message": "Unsupported subject scope"},
        )
    _require_same_tenant(subject, tenant_id)
    allowed = (tenant_permission, *extra_tenant_permissions)
    if not any(code in subject.permissions for code in allowed):
        _require_claim_permission(subject, tenant_permission)
    return False


def _client_type_for(client_id: str) -> str:
    return "plugin" if client_id == "su-plugin" else "web"


def _record_subject_audit(
    audit: IdentityAuditService,
    subject: CurrentSubject,
    *,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    payload_diff: dict | None = None,
    result: str = "success",
    error_code: str | None = None,
) -> None:
    audit.record_event(
        subject_scope=SubjectScope(subject.subject_scope),
        identity_user_id=subject.identity_user_id,
        client_id=subject.client_id,
        client_type=subject.client_type,
        tenant_id=subject.tenant_id,
        membership_id=subject.membership_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        payload_diff=payload_diff,
        result=result,
        error_code=error_code,
        trace_id=get_current_trace_id() or new_trace_id(),
    )


def _record_auth_audit(
    audit: IdentityAuditService,
    *,
    action: str,
    client_id: str,
    result: str,
    identity_user_id: str | None = None,
    subject_scope: str = "anonymous",
    tenant_id: str | None = None,
    membership_id: str | None = None,
    error_code: str | None = None,
) -> None:
    audit.record_event(
        subject_scope=SubjectScope(subject_scope),
        identity_user_id=identity_user_id,
        client_id=client_id,
        client_type=_client_type_for(client_id),
        tenant_id=tenant_id,
        membership_id=membership_id,
        action=action,
        result=result,
        error_code=error_code,
        trace_id=get_current_trace_id() or new_trace_id(),
    )


# ------------------------------------------------------------------
# Auth routes
# ------------------------------------------------------------------
@router.post("/api/v1/auth/login", response_model=LoginResponse)
def login(
    request: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> LoginResponse:
    try:
        response = auth.login(request)
        _record_auth_audit(
            audit,
            action="auth.login",
            client_id=request.client_id,
            result="success",
            identity_user_id=response.subject.identity_user_id,
            subject_scope=response.subject.subject_scope,
            tenant_id=response.subject.tenant_id,
            membership_id=response.subject.membership_id,
        )
        return response
    except AuthError as exc:
        _record_auth_audit(
            audit,
            action="auth.login",
            client_id=request.client_id,
            result="failure",
            error_code=exc.code,
        )
        audit.db_session.commit()
        _raise_from_auth_error(exc)


@router.post("/api/v1/auth/refresh", response_model=LoginResponse)
def refresh(
    request: RefreshRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> LoginResponse:
    try:
        response = auth.refresh(request)
        _record_auth_audit(
            audit,
            action="auth.refresh",
            client_id=response.subject.client_id,
            result="success",
            identity_user_id=response.subject.identity_user_id,
            subject_scope=response.subject.subject_scope,
            tenant_id=response.subject.tenant_id,
            membership_id=response.subject.membership_id,
        )
        return response
    except AuthError as exc:
        _record_auth_audit(
            audit,
            action="auth.refresh",
            client_id="unknown",
            result="failure",
            error_code=exc.code,
        )
        # Persist refresh-token reuse revocation and the corresponding failure audit.
        audit.db_session.commit()
        _raise_from_auth_error(exc)


@router.post("/api/v1/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
    db: Annotated[Session, Depends(get_db_session)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    session = db.get(UserSession, subject.session_id)
    if session:
        auth.logout(session)
        _record_subject_audit(
            audit,
            subject,
            action="auth.logout",
            target_type="user_session",
            target_id=session.id,
        )


@router.post("/api/v1/auth/select-tenant", response_model=LoginResponse)
def select_tenant(
    request: SelectTenantRequest,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> LoginResponse:
    user = db.get(IdentityUser, subject.identity_user_id)
    session = db.get(UserSession, subject.session_id)
    if user is None or session is None:
        raise HTTPException(status_code=401)
    try:
        return auth.select_tenant(user, session, request)
    except AuthError as exc:
        _raise_from_auth_error(exc)


@router.post("/api/v1/auth/switch-entry", response_model=LoginResponse)
def switch_entry(
    request: SwitchEntryRequest,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> LoginResponse:
    user = db.get(IdentityUser, subject.identity_user_id)
    session = db.get(UserSession, subject.session_id)
    if user is None or session is None:
        raise HTTPException(status_code=401)
    try:
        return auth.switch_entry(user, session, request)
    except AuthError as exc:
        _raise_from_auth_error(exc)


# ------------------------------------------------------------------
# Identity routes
# ------------------------------------------------------------------
@router.get(
    "/api/v1/identity/tenants",
    response_model=TenantListResponse,
)
def list_tenants(
    _subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:tenant:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> TenantListResponse:
    return TenantListResponse(tenants=identity.list_tenants())


@router.post(
    "/api/v1/identity/tenants",
    response_model=TenantManagementInfo,
    status_code=status.HTTP_201_CREATED,
)
def create_tenant(
    request: CreateTenantRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:tenant:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> TenantManagementInfo:
    try:
        tenant = identity.create_tenant(
            code=request.code,
            name=request.name,
            description=request.description,
            modules_enabled=list(request.modules_enabled),
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.tenant.create",
            target_type="tenant",
            target_id=tenant.id,
            payload_diff={"code": tenant.code, "modules": tenant.modules_enabled},
        )
        return tenant
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.patch(
    "/api/v1/identity/tenants/{tenant_id}",
    response_model=TenantManagementInfo,
)
def update_tenant(
    tenant_id: str,
    request: UpdateTenantRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:tenant:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> TenantManagementInfo:
    try:
        tenant = identity.update_tenant(
            tenant_id,
            name=request.name,
            description=request.description,
            status=request.status,
            description_provided="description" in request.model_fields_set,
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.tenant.update",
            target_type="tenant",
            target_id=tenant.id,
            payload_diff=request.model_dump(exclude_unset=True),
        )
        return tenant
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.get(
    "/api/v1/identity/users",
    response_model=IdentityUserListResponse,
)
def list_identity_users(
    _subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> IdentityUserListResponse:
    return IdentityUserListResponse(users=identity.list_identity_users())


@router.get(
    "/api/v1/identity/permissions",
    response_model=PermissionCatalogResponse,
)
def list_permission_catalog(
    _subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> PermissionCatalogResponse:
    return PermissionCatalogResponse(
        permissions=identity.list_permission_catalog()
    )


@router.post(
    "/api/v1/identity/users",
    response_model=IdentityUserInfo,
    status_code=status.HTTP_201_CREATED,
)
def create_identity_user(
    request: CreateIdentityUserRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> IdentityUserInfo:
    try:
        user = identity.create_identity_user(
            email=request.email,
            phone=request.phone,
            display_name=request.display_name,
            password_hash=hash_password(request.password),
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.user.create",
            target_type="identity_user",
            target_id=user.id,
        )
        return user
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.patch(
    "/api/v1/identity/users/{user_id}",
    response_model=IdentityUserInfo,
)
def update_identity_user(
    user_id: str,
    request: UpdateIdentityUserRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> IdentityUserInfo:
    try:
        user = identity.update_identity_user(
            user_id,
            display_name=request.display_name,
            status=request.status,
            display_name_provided="display_name" in request.model_fields_set,
            email=request.email,
            phone=request.phone,
            email_provided="email" in request.model_fields_set,
            phone_provided="phone" in request.model_fields_set,
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.user.update",
            target_type="identity_user",
            target_id=user.id,
            payload_diff={"status": request.status} if request.status else None,
        )
        return user
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.post(
    "/api/v1/identity/users/{user_id}/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reset_identity_user_password(
    user_id: str,
    request: ResetMemberPasswordRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    try:
        identity.reset_identity_user_password(
            user_id, hash_password(request.new_password.get_secret_value())
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.user_password.reset",
            target_type="identity_user",
            target_id=user_id,
        )
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.get(
    "/api/v1/identity/platform-roles",
    response_model=RoleListResponse,
)
def list_platform_roles(
    _subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> RoleListResponse:
    return RoleListResponse(roles=identity.list_platform_roles())


@router.put(
    "/api/v1/identity/users/{user_id}/platform-roles",
    response_model=IdentityUserInfo,
)
def set_platform_user_roles(
    user_id: str,
    request: UpdatePlatformUserRolesRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:user:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> IdentityUserInfo:
    try:
        user = identity.set_platform_user_roles(user_id, request.role_ids)
        _record_subject_audit(
            audit,
            subject,
            action="identity.platform_roles.update",
            target_type="identity_user",
            target_id=user.id,
            payload_diff={"role_ids": request.role_ids},
        )
        return user
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.get("/api/v1/identity/me", response_model=MeResponse)
def get_me(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> MeResponse:
    return identity.get_me(
        identity_user_id=subject.identity_user_id,
        tenant_id=subject.tenant_id,
        membership_id=subject.membership_id,
        client_id=subject.client_id,
        client_type=subject.client_type,
        roles=subject.roles,
        permissions=subject.permissions,
        session_id=subject.session_id,
        session_expires_at=subject.session_expires_at,
    )


@router.get("/api/v1/identity/me/sessions", response_model=SessionsResponse)
def list_my_sessions(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> SessionsResponse:
    return SessionsResponse(
        sessions=identity.list_my_sessions(
            subject.identity_user_id, subject.session_id,
        )
    )


@router.delete(
    "/api/v1/identity/me/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_my_session(
    session_id: str,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    identity.revoke_session(session_id, subject.identity_user_id)
    _record_subject_audit(
        audit,
        subject,
        action="identity.session.revoke",
        target_type="user_session",
        target_id=session_id,
    )


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/sessions",
    response_model=SessionsResponse,
)
def list_tenant_member_sessions(
    tenant_id: str,
    member_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:session:manage", "tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> SessionsResponse:
    if tenant_id != subject.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Tenant not found"},
        )
    try:
        return SessionsResponse(
            sessions=identity.list_member_sessions(tenant_id, member_id)
        )
    except ValueError:
        return SessionsResponse(sessions=[])


@router.delete(
    "/api/v1/identity/tenants/{tenant_id}/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_tenant_member_session(
    tenant_id: str,
    session_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:session:manage", "tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    if tenant_id != subject.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Tenant not found"},
        )
    identity.revoke_member_session(session_id, tenant_id)
    _record_subject_audit(
        audit,
        subject,
        action="identity.member_session.revoke",
        target_type="user_session",
        target_id=session_id,
    )


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/modules",
    response_model=ModuleAccessListResponse,
)
def get_tenant_modules(
    tenant_id: str,
    _subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:module:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> ModuleAccessListResponse:
    return ModuleAccessListResponse(
        modules=identity.get_tenant_modules(tenant_id)
    )


@router.put(
    "/api/v1/identity/tenants/{tenant_id}/modules/{module_code}",
    response_model=ModuleAccessItem,
)
def set_tenant_module(
    tenant_id: str,
    module_code: str,
    request: UpdateModuleAccessRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:module:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> ModuleAccessItem:
    try:
        module = identity.set_tenant_module(tenant_id, module_code, request.enabled)
    except ValueError as exc:
        _raise_identity_error(str(exc))
    _record_subject_audit(
        audit,
        subject,
        action="identity.module.update",
        target_type="tenant_module_access",
        target_id=tenant_id,
        payload_diff={"module_code": module_code, "enabled": request.enabled},
    )
    return module


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/roles",
    response_model=RoleListResponse,
)
def list_tenant_roles(
    tenant_id: str,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> RoleListResponse:
    _require_tenant_or_platform_permission(
        subject,
        tenant_id,
        tenant_permission="tenant:role:manage",
        platform_permission="platform:membership:manage",
    )
    return RoleListResponse(roles=identity.list_tenant_roles(tenant_id))


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/permissions",
    response_model=PermissionListResponse,
)
def list_assignable_permissions(
    tenant_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:permission:read", "tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> PermissionListResponse:
    _require_same_tenant(subject, tenant_id)
    return PermissionListResponse(
        permissions=identity.list_assignable_permissions(tenant_id=tenant_id)
    )


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/roles",
    response_model=RoleListResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_tenant_role(
    tenant_id: str,
    request: CreateRoleRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> RoleListResponse:
    _require_same_tenant(subject, tenant_id)
    try:
        role = identity.create_tenant_role(
            tenant_id, request.name,
            request.description, request.permissions,
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.role.create",
            target_type="role",
            target_id=role.id,
            payload_diff={"code": role.code, "permissions": role.permissions},
        )
        return RoleListResponse(roles=[role])
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.patch(
    "/api/v1/identity/tenants/{tenant_id}/roles/{role_id}",
    response_model=RoleListResponse,
)
def update_tenant_role(
    tenant_id: str,
    role_id: str,
    request: UpdateRoleRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> RoleListResponse:
    _require_same_tenant(subject, tenant_id)
    try:
        role = identity.update_tenant_role(
            tenant_id, role_id, request.name,
            request.description, request.permissions,
            description_provided="description" in request.model_fields_set,
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.role.update",
            target_type="role",
            target_id=role.id,
            payload_diff=request.model_dump(exclude_unset=True),
        )
        return RoleListResponse(roles=[role])
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.delete(
    "/api/v1/identity/tenants/{tenant_id}/roles/{role_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_tenant_role(
    tenant_id: str,
    role_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    _require_same_tenant(subject, tenant_id)
    try:
        identity.delete_tenant_role(tenant_id, role_id)
        _record_subject_audit(
            audit,
            subject,
            action="identity.role.delete",
            target_type="role",
            target_id=role_id,
        )
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/memberships",
    response_model=MembershipsResponse,
)
def list_tenant_members(
    tenant_id: str,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> MembershipsResponse:
    _require_tenant_or_platform_permission(
        subject,
        tenant_id,
        tenant_permission="tenant:user:manage",
        platform_permission="platform:membership:manage",
        extra_tenant_permissions=("tenant:member:manage",),
    )
    return MembershipsResponse(
        members=identity.list_tenant_members(tenant_id)
    )


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/users",
    response_model=MemberInfo,
    status_code=status.HTTP_201_CREATED,
)
def create_tenant_user(
    tenant_id: str,
    request: CreateTenantUserRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:invite")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> MemberInfo:
    _require_same_tenant(subject, tenant_id)
    try:
        member = identity.create_tenant_user(
            tenant_id,
            email=request.email,
            phone=request.phone,
            display_name=request.display_name,
            password_hash=hash_password(request.password),
            role_ids=request.role_ids,
            headquarters=request.headquarters,
            organization_id=request.organization_id,
            organization_specified=(
                "headquarters" in request.model_fields_set
                or "organization_id" in request.model_fields_set
            ),
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.tenant_user.create",
            target_type="tenant_membership",
            target_id=member.membership_id,
            payload_diff={"role_ids": request.role_ids},
        )
        return member
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/memberships/invite",
    response_model=MemberInfo,
    status_code=status.HTTP_201_CREATED,
)
def invite_existing_user(
    tenant_id: str,
    request: InviteExistingUserRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:invite")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> MemberInfo:
    _require_same_tenant(subject, tenant_id)
    try:
        member = identity.invite_existing_user(
            tenant_id,
            request.account,
            request.role_ids,
            headquarters=request.headquarters,
            organization_id=request.organization_id,
            organization_specified=(
                "headquarters" in request.model_fields_set
                or "organization_id" in request.model_fields_set
            ),
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.membership.invite",
            target_type="tenant_membership",
            target_id=member.membership_id,
            payload_diff={"role_ids": request.role_ids},
        )
        return member
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/memberships",
    response_model=MemberInfo,
    status_code=status.HTTP_201_CREATED,
)
def create_tenant_membership(
    tenant_id: str,
    request: CreateMembershipRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:membership:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> MemberInfo:
    try:
        member = identity.create_membership(
            tenant_id,
            request.identity_user_id,
            request.role_ids,
            headquarters=request.headquarters,
            organization_id=request.organization_id,
            organization_specified=(
                "headquarters" in request.model_fields_set
                or "organization_id" in request.model_fields_set
            ),
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.membership.create",
            target_type="tenant_membership",
            target_id=member.membership_id,
            payload_diff={"tenant_id": tenant_id, "role_ids": request.role_ids},
        )
        return member
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.put(
    "/api/v1/identity/tenants/{tenant_id}/memberships/{member_id}",
    response_model=MemberInfo,
)
def update_tenant_member(
    tenant_id: str,
    member_id: str,
    request: UpdateTenantMemberRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:user:manage", "tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> MemberInfo:
    _require_same_tenant(subject, tenant_id)
    try:
        member = identity.update_tenant_member(
            tenant_id, member_id,
            email=request.email,
            phone=request.phone,
            display_name=request.display_name,
            role_ids=request.role_ids,
            headquarters=request.headquarters,
            organization_id=request.organization_id,
            organization_specified=(
                "headquarters" in request.model_fields_set
                or "organization_id" in request.model_fields_set
            ),
        )
        _record_subject_audit(
            audit, subject,
            action="identity.member.update",
            target_type="tenant_membership",
            target_id=member.membership_id,
            payload_diff={"role_ids": request.role_ids},
        )
        return member
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.put(
    "/api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/roles",
    response_model=MemberInfo,
)
def set_member_roles(
    tenant_id: str,
    member_id: str,
    request: UpdateMemberRolesRequest,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> MemberInfo:
    is_platform = _require_tenant_or_platform_permission(
        subject,
        tenant_id,
        tenant_permission="tenant:user:manage",
        platform_permission="platform:membership:manage",
        extra_tenant_permissions=("tenant:member:manage",),
    )
    try:
        member = identity.set_member_roles(
            tenant_id,
            member_id,
            request.role_ids,
            allow_remove_last_admin=is_platform,
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.membership_roles.update",
            target_type="tenant_membership",
            target_id=member.membership_id,
            payload_diff={"role_ids": request.role_ids},
        )
        return member
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.delete(
    "/api/v1/identity/tenants/{tenant_id}/memberships/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_tenant_member(
    tenant_id: str,
    member_id: str,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    is_platform = _require_tenant_or_platform_permission(
        subject,
        tenant_id,
        tenant_permission="tenant:user:manage",
        platform_permission="platform:membership:manage",
        extra_tenant_permissions=("tenant:member:manage",),
    )
    try:
        identity.delete_tenant_member(
            tenant_id,
            member_id,
            actor_id=subject.identity_user_id,
            allow_remove_last_admin=is_platform,
            allow_delete_self=is_platform,
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.member.delete",
            target_type="tenant_membership",
            target_id=member_id,
            payload_diff={"tenant_id": tenant_id},
        )
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reset_tenant_member_password(
    tenant_id: str,
    member_id: str,
    request: ResetMemberPasswordRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:user:manage", "tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    audit: Annotated[IdentityAuditService, Depends(get_identity_audit_service)],
) -> None:
    _require_same_tenant(subject, tenant_id)
    try:
        identity.reset_tenant_member_password(
            tenant_id, member_id, hash_password(request.new_password.get_secret_value())
        )
        _record_subject_audit(
            audit,
            subject,
            action="identity.member_password.reset",
            target_type="identity_user",
            target_id=member_id,
        )
    except ValueError as exc:
        _raise_identity_error(str(exc))
