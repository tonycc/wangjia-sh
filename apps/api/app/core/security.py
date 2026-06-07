from typing import Annotated

from fastapi import Header, HTTPException, status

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


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None

    return token
