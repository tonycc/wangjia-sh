from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.privacy import hash_phone, mask_phone
from app.core.security import create_session_token
from app.db import models as db_models
from app.domains.users.schemas import AuthSession, CurrentUser


class UserNotFoundError(Exception):
    pass


class UserService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def mock_wechat_login(self, openid: str) -> AuthSession:
        user = self._get_or_create_by_openid(openid)
        return AuthSession(
            user_id=user.id,
            session_token=create_session_token(user.id, "mock"),
            phone_bound=self._is_phone_bound(user),
        )

    def wechat_login(self, openid: str) -> AuthSession:
        user = self._get_or_create_by_openid(openid)
        return AuthSession(
            user_id=user.id,
            session_token=create_session_token(user.id, "wechat"),
            phone_bound=self._is_phone_bound(user),
        )

    def bind_wechat_phone(self, user_id: str, phone: str) -> CurrentUser:
        return self.bind_phone(user_id, phone)

    def bind_phone(self, user_id: str, phone: str) -> CurrentUser:
        user = self.get_user(user_id)
        user.phone = phone
        user.phone_hash = hash_phone(phone, get_settings().phone_hash_secret)
        self.db_session.commit()
        self.db_session.refresh(user)
        return self._to_current_user(user)

    def list_admin_users(self) -> list[CurrentUser]:
        users = self.db_session.scalars(
            select(db_models.User).order_by(desc(db_models.User.created_at))
        ).all()
        return [self._to_current_user(user) for user in users]

    def get_user(self, user_id: str) -> db_models.User:
        user = self.db_session.get(db_models.User, user_id)
        if user is None:
            raise UserNotFoundError(user_id)
        return user

    def _get_or_create_by_openid(self, openid: str) -> db_models.User:
        user = self.db_session.scalar(
            select(db_models.User).where(db_models.User.openid == openid)
        )
        if user is None:
            user = db_models.User(id=str(uuid4()), openid=openid)
            self.db_session.add(user)
            self.db_session.commit()
            self.db_session.refresh(user)

        return user

    def _to_current_user(self, user: db_models.User) -> CurrentUser:
        phone = mask_phone(user.phone) if user.phone is not None else None
        return CurrentUser(id=user.id, openid=user.openid, phone=phone)

    def _is_phone_bound(self, user: db_models.User) -> bool:
        return user.phone_hash is not None or user.phone is not None
