from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.tenancy import TenantContext, get_default_tenant_context

SessionTokenKind = Literal["mock", "wechat"]

SESSION_TOKEN_PREFIXES: dict[SessionTokenKind, str] = {
    "mock": "mock-session",
    "wechat": "wechat-session",
}


def create_session_token(user_id: str, token_kind: SessionTokenKind) -> str:
    return f"{SESSION_TOKEN_PREFIXES[token_kind]}:{user_id}"


def get_current_user_id(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> str:
    token = _extract_bearer_token(authorization)
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    for prefix in SESSION_TOKEN_PREFIXES.values():
        marker = f"{prefix}:"
        if token.startswith(marker) and token.removeprefix(marker):
            return token.removeprefix(marker)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)


def require_admin_token(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> TenantContext:
    token = _extract_bearer_token(authorization)
    if token is None or token != settings.admin_api_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    return get_default_tenant_context()


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None

    return token
