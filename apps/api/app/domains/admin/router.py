from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import require_admin_roles, require_admin_token
from app.db.session import get_db_session
from app.domains.admin.audit import AdminAuditService
from app.domains.admin.auth import (
    AdminLoginRequest,
    AdminLoginResponse,
    AdminPrincipal,
    CurrentAdmin,
    InvalidAdminCredentialsError,
    current_admin_from_principal,
    login_admin,
)
from app.domains.admin.config_schemas import (
    AdminFeatureFlagsConfig,
    AdminQuotaConfig,
    AdminRenderingConfig,
    UpdateAdminFeatureFlagsConfigRequest,
    UpdateAdminQuotaConfigRequest,
    UpdateAdminRenderingConfigRequest,
)
from app.domains.admin.config_service import (
    CONFIG_KEY_FEATURE_FLAGS,
    CONFIG_KEY_QUOTA,
    CONFIG_KEY_RENDERING,
    AdminConfigService,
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


@router.get("/api/v1/admin/config/quota", response_model=AdminQuotaConfig)
def get_admin_quota_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> AdminQuotaConfig:
    return AdminConfigService(db_session, settings).get_quota_config()


@router.patch("/api/v1/admin/config/quota", response_model=AdminQuotaConfig)
def update_admin_quota_config(
    request: UpdateAdminQuotaConfigRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> AdminQuotaConfig:
    updated = AdminConfigService(db_session, settings).update_quota_config(
        request,
        _get_config_updated_by_admin_user_id(admin),
    )
    _record_config_audit(db_session, admin, CONFIG_KEY_QUOTA, request.model_dump())
    db_session.commit()
    return updated


@router.get("/api/v1/admin/config/rendering", response_model=AdminRenderingConfig)
def get_admin_rendering_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> AdminRenderingConfig:
    return AdminConfigService(db_session, settings).get_rendering_config()


@router.patch("/api/v1/admin/config/rendering", response_model=AdminRenderingConfig)
def update_admin_rendering_config(
    request: UpdateAdminRenderingConfigRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> AdminRenderingConfig:
    updated = AdminConfigService(db_session, settings).update_rendering_config(
        request,
        _get_config_updated_by_admin_user_id(admin),
    )
    _record_config_audit(
        db_session,
        admin,
        CONFIG_KEY_RENDERING,
        request.model_dump(exclude_none=True),
    )
    db_session.commit()
    return updated


@router.get("/api/v1/admin/config/feature-flags", response_model=AdminFeatureFlagsConfig)
def get_admin_feature_flags_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> AdminFeatureFlagsConfig:
    return AdminConfigService(db_session, settings).get_feature_flags_config()


@router.patch("/api/v1/admin/config/feature-flags", response_model=AdminFeatureFlagsConfig)
def update_admin_feature_flags_config(
    request: UpdateAdminFeatureFlagsConfigRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> AdminFeatureFlagsConfig:
    updated = AdminConfigService(db_session, settings).update_feature_flags_config(
        request,
        _get_config_updated_by_admin_user_id(admin),
    )
    _record_config_audit(
        db_session,
        admin,
        CONFIG_KEY_FEATURE_FLAGS,
        request.model_dump(exclude_none=True),
    )
    db_session.commit()
    return updated


def _record_config_audit(
    db_session: Session,
    admin: AdminPrincipal,
    key: str,
    fields: dict,
) -> None:
    AdminAuditService(db_session).record_event(
        admin_user_id=admin.admin_user_id,
        tenant_id=admin.tenant_id,
        action="admin_config.update",
        target_type="admin_config",
        target_id=key,
        metadata={"fields": fields},
        allow_missing_admin_user=admin.is_token_fallback,
    )


def _get_config_updated_by_admin_user_id(admin: AdminPrincipal) -> str | None:
    if admin.is_token_fallback:
        return None
    return admin.admin_user_id
