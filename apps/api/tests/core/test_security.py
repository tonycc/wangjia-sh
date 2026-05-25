import pytest
from fastapi import HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.security import require_admin_token
from app.db.base import Base
from app.domains.admin.auth import AdminLoginRequest, AdminPrincipal, login_admin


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


def test_require_admin_token_returns_admin_principal_for_session_token(
    db_session,
) -> None:
    settings = Settings(
        admin_local_password="local-admin-password",
        admin_local_username="local-admin",
    )
    session = login_admin(
        db_session,
        settings,
        AdminLoginRequest(username="local-admin", password="local-admin-password"),
    )

    principal = require_admin_token(
        settings=settings,
        db_session=db_session,
        authorization=f"Bearer {session.session_token}",
    )

    assert isinstance(principal, AdminPrincipal)
    assert principal.tenant_id == "system_default"
    assert principal.admin_user_id == "admin-local"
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
            settings=Settings(),
            db_session=db_session,
            authorization=authorization,
        )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED


def test_require_admin_token_rejects_removed_fixed_token_fallback(db_session) -> None:
    with pytest.raises(HTTPException) as exc_info:
        require_admin_token(
            settings=Settings(),
            db_session=db_session,
            authorization="Bearer local-admin-token",
        )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
