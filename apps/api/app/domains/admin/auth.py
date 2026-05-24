import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models

AdminRole = Literal[
    "read-only",
    "customer-service",
    "task-ops",
    "config-admin",
    "super-admin",
]

ADMIN_ROLES: set[str] = {
    "read-only",
    "customer-service",
    "task-ops",
    "config-admin",
    "super-admin",
}
SESSION_TTL_HOURS = 12
PASSWORD_HASH_ITERATIONS = 120_000


class AdminLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=255)


class CurrentAdmin(BaseModel):
    id: str
    tenant_id: str
    username: str
    display_name: str
    role: AdminRole


class AdminLoginResponse(BaseModel):
    admin: CurrentAdmin
    session_token: str


@dataclass(frozen=True)
class AdminPrincipal:
    admin_user_id: str
    tenant_id: str
    username: str
    display_name: str
    role: str
    is_token_fallback: bool = False


class InvalidAdminCredentialsError(Exception):
    pass


def hash_password(password: str, salt: str | None = None) -> str:
    password_salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        password_salt.encode("utf-8"),
        PASSWORD_HASH_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}${password_salt}${digest}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, iterations, salt, expected_digest = password_hash.split("$", 3)
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    try:
        iteration_count = int(iterations)
    except ValueError:
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iteration_count,
    ).hex()
    return hmac.compare_digest(actual, expected_digest)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def seed_local_admin_user(db_session: Session, settings: Settings) -> db_models.AdminUser:
    admin = db_session.scalar(
        select(db_models.AdminUser).where(
            db_models.AdminUser.tenant_id == DEFAULT_TENANT_ID,
            db_models.AdminUser.username == settings.admin_local_username,
        )
    )
    if admin is not None:
        return admin
    if not settings.admin_local_password:
        return admin

    admin = db_models.AdminUser(
        id="admin-local",
        tenant_id=DEFAULT_TENANT_ID,
        username=settings.admin_local_username,
        password_hash=hash_password(settings.admin_local_password),
        display_name=settings.admin_local_display_name,
        role="super-admin",
        active=True,
    )
    db_session.add(admin)
    db_session.commit()
    db_session.refresh(admin)
    return admin


def login_admin(
    db_session: Session,
    settings: Settings,
    request: AdminLoginRequest,
) -> AdminLoginResponse:
    seed_local_admin_user(db_session, settings)
    admin = db_session.scalar(
        select(db_models.AdminUser).where(
            db_models.AdminUser.tenant_id == DEFAULT_TENANT_ID,
            db_models.AdminUser.username == request.username,
            db_models.AdminUser.active.is_(True),
        )
    )
    if admin is None or not verify_password(request.password, admin.password_hash):
        raise InvalidAdminCredentialsError()

    token = f"admin-session:{secrets.token_urlsafe(32)}"
    session = db_models.AdminSession(
        id=str(uuid4()),
        tenant_id=admin.tenant_id,
        admin_user_id=admin.id,
        token_hash=hash_session_token(token),
        expires_at=datetime.now(UTC) + timedelta(hours=SESSION_TTL_HOURS),
    )
    db_session.add(session)
    db_session.commit()
    return AdminLoginResponse(admin=to_current_admin(admin), session_token=token)


def resolve_admin_session(db_session: Session, token: str) -> AdminPrincipal | None:
    session = db_session.scalar(
        select(db_models.AdminSession)
        .where(
            db_models.AdminSession.token_hash == hash_session_token(token),
            db_models.AdminSession.revoked_at.is_(None),
            db_models.AdminSession.expires_at > datetime.now(UTC),
        )
        .options(selectinload(db_models.AdminSession.admin_user))
    )
    if session is None or session.admin_user is None:
        return None
    admin = session.admin_user
    if not admin.active or admin.role not in ADMIN_ROLES:
        return None
    return AdminPrincipal(
        admin_user_id=admin.id,
        tenant_id=admin.tenant_id,
        username=admin.username,
        display_name=admin.display_name,
        role=admin.role,
    )


def principal_from_token_fallback(settings: Settings, token: str) -> AdminPrincipal | None:
    if settings.admin_api_token is None:
        return None
    if not hmac.compare_digest(token, settings.admin_api_token):
        return None
    return AdminPrincipal(
        admin_user_id="local-admin",
        tenant_id=DEFAULT_TENANT_ID,
        username="token-fallback",
        display_name="固定管理端 Token",
        role="super-admin",
        is_token_fallback=True,
    )


def ensure_admin_has_role(principal: AdminPrincipal, allowed_roles: set[str]) -> None:
    if principal.role == "super-admin":
        return
    if principal.role not in allowed_roles:
        raise PermissionError(principal.role)


def to_current_admin(admin: db_models.AdminUser) -> CurrentAdmin:
    return CurrentAdmin(
        id=admin.id,
        tenant_id=admin.tenant_id,
        username=admin.username,
        display_name=admin.display_name,
        role=admin.role,
    )


def current_admin_from_principal(principal: AdminPrincipal) -> CurrentAdmin:
    return CurrentAdmin(
        id=principal.admin_user_id,
        tenant_id=principal.tenant_id,
        username=principal.username,
        display_name=principal.display_name,
        role=principal.role,
    )
