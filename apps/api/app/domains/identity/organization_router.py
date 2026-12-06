from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.logging import get_current_trace_id, new_trace_id
from app.db.session import get_db_session
from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_any_permission,
    require_subject,
)
from app.domains.identity.navigation import (
    NavigationResponse,
    UpdateNavigationRequest,
    load_navigation,
    save_navigation,
)
from app.domains.identity.org_scope import resolve_company_scope
from app.domains.identity.organization_schemas import (
    CreateOrganizationRequest,
    OrganizationNode,
    OrganizationTreeResponse,
    TenantProfile,
    UpdateOrganizationRequest,
    UpdateTenantProfileRequest,
)
from app.domains.identity.organization_service import OrganizationService
from app.domains.identity.router import _require_same_tenant

router = APIRouter()


def get_organization_service(
    db: Annotated[Session, Depends(get_db_session)],
) -> OrganizationService:
    return OrganizationService(db)


def get_audit_service(
    db: Annotated[Session, Depends(get_db_session)],
) -> IdentityAuditService:
    return IdentityAuditService(db)


def _raise(error: ValueError) -> None:
    message = str(error)
    if message == "Tenant not found":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "BAD_REQUEST", "message": message},
    ) from error


def _audit(
    audit: IdentityAuditService,
    subject: CurrentSubject,
    action: str,
    target_id: str,
    target_type: str = "organization",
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
        result="success",
        trace_id=get_current_trace_id() or new_trace_id(),
    )


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/navigation",
    response_model=NavigationResponse,
)
def get_tenant_navigation(
    tenant_id: str,
    subject: Annotated[CurrentSubject, Depends(require_subject)],
    db: Annotated[Session, Depends(get_db_session)],
) -> NavigationResponse:
    _require_same_tenant(subject, tenant_id)
    return load_navigation(db, tenant_id)


@router.put(
    "/api/v1/identity/tenants/{tenant_id}/navigation",
    response_model=NavigationResponse,
)
def update_tenant_navigation(
    tenant_id: str,
    data: UpdateNavigationRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:navigation:manage", "tenant:profile:manage")),
    ],
    audit: Annotated[IdentityAuditService, Depends(get_audit_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> NavigationResponse:
    _require_same_tenant(subject, tenant_id)
    try:
        result = save_navigation(
            db,
            tenant_id,
            data.labels,
            subject.identity_user_id,
            group_order=data.group_order,
        )
    except ValueError as error:
        code = str(error)
        message = (
            "一级菜单排序不正确"
            if code in {"UNKNOWN_NAVIGATION_GROUP", "INVALID_NAVIGATION_GROUP_ORDER"}
            else "菜单名称不正确"
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": code, "message": message},
        ) from error
    _audit(audit, subject, "identity.navigation.update", tenant_id, target_type="tenant")
    db.commit()
    return result


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/profile",
    response_model=TenantProfile,
)
def get_tenant_profile(
    tenant_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:profile:manage", "tenant:member:manage")),
    ],
    service: Annotated[OrganizationService, Depends(get_organization_service)],
) -> TenantProfile:
    _require_same_tenant(subject, tenant_id)
    try:
        return service.get_profile(tenant_id)
    except ValueError as error:
        _raise(error)


@router.patch(
    "/api/v1/identity/tenants/{tenant_id}/profile",
    response_model=TenantProfile,
)
def update_tenant_profile(
    tenant_id: str,
    data: UpdateTenantProfileRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:profile:manage", "tenant:member:manage")),
    ],
    service: Annotated[OrganizationService, Depends(get_organization_service)],
    audit: Annotated[IdentityAuditService, Depends(get_audit_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> TenantProfile:
    _require_same_tenant(subject, tenant_id)
    try:
        profile = service.update_profile(tenant_id, data)
        _audit(audit, subject, "identity.tenant_profile.update", tenant_id)
        db.commit()
        return profile
    except ValueError as error:
        _raise(error)


@router.get(
    "/api/v1/identity/tenants/{tenant_id}/organizations",
    response_model=OrganizationTreeResponse,
)
def list_organizations(
    tenant_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission(
            "tenant:organization:manage",
            "tenant:member:manage",
            "project:read",
        )),
    ],
    service: Annotated[OrganizationService, Depends(get_organization_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> OrganizationTreeResponse:
    _require_same_tenant(subject, tenant_id)
    try:
        return service.list_nodes(tenant_id, resolve_company_scope(db, subject))
    except ValueError as error:
        _raise(error)


@router.post(
    "/api/v1/identity/tenants/{tenant_id}/organizations",
    response_model=OrganizationNode,
    status_code=status.HTTP_201_CREATED,
)
def create_organization(
    tenant_id: str,
    data: CreateOrganizationRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:organization:manage", "tenant:member:manage")),
    ],
    service: Annotated[OrganizationService, Depends(get_organization_service)],
    audit: Annotated[IdentityAuditService, Depends(get_audit_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> OrganizationNode:
    _require_same_tenant(subject, tenant_id)
    try:
        node = service.create(tenant_id, data, subject.identity_user_id)
        _audit(audit, subject, "identity.organization.create", node.id)
        db.commit()
        return node
    except ValueError as error:
        _raise(error)


@router.patch(
    "/api/v1/identity/tenants/{tenant_id}/organizations/{organization_id}",
    response_model=OrganizationNode,
)
def update_organization(
    tenant_id: str,
    organization_id: str,
    data: UpdateOrganizationRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("tenant:organization:manage", "tenant:member:manage")),
    ],
    service: Annotated[OrganizationService, Depends(get_organization_service)],
    audit: Annotated[IdentityAuditService, Depends(get_audit_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> OrganizationNode:
    _require_same_tenant(subject, tenant_id)
    try:
        node = service.update(tenant_id, organization_id, data, subject.identity_user_id)
        _audit(audit, subject, "identity.organization.update", organization_id)
        db.commit()
        return node
    except ValueError as error:
        _raise(error)
