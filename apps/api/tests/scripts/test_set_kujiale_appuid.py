from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from scripts.set_kujiale_appuid import (
    KujialeAppuidUpdateError,
    set_kujiale_appuid,
)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _seed_config(db_session: Session) -> None:
    db_session.add(
        db_models.AdminConfig(
            id="kujiale-config",
            tenant_id="system_default",
            key="kujiale",
            value_json={
                "kujiale_mode": "real",
                "kujiale_app_key": "encrypted-key",
                "kujiale_app_secret": "encrypted-secret",
                "unrelated": "preserved",
            },
        )
    )
    db_session.commit()


def test_dry_run_validates_without_writing(db_session: Session) -> None:
    _seed_config(db_session)

    result = set_kujiale_appuid(
        db_session,
        tenant_id="system_default",
        appuid="production-appuid",
        apply=False,
    )

    row = db_session.scalar(select(db_models.AdminConfig))
    assert row is not None
    assert "kujiale_appuid" not in row.value_json
    assert result.applied is False
    assert result.changed is True
    assert result.previous_configured is False


def test_apply_updates_only_appuid_and_preserves_existing_fields(
    db_session: Session,
) -> None:
    _seed_config(db_session)

    result = set_kujiale_appuid(
        db_session,
        tenant_id="system_default",
        appuid=" production-appuid ",
        apply=True,
    )

    row = db_session.scalar(select(db_models.AdminConfig))
    assert row is not None
    assert row.value_json == {
        "kujiale_mode": "real",
        "kujiale_app_key": "encrypted-key",
        "kujiale_app_secret": "encrypted-secret",
        "kujiale_appuid": "production-appuid",
        "unrelated": "preserved",
    }
    assert result.applied is True
    assert result.changed is True


@pytest.mark.parametrize(
    ("value_json", "message"),
    [
        (
            {
                "kujiale_mode": "mock",
                "kujiale_app_key": "key",
                "kujiale_app_secret": "secret",
            },
            "模式不是 real",
        ),
        (
            {"kujiale_mode": "real", "kujiale_app_key": "key"},
            "App Key/Secret 不完整",
        ),
    ],
)
def test_rejects_unsafe_existing_config(
    db_session: Session,
    value_json: dict[str, str],
    message: str,
) -> None:
    db_session.add(
        db_models.AdminConfig(
            id="kujiale-config",
            tenant_id="system_default",
            key="kujiale",
            value_json=value_json,
        )
    )
    db_session.commit()

    with pytest.raises(KujialeAppuidUpdateError, match=message):
        set_kujiale_appuid(
            db_session,
            tenant_id="system_default",
            appuid="production-appuid",
            apply=True,
        )


def test_rejects_missing_config_and_invalid_appuid(db_session: Session) -> None:
    with pytest.raises(KujialeAppuidUpdateError, match="不存在 kujiale 配置"):
        set_kujiale_appuid(
            db_session,
            tenant_id="system_default",
            appuid="production-appuid",
            apply=True,
        )

    _seed_config(db_session)
    with pytest.raises(KujialeAppuidUpdateError, match="不能包含空白字符"):
        set_kujiale_appuid(
            db_session,
            tenant_id="system_default",
            appuid="bad appuid",
            apply=True,
        )
