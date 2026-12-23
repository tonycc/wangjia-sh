from uuid import uuid4

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.privacy import hash_phone, mask_phone
from app.db.models import User
from app.domains.plan_web.schemas import PlanWebUser


class PlanWebAccountService:
    """网站账号；调用方须先验证短信验证码。"""

    def __init__(self, db_session: Session, settings: Settings) -> None:
        self.db_session = db_session
        self.settings = settings

    def phone_hash(self, phone: str) -> str:
        return hash_phone(phone, self.settings.phone_hash_secret)

    def login(self, phone: str) -> User:
        for _ in range(2):
            try:
                user = self._find_or_create(phone)
                self.db_session.commit()
                return user
            except IntegrityError:
                # 同一手机号同时登录或正在小程序中绑定，唯一约束挡下后重新查找即可。
                self.db_session.rollback()
        user = self._find_or_create(phone)
        self.db_session.commit()
        return user

    def _find_or_create(self, phone: str) -> User:
        phone_hash = self.phone_hash(phone)
        user = self.db_session.scalar(select(User).where(User.login_phone_hash == phone_hash))
        if user is not None:
            return user
        # 多个微信号可能绑定过同一手机号，取最近更新的一个。
        user = self.db_session.scalar(
            select(User)
            .where(User.phone_hash == phone_hash, User.login_phone_hash.is_(None))
            .order_by(desc(User.updated_at), User.id)
            .limit(1)
            .with_for_update()
        )
        if user is None:
            user = User(id=str(uuid4()), phone=phone, phone_hash=phone_hash)
            self.db_session.add(user)
        user.login_phone_hash = phone_hash
        self.db_session.flush()
        return user

    def delete_account(self, user_id: str) -> None:
        user = self.db_session.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            return
        if user.openid is None:
            self.db_session.delete(user)
        else:
            # 小程序数据不受影响；版本加 1 后，重新登录也不会恢复其他设备上的旧会话。
            user.login_phone_hash = None
            user.plan_web_session_version += 1
        self.db_session.commit()

    @staticmethod
    def to_public(user: User) -> PlanWebUser:
        same_phone = user.phone is not None and user.phone_hash == user.login_phone_hash
        return PlanWebUser(id=user.id, phone=mask_phone(user.phone) if same_phone else None)
