from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import require_admin_token
from app.db.session import get_db_session
from app.domains.admin.auth import (
    AdminLoginRequest,
    AdminLoginResponse,
    AdminPrincipal,
    CurrentAdmin,
    InvalidAdminCredentialsError,
    current_admin_from_principal,
    login_admin,
)
from app.domains.admin.dashboard import AdminDashboardService, AdminDashboardSummary

router = APIRouter(tags=["admin"])


@router.post("/api/v1/admin/auth/login", response_model=AdminLoginResponse)
def login_admin_route(
    request: AdminLoginRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AdminLoginResponse:
    try:
        return login_admin(db_session, settings, request)
    except InvalidAdminCredentialsError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED) from error


@router.get("/api/v1/admin/auth/me", response_model=CurrentAdmin)
def get_current_admin_route(
    admin: Annotated[AdminPrincipal, Depends(require_admin_token)],
) -> CurrentAdmin:
    return current_admin_from_principal(admin)


@router.get("/api/v1/admin/dashboard/summary", response_model=AdminDashboardSummary)
def get_admin_dashboard_summary(
    db_session: Annotated[Session, Depends(get_db_session)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> AdminDashboardSummary:
    return AdminDashboardService(db_session).get_summary()
