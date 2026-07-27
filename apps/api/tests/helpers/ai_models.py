from uuid import uuid4

from sqlalchemy.orm import Session

from app.core import secret_crypto
from app.core.tenancy import DEFAULT_TENANT_ID
from app.domains.ai_models.models import AiModelConfig


def seed_default_ai_model(
    db_session: Session,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    model_id: str | None = None,
    provider_preset: str = "wanxiang",
    protocol: str = "ali_multimodal",
    endpoint_mode: str = "base_url",
    endpoint: str = "https://api.example.com/v1",
    remote_model_id: str = "wan2.7-image-pro",
    parameters: dict[str, str | int] | None = None,
) -> AiModelConfig:
    existing = db_session.query(AiModelConfig).filter(
        AiModelConfig.tenant_id == tenant_id,
        AiModelConfig.is_default.is_(True),
    ).one_or_none()
    if existing is not None:
        return existing

    entity = AiModelConfig(
        id=model_id or f"seed-model-{uuid4()}",
        tenant_id=tenant_id,
        name=f"Default Model {tenant_id}",
        provider_preset=provider_preset,
        protocol=protocol,
        endpoint_mode=endpoint_mode,
        endpoint=endpoint,
        model_id=remote_model_id,
        api_key_ciphertext=secret_crypto.encrypt("test-default-ai-key"),
        parameters_json=parameters or {"quality": "low", "timeout_seconds": 120},
        is_default=True,
        verification_status="passed",
    )
    db_session.add(entity)
    db_session.commit()
    db_session.refresh(entity)
    return entity
