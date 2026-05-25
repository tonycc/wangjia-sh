from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.domains.admin.auth import (
    AdminPrincipal,
    ensure_admin_has_role,
    resolve_admin_session,
)

SESSION_TOKEN_PREFIX = "wechat-session"


def create_session_token(user_id: str) -> str:
    return f"{SESSION_TOKEN_PREFIX}:{user_id}"


def get_current_user_id(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> str:
    token = _extract_bearer_token(authorization)
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    marker = f"{SESSION_TOKEN_PREFIX}:"
    if token.startswith(marker) and token.removeprefix(marker):
        return token.removeprefix(marker)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)


def require_admin_token(
    settings: Annotated[Settings, Depends(get_settings)],
    db_session: Annotated[Session, Depends(get_db_session)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> AdminPrincipal:
    token = _extract_bearer_token(authorization)
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    principal = resolve_admin_session(db_session, token)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    return principal


def require_admin_roles(*allowed_roles: str):
    def dependency(
        principal: Annotated[AdminPrincipal, Depends(require_admin_token)],
    ) -> AdminPrincipal:
        try:
            ensure_admin_has_role(principal, set(allowed_roles))
        except PermissionError as error:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN) from error
        return principal

    return dependency


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None

    return token
