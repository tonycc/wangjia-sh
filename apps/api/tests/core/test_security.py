import pytest
from fastapi import HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.security import require_admin_token
from app.db.base import Base
from app.domains.admin.auth import AdminPrincipal


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with session_factory() as session:
        yield session


def test_require_admin_token_returns_admin_principal_for_configured_fallback(
    db_session,
) -> None:
    principal = require_admin_token(
        settings=Settings(admin_api_token="test-admin-token"),
        db_session=db_session,
        authorization="Bearer test-admin-token",
    )

    assert isinstance(principal, AdminPrincipal)
    assert principal.tenant_id == "system_default"
    assert principal.admin_user_id == "local-admin"
    assert principal.role == "super-admin"


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "Bearer wrong-token",
        "Basic test-admin-token",
        "Bearer",
    ],
)
def test_require_admin_token_rejects_missing_or_invalid_token(
    authorization: str | None,
    db_session,
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        require_admin_token(
            settings=Settings(admin_api_token="test-admin-token"),
            db_session=db_session,
            authorization=authorization,
        )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


def test_require_admin_token_rejects_fallback_when_config_is_absent(db_session) -> None:
    with pytest.raises(HTTPException) as exc_info:
        require_admin_token(
            settings=Settings(admin_api_token=None),
            db_session=db_session,
            authorization="Bearer local-admin-token",
        )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
