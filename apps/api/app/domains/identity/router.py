from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.domains.identity.auth_schemas import (
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    SelectTenantRequest,
    SwitchEntryRequest,
)
from app.domains.identity.auth_service import AuthError, AuthService
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_permission,
    require_platform_permission,
    require_subject,
)
from app.domains.identity.identity_schemas import (
    CreateRoleRequest,
    MemberInfo,
    MembershipsResponse,
    MeResponse,
    ModuleAccessItem,
    ModuleAccessListResponse,
    RoleListResponse,
    SessionsResponse,
    UpdateMemberRolesRequest,
    UpdateModuleAccessRequest,
    UpdateRoleRequest,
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


def _raise_from_auth_error(exc: AuthError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail=exc.detail or {"code": exc.code, "message": exc.message},
    ) from exc


def _raise_identity_error(msg: str) -> None:
    if msg.startswith("ROLE_CODE_EXISTS"):
        raise HTTPException(
            status_code=409,
            detail={"code": "ROLE_CODE_EXISTS", "message": msg},
        )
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
    if msg in ("Role not found", "Member not found"):
        raise HTTPException(status_code=404)
    raise HTTPException(
        status_code=400, detail={"code": "BAD_REQUEST", "message": msg},
    )


# ------------------------------------------------------------------
# Auth routes
# ------------------------------------------------------------------
@router.post("/api/v1/auth/login", response_model=LoginResponse)
def login(
    request: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> LoginResponse:
    try:
        return auth.login(request)
    except AuthError as exc:
        _raise_from_auth_error(exc)


@router.post("/api/v1/auth/refresh", response_model=LoginResponse)
def refresh(
    request: RefreshRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> LoginResponse:
    try:
        return auth.refresh(request)
    except AuthError as exc:
        _raise_from_auth_error(exc)


@router.post("/api/v1/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    auth: Annotated[AuthService, Depends(get_auth_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    session = db.get(UserSession, subject.session_id)
    if session:
        auth.logout(session)
        db.commit()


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
        resp = auth.select_tenant(user, session, request)
        db.commit()
        return resp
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
        resp = auth.switch_entry(user, session, request)
        db.commit()
        return resp
    except AuthError as exc:
        _raise_from_auth_error(exc)


# ------------------------------------------------------------------
# Identity routes
# ------------------------------------------------------------------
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
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    identity.revoke_session(session_id, subject.identity_user_id)
    db.commit()


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/sessions",
    response_model=SessionsResponse,
)
def list_tenant_member_sessions(
    tenant_id: str,
    member_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:member:manage")),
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
        Depends(require_permission("tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    if tenant_id != subject.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Tenant not found"},
        )
    identity.revoke_member_session(session_id, tenant_id)
    db.commit()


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
    _subject: Annotated[
        CurrentSubject,
        Depends(require_platform_permission("platform:module:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> ModuleAccessItem:
    result = identity.set_tenant_module(tenant_id, module_code, request.enabled)
    db.commit()
    return result


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/roles",
    response_model=RoleListResponse,
)
def list_tenant_roles(
    tenant_id: str,
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> RoleListResponse:
    return RoleListResponse(roles=identity.list_tenant_roles(tenant_id))


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/roles",
    response_model=RoleListResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_tenant_role(
    tenant_id: str,
    request: CreateRoleRequest,
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> RoleListResponse:
    try:
        role = identity.create_tenant_role(
            tenant_id, request.code, request.name,
            request.description, request.permissions,
        )
        db.commit()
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
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> RoleListResponse:
    try:
        role = identity.update_tenant_role(
            tenant_id, role_id, request.name,
            request.description, request.permissions,
        )
        db.commit()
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
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:role:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> None:
    try:
        identity.delete_tenant_role(tenant_id, role_id)
        db.commit()
    except ValueError as exc:
        _raise_identity_error(str(exc))


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/memberships",
    response_model=MembershipsResponse,
)
def list_tenant_members(
    tenant_id: str,
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
) -> MembershipsResponse:
    return MembershipsResponse(
        members=identity.list_tenant_members(tenant_id)
    )


@router.put(
    "/api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/roles",
    response_model=MemberInfo,
)
def set_member_roles(
    tenant_id: str,
    member_id: str,
    request: UpdateMemberRolesRequest,
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("tenant:member:manage")),
    ],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> MemberInfo:
    try:
        member = identity.set_member_roles(
            tenant_id, member_id, request.role_ids,
        )
        db.commit()
        return member
    except ValueError as exc:
        _raise_identity_error(str(exc))
