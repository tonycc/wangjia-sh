from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session

DEFAULT_TENANT_ID = "system_default"
DEFAULT_TENANT_NAME = "系统默认租户"


@dataclass(frozen=True, slots=True)
class TenantContext:
    tenant_id: str
    tenant_name: str


class TenantResolutionError(RuntimeError):
    """配置的 C 端目标租户不存在或已停用。"""


class MiniappTenantResolutionError(TenantResolutionError):
    """Configured miniapp target tenant does not exist or is inactive."""


class PlanWebTenantResolutionError(TenantResolutionError):
    """户型编辑网站配置的目标租户不存在或已停用。"""


def get_default_tenant_context() -> TenantContext:
    return TenantContext(
        tenant_id=DEFAULT_TENANT_ID,
        tenant_name=DEFAULT_TENANT_NAME,
    )


def resolve_miniapp_tenant_context(
    db_session: Session | None,
    settings: Settings | None = None,
) -> TenantContext:
    active_settings = settings or get_settings()
    return _resolve_tenant(
        db_session, active_settings.miniapp_tenant_id, "小程序", MiniappTenantResolutionError
    )


def resolve_plan_web_tenant_context(db_session: Session, settings: Settings) -> TenantContext:
    """未单独配置时与小程序共用租户。"""
    return _resolve_tenant(
        db_session,
        settings.plan_web_tenant_id or settings.miniapp_tenant_id,
        "户型编辑网站",
        PlanWebTenantResolutionError,
    )


def _resolve_tenant(
    db_session: Session | None,
    configured: str | None,
    label: str,
    error_type: type[TenantResolutionError],
) -> TenantContext:
    configured = (configured or "").strip() or DEFAULT_TENANT_ID

    from app.domains.identity.models import Tenant

    if configured == DEFAULT_TENANT_ID:
        if db_session is None or not hasattr(db_session, "scalar"):
            return get_default_tenant_context()
        try:
            tenant = db_session.scalar(
                select(Tenant).where(
                    Tenant.id == DEFAULT_TENANT_ID,
                    Tenant.deleted_at.is_(None),
                )
            )
        except OperationalError:
            return get_default_tenant_context()
        if tenant is None:
            return get_default_tenant_context()
        if tenant.status != "active":
            raise error_type(
                f"{label}目标租户已停用: {configured} (status={tenant.status})"
            )
        return TenantContext(tenant_id=tenant.id, tenant_name=tenant.name)

    if db_session is None or not hasattr(db_session, "scalar"):
        raise error_type(f"无法校验{label}目标租户: {configured}")

    tenant = db_session.scalar(
        select(Tenant).where(
            Tenant.id == configured,
            Tenant.deleted_at.is_(None),
        )
    )
    if tenant is None:
        tenant = db_session.scalar(
            select(Tenant).where(
                Tenant.code == configured,
                Tenant.deleted_at.is_(None),
            )
        )
    if tenant is None:
        raise error_type(f"未找到{label}目标租户: {configured}")
    if tenant.status != "active":
        raise error_type(
            f"{label}目标租户已停用: {configured} (id={tenant.id}, status={tenant.status})"
        )
    return TenantContext(tenant_id=tenant.id, tenant_name=tenant.name)


def get_miniapp_tenant_context(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TenantContext:
    return resolve_miniapp_tenant_context(db_session, settings)
