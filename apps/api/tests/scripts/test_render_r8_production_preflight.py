from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.identity.models import Tenant
from app.domains.outbox.models import OutboxEvent  # noqa: F401
from scripts.render_r8_production_preflight import collect_preflight


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="production",
        jwt_secret_key="production-jwt-secret",
        phone_hash_secret="production-phone-secret",
        object_storage_backend="s3",
        object_storage_bucket="production-bucket",
        object_storage_access_key_id="storage-key",
        object_storage_secret_access_key="storage-secret",
    )


def _seed_ready_configuration(db_session: Session) -> None:
    db_session.add(
        Tenant(
            id=DEFAULT_TENANT_ID,
            code="system-default",
            name="系统默认租户",
            status="active",
        )
    )
    db_session.add_all(
        [
            db_models.AdminConfig(
                id="rendering-config",
                tenant_id=DEFAULT_TENANT_ID,
                key="rendering",
                value_json={
                    "render_quality_model_name": "quality-model",
                    "render_quality_q2_mode": "shadow",
                    "render_quality_q3_mode": "shadow",
                    "render_recovery_mode": "off",
                    "render_style_reference_mode": "required",
                },
            ),
            db_models.AdminConfig(
                id="kujiale-config",
                tenant_id=DEFAULT_TENANT_ID,
                key="kujiale",
                value_json={
                    "kujiale_mode": "real",
                    "kujiale_app_key": "encrypted-key",
                    "kujiale_app_secret": "encrypted-secret",
                    "kujiale_appuid": "configured-appuid",
                },
            ),
        ]
    )
    db_session.add_all(
        [
            AiModelConfig(
                id="primary-model",
                tenant_id=DEFAULT_TENANT_ID,
                name="primary-model",
                provider_preset="wanxiang",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://provider.example.com",
                model_id="image-model",
                api_key_ciphertext="encrypted",
                parameters_json={"unit_price": {"currency": "CNY", "per_image": 0.1}},
                is_default=True,
                verification_status="passed",
            ),
            AiModelConfig(
                id="quality-model",
                tenant_id=DEFAULT_TENANT_ID,
                name="quality-model",
                provider_preset="custom",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://provider.example.com",
                model_id="quality-vlm",
                api_key_ciphertext="encrypted",
                parameters_json={
                    "unit_price": {
                        "currency": "CNY",
                        "per_input_token": 0.00001,
                    }
                },
                is_default=False,
                verification_status="passed",
            ),
        ]
    )
    style = db_models.StyleTemplate(
        id="style-modern",
        code="modern",
        name="现代",
        description="现代风格",
        enabled=True,
        prompt_config={},
    )
    reference = db_models.StyleReferenceAsset(
        id="style-reference",
        tenant_id=DEFAULT_TENANT_ID,
        style_template_id=style.id,
        room_family="bedroom",
        object_path="style-references/bedroom.png",
        content_hash="a" * 64,
        mime_type="image/png",
        width=1024,
        height=768,
        byte_size=1024,
        revision=1,
        status="active",
        quality_status="approved",
        license_status="approved",
    )
    db_session.add_all([style, reference])
    db_session.commit()


def test_ready_report_contains_only_safe_operational_summary(
    db_session: Session,
) -> None:
    _seed_ready_configuration(db_session)

    report = collect_preflight(
        db_session,
        _settings(),
        tenant_id=DEFAULT_TENANT_ID,
    )

    assert report["status"] == "READY"
    assert report["blockers"] == []
    assert report["rendering"] == {
        "q2_mode": "shadow",
        "q3_mode": "shadow",
        "recovery_mode": "off",
        "style_reference_mode": "required",
    }
    assert report["primary_model"]["unit_price"] == {
        "currency": "CNY",
        "per_image": 0.1,
    }
    assert report["quality_model"]["unit_price_configured"] is True
    assert report["approved_style_reference_counts"] == {"bedroom": 1}
    serialized = str(report)
    assert "encrypted-key" not in serialized
    assert "encrypted-secret" not in serialized
    assert "configured-appuid" not in serialized
    assert "storage-secret" not in serialized


def test_blocks_unsafe_modes_and_missing_paid_inputs(db_session: Session) -> None:
    report = collect_preflight(
        db_session,
        _settings(),
        tenant_id=DEFAULT_TENANT_ID,
    )

    assert report["status"] == "BLOCKED"
    assert "q3_is_shadow" not in report["blockers"]
    assert "recovery_is_off" not in report["blockers"]
    assert "kujiale_is_real" in report["blockers"]
    assert "primary_model_verified" in report["blockers"]
    assert "quality_model_verified" in report["blockers"]
    assert "approved_style_reference_present" in report["blockers"]
