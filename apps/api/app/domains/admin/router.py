from collections.abc import Iterable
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
    AdminAiProviderConfig,
    AdminFeatureFlagsConfig,
    AdminKujialeConfig,
    AdminQuotaConfig,
    AdminRenderingConfig,
    ProviderConnectionTestResult,
    UpdateAdminAiProviderConfigRequest,
    UpdateAdminFeatureFlagsConfigRequest,
    UpdateAdminKujialeConfigRequest,
    UpdateAdminQuotaConfigRequest,
    UpdateAdminRenderingConfigRequest,
)
from app.domains.admin.config_service import (
    CONFIG_KEY_AI_PROVIDERS,
    CONFIG_KEY_FEATURE_FLAGS,
    CONFIG_KEY_KUJIALE,
    CONFIG_KEY_QUOTA,
    CONFIG_KEY_RENDERING,
    AdminConfigService,
    ProductionLocalOnlyConfigError,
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
    try:
        updated = AdminConfigService(db_session, settings).update_rendering_config(
            request,
            _get_config_updated_by_admin_user_id(admin),
        )
    except ProductionLocalOnlyConfigError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error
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


@router.get("/api/v1/admin/config/ai-providers", response_model=AdminAiProviderConfig)
def get_admin_ai_provider_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> AdminAiProviderConfig:
    return AdminConfigService(db_session, settings).get_ai_provider_config()


@router.patch("/api/v1/admin/config/ai-providers", response_model=AdminAiProviderConfig)
def update_admin_ai_provider_config(
    request: UpdateAdminAiProviderConfigRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> AdminAiProviderConfig:
    service = AdminConfigService(db_session, settings)
    try:
        updated = service.update_ai_provider_config(
            request,
            _get_config_updated_by_admin_user_id(admin),
        )
    except ProductionLocalOnlyConfigError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error
    _record_provider_config_update_audit(
        db_session,
        admin,
        CONFIG_KEY_AI_PROVIDERS,
        request.model_dump(exclude_none=True),
        mode=updated.ai_renderer_mode,
        secret_field_map={"api_key": "api_key_configured"},
        secret_status={"api_key_configured": updated.api_key_configured},
    )
    db_session.commit()
    return updated


@router.post(
    "/api/v1/admin/config/ai-providers/test",
    response_model=ProviderConnectionTestResult,
)
def test_admin_ai_provider_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> ProviderConnectionTestResult:
    service = AdminConfigService(db_session, settings)
    result = service.test_ai_provider_connection()
    current = service.get_ai_provider_config()
    _record_provider_config_test_audit(
        db_session,
        admin,
        CONFIG_KEY_AI_PROVIDERS,
        mode=current.ai_renderer_mode,
        secret_status={"api_key_configured": current.api_key_configured},
        result=result,
    )
    db_session.commit()
    return result


@router.get("/api/v1/admin/config/kujiale", response_model=AdminKujialeConfig)
def get_admin_kujiale_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _admin: Annotated[AdminPrincipal, Depends(require_admin_token)] = None,
) -> AdminKujialeConfig:
    return AdminConfigService(db_session, settings).get_kujiale_config()


@router.patch("/api/v1/admin/config/kujiale", response_model=AdminKujialeConfig)
def update_admin_kujiale_config(
    request: UpdateAdminKujialeConfigRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> AdminKujialeConfig:
    service = AdminConfigService(db_session, settings)
    try:
        updated = service.update_kujiale_config(
            request,
            _get_config_updated_by_admin_user_id(admin),
        )
    except ProductionLocalOnlyConfigError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error
    _record_provider_config_update_audit(
        db_session,
        admin,
        CONFIG_KEY_KUJIALE,
        request.model_dump(exclude_none=True),
        mode=updated.kujiale_mode,
        secret_field_map={
            "app_key": "app_key_configured",
            "app_secret": "app_secret_configured",
        },
        secret_status={
            "app_key_configured": updated.app_key_configured,
            "app_secret_configured": updated.app_secret_configured,
        },
    )
    db_session.commit()
    return updated


@router.post(
    "/api/v1/admin/config/kujiale/test",
    response_model=ProviderConnectionTestResult,
)
def test_admin_kujiale_config(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> ProviderConnectionTestResult:
    service = AdminConfigService(db_session, settings)
    result = service.test_kujiale_connection()
    current = service.get_kujiale_config()
    _record_provider_config_test_audit(
        db_session,
        admin,
        CONFIG_KEY_KUJIALE,
        mode=current.kujiale_mode,
        secret_status={
            "app_key_configured": current.app_key_configured,
            "app_secret_configured": current.app_secret_configured,
        },
        result=result,
    )
    db_session.commit()
    return result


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


def _record_provider_config_update_audit(
    db_session: Session,
    admin: AdminPrincipal,
    key: str,
    request_fields: dict,
    *,
    mode: str,
    secret_field_map: dict[str, str],
    secret_status: dict[str, bool],
) -> None:
    AdminAuditService(db_session).record_event(
        admin_user_id=admin.admin_user_id,
        tenant_id=admin.tenant_id,
        action="provider_config.update",
        target_type="provider_config",
        target_id=key,
        metadata={
            "mode": mode,
            "changed_fields": _sanitize_provider_changed_fields(
                request_fields.keys(),
                secret_field_map,
            ),
            **secret_status,
        },
        allow_missing_admin_user=admin.is_token_fallback,
    )


def _record_provider_config_test_audit(
    db_session: Session,
    admin: AdminPrincipal,
    key: str,
    *,
    mode: str,
    secret_status: dict[str, bool],
    result: ProviderConnectionTestResult,
) -> None:
    AdminAuditService(db_session).record_event(
        admin_user_id=admin.admin_user_id,
        tenant_id=admin.tenant_id,
        action="provider_config.test",
        target_type="provider_config",
        target_id=key,
        metadata={
            "mode": mode,
            **secret_status,
            "success": result.success,
            "message": result.message,
        },
        allow_missing_admin_user=admin.is_token_fallback,
    )


def _sanitize_provider_changed_fields(
    fields: Iterable[str],
    secret_field_map: dict[str, str],
) -> list[str]:
    sanitized = []
    for field in fields:
        if field in secret_field_map:
            sanitized.append(secret_field_map[field])
        else:
            sanitized.append(field)
    return sorted(set(sanitized))


def _get_config_updated_by_admin_user_id(admin: AdminPrincipal) -> str | None:
    if admin.is_token_fallback:
        return None
    return admin.admin_user_id
