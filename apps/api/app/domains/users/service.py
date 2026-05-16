from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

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
            session_token=f"mock-session:{user.id}",
            phone_bound=user.phone is not None,
        )

    def wechat_login(self, openid: str) -> AuthSession:
        user = self._get_or_create_by_openid(openid)
        return AuthSession(
            user_id=user.id,
            session_token=f"wechat-session:{user.id}",
            phone_bound=user.phone is not None,
        )

    def bind_wechat_phone(self, user_id: str, phone: str) -> CurrentUser:
        return self.bind_phone(user_id, phone)

    def bind_phone(self, user_id: str, phone: str) -> CurrentUser:
        user = self.get_user(user_id)
        user.phone = phone
        self.db_session.commit()
        self.db_session.refresh(user)
        return self._to_current_user(user)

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
        return CurrentUser(id=user.id, openid=user.openid, phone=user.phone)
