from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.domains.identity.jwt_utils import decode_access_token
from app.domains.identity.models import TenantMembership, TenantModuleAccess, UserSession


@dataclass(frozen=True, slots=True)
class CurrentSubject:
    identity_user_id: str
    tenant_id: str | None
    membership_id: str | None
    session_id: str
    client_id: str
    client_type: str
    subject_scope: str
    roles: list[str]
    permissions: list[str]
    permission_version: int
    session_expires_at: datetime


def require_subject(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> CurrentSubject:
    token = _extract_bearer_token(authorization)
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID", "message": "Missing token"},
        )

    try:
        claims = decode_access_token(token, settings)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID", "message": "Invalid token"},
        ) from exc

    session = db_session.get(UserSession, claims.get("session_id"))
    if session is None or session.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID", "message": "Session not found or revoked"},
        )

    # Verify permission_version
    membership_id = claims.get("membership_id")
    if membership_id:
        membership = db_session.get(TenantMembership, membership_id)
        if membership and membership.permission_version != claims.get(
            "permission_version"
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "code": "PERMISSION_VERSION_MISMATCH",
                    "message": "Permission version changed, please refresh",
                },
            )

    # Update last_seen
    session.last_seen_at = datetime.now(UTC)

    return CurrentSubject(
        identity_user_id=claims["sub"],
        tenant_id=claims.get("tenant_id"),
        membership_id=membership_id,
        session_id=claims["session_id"],
        client_id=claims["client_id"],
        client_type=claims["client_type"],
        subject_scope=claims["subject_scope"],
        roles=claims.get("roles", []),
        permissions=claims.get("scopes", []),
        permission_version=claims.get("permission_version", 1),
        session_expires_at=session.expires_at,
    )


def require_permission(*permission_codes: str):
    def dependency(
        subject: Annotated[CurrentSubject, Depends(require_subject)],
    ) -> CurrentSubject:
        if subject.subject_scope != "tenant":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "WRONG_SCOPE", "message": "Tenant scope required"},
            )
        if not subject.tenant_id or not subject.membership_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "WRONG_SCOPE", "message": "Tenant context required"},
            )
        for code in permission_codes:
            if code not in subject.permissions:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "PERMISSION_DENIED",
                        "message": f"Missing permission: {code}",
                    },
                )
        return subject

    return dependency


def require_platform_permission(*permission_codes: str):
    def dependency(
        subject: Annotated[CurrentSubject, Depends(require_subject)],
    ) -> CurrentSubject:
        if subject.subject_scope != "platform":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "WRONG_SCOPE", "message": "Platform scope required"},
            )
        for code in permission_codes:
            if code not in subject.permissions:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "PERMISSION_DENIED",
                        "message": f"Missing permission: {code}",
                    },
                )
        return subject

    return dependency


def require_module(*module_codes: str):
    def dependency(
        subject: Annotated[CurrentSubject, Depends(require_subject)],
        db_session: Annotated[Session, Depends(get_db_session)],
    ) -> CurrentSubject:
        if not subject.tenant_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "WRONG_SCOPE", "message": "Tenant context required"},
            )
        enabled = db_session.scalar(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == subject.tenant_id,
                TenantModuleAccess.module_code.in_(module_codes),
                TenantModuleAccess.enabled.is_(True),
            )
        )
        if enabled is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "MODULE_DISABLED",
                    "message": f"Required module not enabled: {', '.join(module_codes)}",
                },
            )
        return subject

    return dependency


def require_client_id(*allowed_client_ids: str):
    def dependency(
        subject: Annotated[CurrentSubject, Depends(require_subject)],
    ) -> CurrentSubject:
        if subject.client_id not in allowed_client_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "WRONG_CLIENT", "message": "Client not allowed"},
            )
        return subject

    return dependency


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token
