import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.tenancy import (
    DEFAULT_TENANT_ID,
    DEFAULT_TENANT_NAME,
    MiniappTenantResolutionError,
    TenantContext,
    get_default_tenant_context,
    resolve_miniapp_tenant_context,
)
from app.db.base import Base
from app.domains.identity.models import Tenant


@pytest.fixture
def db_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_default_tenant_constants_are_stable() -> None:
    assert DEFAULT_TENANT_ID == "system_default"
    assert DEFAULT_TENANT_NAME == "系统默认租户"


def test_default_tenant_context_is_stable() -> None:
    context = get_default_tenant_context()

    assert context == TenantContext(
        tenant_id="system_default",
        tenant_name="系统默认租户",
    )


def test_settings_normalizes_blank_miniapp_tenant_id_to_system_default() -> None:
    assert Settings().miniapp_tenant_id == DEFAULT_TENANT_ID
    assert Settings(miniapp_tenant_id="").miniapp_tenant_id == DEFAULT_TENANT_ID
    assert Settings(miniapp_tenant_id="   ").miniapp_tenant_id == DEFAULT_TENANT_ID
    assert Settings(miniapp_tenant_id="  tenant-acme  ").miniapp_tenant_id == "tenant-acme"


def test_resolve_miniapp_tenant_falls_back_when_default_row_missing(db_session: Session) -> None:
    context = resolve_miniapp_tenant_context(db_session, Settings())
    assert context == get_default_tenant_context()


def test_resolve_miniapp_tenant_by_id_and_code(db_session: Session) -> None:
    db_session.add(
        Tenant(
            id="tenant-uuid-001",
            code="acme",
            name="Acme 装饰",
            status="active",
        )
    )
    db_session.commit()

    by_id = resolve_miniapp_tenant_context(
        db_session, Settings(miniapp_tenant_id="tenant-uuid-001")
    )
    by_code = resolve_miniapp_tenant_context(
        db_session, Settings(miniapp_tenant_id="acme")
    )

    assert by_id == TenantContext(tenant_id="tenant-uuid-001", tenant_name="Acme 装饰")
    assert by_code == TenantContext(tenant_id="tenant-uuid-001", tenant_name="Acme 装饰")


def test_resolve_miniapp_tenant_raises_when_missing(db_session: Session) -> None:
    with pytest.raises(MiniappTenantResolutionError, match="未找到小程序目标租户"):
        resolve_miniapp_tenant_context(db_session, Settings(miniapp_tenant_id="missing-tenant"))


def test_resolve_miniapp_tenant_raises_when_inactive(db_session: Session) -> None:
    db_session.add_all(
        [
            Tenant(
                id="tenant-uuid-disabled",
                code="disabled_co",
                name="已停用租户",
                status="disabled",
            ),
            Tenant(
                id=DEFAULT_TENANT_ID,
                code=DEFAULT_TENANT_ID,
                name=DEFAULT_TENANT_NAME,
                status="disabled",
            ),
        ]
    )
    db_session.commit()

    with pytest.raises(MiniappTenantResolutionError, match="已停用"):
        resolve_miniapp_tenant_context(db_session, Settings(miniapp_tenant_id="disabled_co"))

    with pytest.raises(MiniappTenantResolutionError, match="已停用"):
        resolve_miniapp_tenant_context(db_session, Settings(miniapp_tenant_id=DEFAULT_TENANT_ID))
