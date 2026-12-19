import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.domains.floorplans import router as fp_router
from app.domains.rendering import router as rj_router
from app.integrations.kujiale.factory import LazyKujialeAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter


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


def _real_missing_creds() -> Settings:
    return Settings(kujiale_mode="real", kujiale_app_key=None, kujiale_app_secret=None)


def _unsupported_mode() -> Settings:
    cfg = Settings(kujiale_mode="mock")
    object.__setattr__(cfg, "kujiale_mode", "sandbox")
    return cfg


# ---- floorplans get_kujiale_adapter: eager, maps domain error to HTTP ----


def test_floorplans_adapter_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fp_router, "get_effective_config", lambda db: Settings(kujiale_mode="mock"))

    adapter = fp_router.get_kujiale_adapter(db_session=None)

    assert isinstance(adapter, MockKujialeAdapter)


def test_floorplans_adapter_real_missing_creds_returns_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fp_router, "get_effective_config", lambda db: _real_missing_creds())

    with pytest.raises(HTTPException) as excinfo:
        fp_router.get_kujiale_adapter(db_session=None)

    assert excinfo.value.status_code == 503


def test_floorplans_adapter_unknown_mode_returns_501(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fp_router, "get_effective_config", lambda db: _unsupported_mode())

    with pytest.raises(HTTPException) as excinfo:
        fp_router.get_kujiale_adapter(db_session=None)

    assert excinfo.value.status_code == 501


# ---- rendering get_render_job_service: lazy, misconfig does not explode build ----


def test_render_service_uses_lazy_adapter_without_exploding_on_misconfig(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # real 模式缺密钥:懒构建使依赖组装不抛(list/get/retry 不触 adapter 照常工作)
    monkeypatch.setattr(rj_router, "get_effective_config", lambda db: _real_missing_creds())

    service = rj_router.get_render_job_service(db_session=db_session, settings=Settings())
    assert service.storage is not None  # 小程序效果图地址依赖存储重新签名

    assert isinstance(service.floorplan_service.adapter, LazyKujialeAdapter)
