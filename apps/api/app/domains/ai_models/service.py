import logging
from typing import Never
from uuid import uuid4

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import secret_crypto
from app.core.outbound_url import validate_public_https_url
from app.domains.ai_models.errors import (
    AiModelDefaultConflictError,
    AiModelNameConflictError,
    AiModelNotFoundError,
    AiModelNotVerifiedError,
)
from app.domains.ai_models.models import AiModelConfig
from app.domains.ai_models.schemas import (
    AiModelCreate,
    AiModelResponse,
    AiModelUpdate,
)

CONNECTION_FIELDS = {
    "protocol",
    "endpoint_mode",
    "endpoint",
    "model_id",
    "api_key",
    "clear_api_key",
}
NAME_UNIQUE_CONSTRAINT = "uq_ai_model_configs_tenant_name"
DEFAULT_UNIQUE_CONSTRAINT = "uq_ai_model_configs_tenant_default"

logger = logging.getLogger(__name__)


def _reset_verification(entity: AiModelConfig) -> None:
    entity.verification_status = "unverified"
    entity.last_tested_at = None
    entity.last_test_message = None


def _mask_secret(secret: str) -> str:
    if not secret:
        return ""
    return f"****{secret[-4:]}" if len(secret) > 4 else "****"


def _to_response(entity: AiModelConfig) -> AiModelResponse:
    masked = ""
    if entity.api_key_ciphertext:
        try:
            masked = _mask_secret(secret_crypto.decrypt(entity.api_key_ciphertext))
        except InvalidToken:
            logger.warning(
                "AI model API key ciphertext is invalid: model_id=%s",
                entity.id,
            )
            masked = "****"
    return AiModelResponse(
        id=entity.id,
        name=entity.name,
        provider_preset=entity.provider_preset,
        protocol=entity.protocol,
        endpoint_mode=entity.endpoint_mode,
        endpoint=entity.endpoint,
        model_id=entity.model_id,
        parameters=entity.parameters_json,
        api_key_configured=bool(entity.api_key_ciphertext),
        api_key_masked=masked,
        is_default=entity.is_default,
        verification_status=entity.verification_status,
        last_tested_at=entity.last_tested_at,
        last_test_message=entity.last_test_message,
    )


def _integrity_constraint_name(error: IntegrityError) -> str | None:
    diag = getattr(error.orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None)
    if constraint_name:
        return str(constraint_name)

    message = str(error.orig)
    if NAME_UNIQUE_CONSTRAINT in message or (
        "UNIQUE constraint failed: "
        "ai_model_configs.tenant_id, ai_model_configs.name" in message
    ):
        return NAME_UNIQUE_CONSTRAINT
    if DEFAULT_UNIQUE_CONSTRAINT in message or (
        "UNIQUE constraint failed: ai_model_configs.tenant_id" in message
    ):
        return DEFAULT_UNIQUE_CONSTRAINT
    return None


def _raise_integrity_error(
    error: IntegrityError,
    *,
    model_id: str,
    name: str,
) -> Never:
    constraint_name = _integrity_constraint_name(error)
    if constraint_name == NAME_UNIQUE_CONSTRAINT:
        raise AiModelNameConflictError(name) from error
    if constraint_name == DEFAULT_UNIQUE_CONSTRAINT:
        raise AiModelDefaultConflictError(model_id) from error
    raise error


