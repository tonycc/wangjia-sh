import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.identity.jwt_utils import decode_access_token
from app.domains.users.service import UserNotFoundError, UserService


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_wechat_login_creates_user_and_session_token(db_session: Session) -> None:
    service = UserService(db_session=db_session)

    session = service.wechat_login("wechat-openid-001")

    user = db_session.get(db_models.User, session.user_id)
    assert user is not None
    assert user.openid == "wechat-openid-001"
    assert decode_access_token(session.session_token)["sub"] == session.user_id


def test_wechat_login_reuses_existing_user(db_session: Session) -> None:
    service = UserService(db_session=db_session)

    first_session = service.wechat_login("wechat-openid-001")
    second_session = service.wechat_login("wechat-openid-001")
    user_count = db_session.scalar(select(func.count()).select_from(db_models.User))

    assert second_session.user_id == first_session.user_id
    assert user_count == 1


def test_bind_wechat_phone_updates_user_and_returns_current_user(db_session: Session) -> None:
    service = UserService(db_session=db_session)
    session = service.wechat_login("wechat-openid-001")

    user = service.bind_wechat_phone(session.user_id, "13800000000")
    stored = db_session.get(db_models.User, session.user_id)

    assert user.id == session.user_id
    assert user.openid == "wechat-openid-001"
    assert user.phone == "138****0000"
    assert stored is not None
    assert stored.phone == "13800000000"
    assert stored.phone_hash
    assert stored.phone_hash != "13800000000"


def test_list_users_returns_masked_phone(db_session: Session) -> None:
    service = UserService(db_session=db_session)
    session = service.wechat_login("wechat-openid-001")
    service.bind_wechat_phone(session.user_id, "13800000000")

    users = service.list_users()

    assert len(users) == 1
    assert users[0].id == session.user_id
    assert users[0].phone == "138****0000"


def test_bind_wechat_phone_raises_not_found_for_unknown_user(db_session: Session) -> None:
    service = UserService(db_session=db_session)

    with pytest.raises(UserNotFoundError):
        service.bind_wechat_phone("not-found", "13800000000")
