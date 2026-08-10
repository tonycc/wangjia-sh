from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt

from app.core.config import Settings, get_settings


def encode_access_token(
    *,
    subject_id: str,
    tenant_id: str | None,
    membership_id: str | None,
    session_id: str,
    client_id: str,
    client_type: str,
    subject_scope: str,
    roles: list[str],
    permissions: list[str],
    permission_version: int,
    expires_minutes: int | None = None,
    settings: Settings | None = None,
) -> str:
    if settings is None:
        settings = get_settings()
    if expires_minutes is None:
        expires_minutes = settings.jwt_access_token_expire_minutes
    now = datetime.now(UTC)
    payload = {
        "sub": subject_id,
        "tenant_id": tenant_id,
        "membership_id": membership_id,
        "session_id": session_id,
        "client_id": client_id,
        "client_type": client_type,
        "subject_scope": subject_scope,
        "jti": str(uuid4()),
        "roles": roles,
        "scopes": permissions,
        "permission_version": permission_version,
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(
    token: str, settings: Settings | None = None
) -> dict:
    if settings is None:
        settings = get_settings()
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "iat", "sub", "client_id", "subject_scope"]},
    )