class AiModelService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def list_models(self, *, tenant_id: str) -> list[AiModelResponse]:
        entities = self.db_session.scalars(
            select(AiModelConfig)
            .where(AiModelConfig.tenant_id == tenant_id)
            .order_by(AiModelConfig.created_at, AiModelConfig.id)
        ).all()
        return [_to_response(entity) for entity in entities]

    def get_model(self, *, tenant_id: str, model_id: str) -> AiModelResponse:
        return _to_response(self._get_entity(tenant_id=tenant_id, model_id=model_id))

    def create_model(
        self, *, tenant_id: str, data: AiModelCreate
    ) -> AiModelResponse:
        endpoint = validate_public_https_url(data.endpoint)
        entity = AiModelConfig(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name=data.name,
            provider_preset=data.provider_preset,
            protocol=data.protocol,
            endpoint_mode=data.endpoint_mode,
            endpoint=endpoint,
            model_id=data.model_id,
            api_key_ciphertext=secret_crypto.encrypt(data.api_key),
            parameters_json=data.parameters,
            is_default=False,
            verification_status="unverified",
        )
        self.db_session.add(entity)
        try:
            self.db_session.commit()
        except IntegrityError as error:
            self.db_session.rollback()
            _raise_integrity_error(error, model_id=entity.id, name=data.name)
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.refresh(entity)
        return _to_response(entity)

    def update_model(
        self,
        *,
        tenant_id: str,
        model_id: str,
        data: AiModelUpdate,
    ) -> AiModelResponse:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        conflict_name = changes.get("name", entity.name)

        try:
            connection_changed = False
            if "endpoint" in changes:
                changes["endpoint"] = validate_public_https_url(changes["endpoint"])

            for field in (
                "name",
                "provider_preset",
                "protocol",
                "endpoint_mode",
                "endpoint",
                "model_id",
            ):
                if field not in changes:
                    continue
                value = changes[field]
                if field in CONNECTION_FIELDS and getattr(entity, field) != value:
                    connection_changed = True
                setattr(entity, field, value)

            if "parameters" in changes:
                entity.parameters_json = changes["parameters"]

            if changes.get("clear_api_key"):
                if entity.api_key_ciphertext:
                    connection_changed = True
                entity.api_key_ciphertext = ""
            elif changes.get("api_key"):
                new_api_key = changes["api_key"]
                current_api_key = self._decrypt_secret(entity.api_key_ciphertext)
                if current_api_key != new_api_key:
                    connection_changed = True
                    entity.api_key_ciphertext = secret_crypto.encrypt(new_api_key)

            if connection_changed:
                _reset_verification(entity)
            self.db_session.commit()
        except IntegrityError as error:
            self.db_session.rollback()
            _raise_integrity_error(error, model_id=model_id, name=conflict_name)
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.refresh(entity)
        return _to_response(entity)

    def delete_model(self, *, tenant_id: str, model_id: str) -> None:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        if entity.is_default:
            self.db_session.rollback()
            raise AiModelDefaultConflictError(model_id)
        self.db_session.delete(entity)
        try:
            self.db_session.commit()
        except Exception:
            self.db_session.rollback()
            raise

    def set_default(self, *, tenant_id: str, model_id: str) -> AiModelResponse:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        if entity.verification_status != "passed":
            self.db_session.rollback()
            raise AiModelNotVerifiedError(model_id)

        try:
            current_defaults = self.db_session.scalars(
                select(AiModelConfig).where(
                    AiModelConfig.tenant_id == tenant_id,
                    AiModelConfig.is_default.is_(True),
                    AiModelConfig.id != model_id,
                )
            ).all()
            for current in current_defaults:
                current.is_default = False
            if current_defaults:
                self.db_session.flush()
            entity.is_default = True
            self.db_session.commit()
        except IntegrityError as error:
            self.db_session.rollback()
            _raise_integrity_error(error, model_id=model_id, name=entity.name)
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.refresh(entity)
        return _to_response(entity)

    def get_default_entity(self, *, tenant_id: str) -> AiModelConfig:
        entity = self.db_session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.is_default.is_(True),
            )
        )
        if entity is None:
            raise AiModelNotFoundError("default")
        return entity

    def _get_entity(self, *, tenant_id: str, model_id: str) -> AiModelConfig:
        entity = self.db_session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.id == model_id,
            )
        )
        if entity is None:
            raise AiModelNotFoundError(model_id)
        return entity

    @staticmethod
    def _decrypt_secret(ciphertext: str) -> str:
        if not ciphertext:
            return ""
        return secret_crypto.decrypt(ciphertext)
