"""Q3 quality-model snapshot tests (Stage B2 / Task B2.3)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core import secret_crypto
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import (
    Q3_SEMANTIC_POLICY_V1,
    Q3_SEMANTIC_POLICY_V2,
    Q3_SEMANTIC_POLICY_V3,
    Q3_SEMANTIC_POLICY_VERSION,
    QUALITY_VLM_CONFIG_V1,
    QUALITY_VLM_DISABLED,
    QUALITY_VLM_READY,
    QUALITY_VLM_UNAVAILABLE,
    QualityVlmConfigError,
    build_quality_vlm_config_snapshot,
    quality_vlm_capabilities_from_params,
    quality_vlm_response_invalid_retry_budget,
    resolve_frozen_quality_vlm_model,
)

TENANT = "tenant-q3"
CAPABILITIES = {
    "supports_multi_image": True,
    "supports_structured_json": True,
    "max_images": 4,
    "max_pixels_per_image": 1048576,
    "region": "cn-beijing",
}


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _model(
    db_session: Session,
    *,
    model_id: str = "quality-model-001",
    tenant_id: str = TENANT,
    name: str = "quality-vlm",
    verification_status: str = "passed",
    parameters: dict | None = None,
) -> AiModelConfig:
    entity = AiModelConfig(
        id=model_id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="ali",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://api.example.com/v1",
        model_id="qwen-vl-max",
        api_key_ciphertext=secret_crypto.encrypt("quality-model-secret"),
        parameters_json={"quality_vlm": CAPABILITIES} if parameters is None else parameters,
        is_default=False,
        verification_status=verification_status,
    )
    db_session.add(entity)
    db_session.commit()
    return entity


def test_capabilities_require_multi_image_json_limits_and_region() -> None:
    capabilities = quality_vlm_capabilities_from_params({"quality_vlm": CAPABILITIES})
    assert capabilities.to_dict() == CAPABILITIES

    with pytest.raises(QualityVlmConfigError) as captured:
        quality_vlm_capabilities_from_params(
            {"quality_vlm": {**CAPABILITIES, "max_images": 3}}
        )
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_CAPABILITY


def test_empty_quality_model_name_freezes_disabled_without_blocking() -> None:
    snapshot = build_quality_vlm_config_snapshot(
        db_session=object(),  # type: ignore[arg-type]
        tenant_id=TENANT,
        quality_model_name="",
    )

    assert snapshot == {
        "config_version": QUALITY_VLM_CONFIG_V1,
        "policy_version": Q3_SEMANTIC_POLICY_VERSION,
        "status": QUALITY_VLM_DISABLED,
    }


def test_q3_policy_versions_preserve_retry_budget_compatibility() -> None:
    assert quality_vlm_response_invalid_retry_budget(
        {"policy_version": Q3_SEMANTIC_POLICY_V1}
    ) == 0
    assert quality_vlm_response_invalid_retry_budget(
        {"policy_version": Q3_SEMANTIC_POLICY_V2}
    ) == 1
    assert quality_vlm_response_invalid_retry_budget(
        {"policy_version": Q3_SEMANTIC_POLICY_V3}
    ) == 1
    assert quality_vlm_response_invalid_retry_budget(
        {"policy_version": Q3_SEMANTIC_POLICY_VERSION}
    ) == 1


@pytest.mark.parametrize(
    ("name", "setup", "expected_code"),
    [
        ("missing", lambda db: None, error_codes.QUALITY_VLM_CONFIG_MISSING),
        (
            "unverified",
            lambda db: _model(db, name="unverified", verification_status="unverified"),
            error_codes.QUALITY_VLM_CONFIG_UNVERIFIED,
        ),
        (
            "bad-capability",
            lambda db: _model(
                db,
                name="bad-capability",
                parameters={"quality_vlm": {**CAPABILITIES, "supports_multi_image": False}},
            ),
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
        ),
    ],
)
def test_invalid_quality_model_freezes_unavailable_reason(
    db_session: Session,
    name: str,
    setup: object,
    expected_code: str,
) -> None:
    setup(db_session)  # type: ignore[operator]
    snapshot = build_quality_vlm_config_snapshot(db_session, TENANT, name)

    assert snapshot["status"] == QUALITY_VLM_UNAVAILABLE
    assert snapshot["error_code"] == expected_code
    assert snapshot["config_version"] == QUALITY_VLM_CONFIG_V1


def test_ready_snapshot_is_non_secret_and_resolves_same_tenant_model(db_session: Session) -> None:
    entity = _model(db_session)
    snapshot = build_quality_vlm_config_snapshot(db_session, TENANT, "quality-vlm")

    assert snapshot["status"] == QUALITY_VLM_READY
    assert snapshot["model"]["config_id"] == entity.id
    assert snapshot["capabilities"] == CAPABILITIES
    assert "quality-model-secret" not in str(snapshot)
    assert resolve_frozen_quality_vlm_model(db_session, TENANT, snapshot) is entity


def test_resolver_rejects_deleted_cross_tenant_and_drifted_models(db_session: Session) -> None:
    entity = _model(db_session)
    snapshot = build_quality_vlm_config_snapshot(db_session, TENANT, "quality-vlm")

    db_session.delete(entity)
    db_session.commit()
    with pytest.raises(QualityVlmConfigError) as captured:
        resolve_frozen_quality_vlm_model(db_session, TENANT, snapshot)
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_DELETED

    entity = _model(db_session, model_id="quality-model-002")
    snapshot = build_quality_vlm_config_snapshot(db_session, TENANT, "quality-vlm")
    entity.model_id = "qwen-vl-next"
    db_session.commit()
    with pytest.raises(QualityVlmConfigError) as captured:
        resolve_frozen_quality_vlm_model(db_session, TENANT, snapshot)
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_DRIFT

    with pytest.raises(QualityVlmConfigError) as captured:
        resolve_frozen_quality_vlm_model(db_session, "other-tenant", snapshot)
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_DELETED


def test_resolver_rejects_polluted_ready_snapshot(db_session: Session) -> None:
    _model(db_session)
    snapshot = build_quality_vlm_config_snapshot(db_session, TENANT, "quality-vlm")
    snapshot["capabilities"] = {"supports_multi_image": True}

    with pytest.raises(QualityVlmConfigError) as captured:
        resolve_frozen_quality_vlm_model(db_session, TENANT, snapshot)
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID
