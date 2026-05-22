import pytest
from fastapi import HTTPException, status

from app.core.config import Settings
from app.core.security import require_admin_token
from app.core.tenancy import TenantContext, get_default_tenant_context


def test_require_admin_token_returns_default_tenant_context() -> None:
    context = require_admin_token(
        settings=Settings(admin_api_token="test-admin-token"),
        authorization="Bearer test-admin-token",
    )

    assert context == get_default_tenant_context()
    assert isinstance(context, TenantContext)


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
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        require_admin_token(
            settings=Settings(admin_api_token="test-admin-token"),
            authorization=authorization,
        )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
