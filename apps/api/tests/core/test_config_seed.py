from app.core import secret_crypto
from app.core.config_seed import seed_effective_config_from_env
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models


def _session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db.base import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _stored(session, key: str) -> dict:
    row = (
        session.query(db_models.AdminConfig)
        .filter_by(tenant_id=DEFAULT_TENANT_ID, key=key)
        .one_or_none()
    )
    return row.value_json if row else {}


def test_seed_captures_non_default_secret_encrypted(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("AI_INTERIOR_WANXIANG_API_KEY", "sk-real-wx")
    get_settings.cache_clear()
    session = _session()
    seed_effective_config_from_env(session)
    stored = _stored(session, "ai_providers")
    assert "wanxiang_api_key" in stored
    assert secret_crypto.decrypt(stored["wanxiang_api_key"]) == "sk-real-wx"
    get_settings.cache_clear()


def test_seed_skips_default_values() -> None:
    session = _session()
    seed_effective_config_from_env(session)
    # openai_base_url 等于代码默认 → 不写库
    assert "openai_base_url" not in _stored(session, "ai_providers")


def test_seed_is_idempotent_and_preserves_existing(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("AI_INTERIOR_WANXIANG_API_KEY", "sk-real-wx")
    get_settings.cache_clear()
    session = _session()
    seed_effective_config_from_env(session)
    first = _stored(session, "ai_providers")["wanxiang_api_key"]
    seed_effective_config_from_env(session)
    second = _stored(session, "ai_providers")["wanxiang_api_key"]
    assert first == second  # 未重复加密/覆盖
    get_settings.cache_clear()


def test_seed_upgrades_legacy_plaintext_secret(monkeypatch) -> None:
    session = _session()
    session.add(
        db_models.AdminConfig(
            id="legacy",
            tenant_id=DEFAULT_TENANT_ID,
            key="ai_providers",
            value_json={"api_key": "sk-legacy-plain"},
        )
    )
    session.commit()
    seed_effective_config_from_env(session)
    stored = _stored(session, "ai_providers")["api_key"]
    assert stored != "sk-legacy-plain"
    assert secret_crypto.decrypt(stored) == "sk-legacy-plain"
