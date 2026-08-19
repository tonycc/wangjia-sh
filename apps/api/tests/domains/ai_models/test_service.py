import logging
import socket
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import secret_crypto
from app.db.base import Base
from app.domains.ai_models.errors import (
    AiModelCapabilityError,
    AiModelDefaultConflictError,
    AiModelNameConflictError,
    AiModelNotFoundError,
    AiModelNotVerifiedError,
)
from app.domains.ai_models.models import AiModelConfig
from app.domains.ai_models.schemas import AiModelCreate, AiModelUpdate
from app.domains.ai_models.service import AiModelService


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )


def create_payload(
    *,
    name: str = "Primary OpenAI",
    endpoint: str = "https://api.example.com/v1",
    model_id: str = "gpt-image-2",
    api_key: str = "plain-key",
) -> AiModelCreate:
    return AiModelCreate(
        name=name,
        provider_preset="wanxiang",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint=endpoint,
        model_id=model_id,
        api_key=api_key,
        parameters={"quality": "low"},
    )


def add_entity(
    db_session: Session,
    *,
    model_id: str,
    tenant_id: str,
    name: str,
    is_default: bool = False,
    verification_status: str = "unverified",
    protocol: str = "ali_multimodal",
) -> AiModelConfig:
    entity = AiModelConfig(
        id=model_id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="wanxiang",
        protocol=protocol,
        endpoint_mode="base_url",
        endpoint="https://api.example.com/v1",
        model_id="gpt-image-2",
        api_key_ciphertext=secret_crypto.encrypt("stored-key"),
        parameters_json={"quality": "low"},
        is_default=is_default,
        verification_status=verification_status,
    )
    db_session.add(entity)
    db_session.commit()
    return entity


def test_get_edit_capable_returns_default_when_it_supports_edit(
    db_session: Session,
) -> None:
    add_entity(
        db_session, model_id="d", tenant_id="t", name="ali",
        is_default=True, protocol="ali_multimodal",
    )
    picked = AiModelService(db_session).get_edit_capable_entity(tenant_id="t")
    assert picked.id == "d"


def test_get_edit_capable_falls_back_when_default_cannot_edit(
    db_session: Session,
) -> None:
    # 默认协议不支持 edit(本测试用桩协议)→ 彩色预览回退到支持 edit 的百炼
    add_entity(
        db_session, model_id="noedit", tenant_id="t", name="NoEdit",
        is_default=True, protocol="no_edit_protocol",
    )
    add_entity(
        db_session, model_id="ali", tenant_id="t", name="百炼",
        is_default=False, protocol="ali_multimodal",
    )
    picked = AiModelService(db_session).get_edit_capable_entity(tenant_id="t")
    assert picked.id == "ali" and picked.protocol == "ali_multimodal"


def test_create_encrypts_api_key_and_never_returns_plaintext(
    db_session: Session,
) -> None:
    response = AiModelService(db_session).create_model(
        tenant_id="tenant-1", data=create_payload(api_key="plain-key")
    )

    entity = db_session.get(AiModelConfig, response.id)
    assert entity is not None
    assert entity.api_key_ciphertext != "plain-key"
    assert secret_crypto.decrypt(entity.api_key_ciphertext) == "plain-key"
    assert response.api_key_configured is True
    assert response.api_key_masked == "****-key"
    assert not hasattr(response, "api_key")
    assert "plain-key" not in response.model_dump_json()
    assert entity.api_key_ciphertext not in response.model_dump_json()


def test_list_is_scoped_to_tenant(db_session: Session) -> None:
    service = AiModelService(db_session)
    first = service.create_model(tenant_id="tenant-1", data=create_payload(name="One"))
    service.create_model(tenant_id="tenant-2", data=create_payload(name="Two"))

    results = service.list_models(tenant_id="tenant-1")

    assert [item.id for item in results] == [first.id]


def test_update_connection_field_resets_verification(db_session: Session) -> None:
    entity = add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )
    entity.last_tested_at = datetime.now(UTC)
    entity.last_test_message = "ok"
    db_session.commit()

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1",
        model_id="model-1",
        data=AiModelUpdate(model_id="gpt-image-new"),
    )

    assert response.verification_status == "unverified"
    assert response.last_tested_at is None
    assert response.last_test_message is None


def test_clear_api_key_resets_verification(db_session: Session) -> None:
    entity = add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )
    entity.last_tested_at = datetime.now(UTC)
    entity.last_test_message = "ok"
    db_session.commit()

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1",
        model_id="model-1",
        data=AiModelUpdate(clear_api_key=True),
    )

    db_session.refresh(entity)
    assert entity.api_key_ciphertext == ""
    assert response.api_key_configured is False
    assert response.api_key_masked == ""
    assert response.verification_status == "unverified"
    assert response.last_tested_at is None
    assert response.last_test_message is None


def test_set_default_requires_passed_verification(db_session: Session) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
    )

    with pytest.raises(AiModelNotVerifiedError):
        AiModelService(db_session).set_default(
            tenant_id="tenant-1", model_id="model-1"
        )


def test_set_default_switches_models_in_one_tenant_only(db_session: Session) -> None:
    add_entity(
        db_session,
        model_id="tenant-1-old",
        tenant_id="tenant-1",
        name="Old",
        is_default=True,
        verification_status="passed",
    )
    add_entity(
        db_session,
        model_id="tenant-1-new",
        tenant_id="tenant-1",
        name="New",
        verification_status="passed",
    )
    add_entity(
        db_session,
        model_id="tenant-2-default",
        tenant_id="tenant-2",
        name="Other tenant",
        is_default=True,
        verification_status="passed",
    )

    response = AiModelService(db_session).set_default(
        tenant_id="tenant-1", model_id="tenant-1-new"
    )

    assert response.is_default is True
    tenant_1_defaults = db_session.scalars(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == "tenant-1", AiModelConfig.is_default.is_(True)
        )
    ).all()
    assert [entity.id for entity in tenant_1_defaults] == ["tenant-1-new"]
    assert db_session.get(AiModelConfig, "tenant-2-default").is_default is True


def test_delete_rejects_default_model(db_session: Session) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        is_default=True,
        verification_status="passed",
    )

    with pytest.raises(AiModelDefaultConflictError):
        AiModelService(db_session).delete_model(
            tenant_id="tenant-1", model_id="model-1"
        )


@pytest.mark.parametrize("operation", ["get", "update", "delete", "set_default"])
@pytest.mark.parametrize("model_id", ["tenant-2-model", "missing-model"])
def test_entity_operations_reject_cross_tenant_and_missing_ids(
    db_session: Session, operation: str, model_id: str
) -> None:
    add_entity(
        db_session,
        model_id="tenant-2-model",
        tenant_id="tenant-2",
        name="Other",
        verification_status="passed",
    )
    service = AiModelService(db_session)

    with pytest.raises(AiModelNotFoundError) as exc_info:
        if operation == "get":
            service.get_model(tenant_id="tenant-1", model_id=model_id)
        elif operation == "update":
            service.update_model(
                tenant_id="tenant-1",
                model_id=model_id,
                data=AiModelUpdate(name="Renamed"),
            )
        elif operation == "delete":
            service.delete_model(tenant_id="tenant-1", model_id=model_id)
        else:
            service.set_default(tenant_id="tenant-1", model_id=model_id)

    assert exc_info.value.model_id == model_id


def test_create_name_conflict_is_domain_error_and_session_remains_usable(
    db_session: Session,
) -> None:
    service = AiModelService(db_session)
    service.create_model(tenant_id="tenant-1", data=create_payload(name="Duplicate"))

    with pytest.raises(AiModelNameConflictError):
        service.create_model(tenant_id="tenant-1", data=create_payload(name="Duplicate"))

    assert db_session.scalar(select(func.count()).select_from(AiModelConfig)) == 1
    assert service.create_model(
        tenant_id="tenant-1", data=create_payload(name="Still usable")
    ).name == "Still usable"


def test_update_name_conflict_is_domain_error_and_session_remains_usable(
    db_session: Session,
) -> None:
    service = AiModelService(db_session)
    first = service.create_model(tenant_id="tenant-1", data=create_payload(name="One"))
    second = service.create_model(tenant_id="tenant-1", data=create_payload(name="Two"))

    with pytest.raises(AiModelNameConflictError):
        service.update_model(
            tenant_id="tenant-1",
            model_id=second.id,
            data=AiModelUpdate(name="One"),
        )

    assert service.get_model(tenant_id="tenant-1", model_id=first.id).name == "One"
    assert service.get_model(tenant_id="tenant-1", model_id=second.id).name == "Two"


def test_update_rolls_back_all_changes_when_secret_encryption_fails(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="Original",
        verification_status="passed",
    )
    monkeypatch.setattr(
        secret_crypto,
        "encrypt",
        lambda value: (_ for _ in ()).throw(RuntimeError("encryption failed")),
    )

    with pytest.raises(RuntimeError, match="encryption failed"):
        AiModelService(db_session).update_model(
            tenant_id="tenant-1",
            model_id="model-1",
            data=AiModelUpdate(name="Dirty change", api_key="new-secret"),
        )

    entity = db_session.scalar(
        select(AiModelConfig).where(AiModelConfig.id == "model-1")
    )
    assert entity is not None
    assert entity.name == "Original"
    assert entity.verification_status == "passed"


def test_get_default_entity_raises_not_found_when_tenant_has_no_default(
    db_session: Session,
) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )

    with pytest.raises(AiModelNotFoundError) as exc_info:
        AiModelService(db_session).get_default_entity(tenant_id="tenant-1")

    assert exc_info.value.model_id == "default"


def test_non_connection_update_preserves_passed_verification(
    db_session: Session,
) -> None:
    entity = add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )
    tested_at = datetime.now(UTC)
    entity.last_tested_at = tested_at
    entity.last_test_message = "ok"
    db_session.commit()

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1",
        model_id="model-1",
        data=AiModelUpdate(name="Renamed", parameters={"quality": "high"}),
    )

    assert response.verification_status == "passed"
    assert response.last_tested_at == tested_at.replace(tzinfo=None)
    assert response.last_test_message == "ok"


def test_update_endpoint_saves_normalized_value(db_session: Session) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1",
        model_id="model-1",
        data=AiModelUpdate(endpoint="  https://api.example.com/v2/  "),
    )

    assert response.endpoint == "https://api.example.com/v2"
    assert db_session.get(AiModelConfig, "model-1").endpoint == response.endpoint


def test_clear_api_key_takes_precedence_over_new_api_key(db_session: Session) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1",
        model_id="model-1",
        data=AiModelUpdate(api_key="replacement-key", clear_api_key=True),
    )

    assert db_session.get(AiModelConfig, "model-1").api_key_ciphertext == ""
    assert response.api_key_configured is False


@pytest.mark.parametrize(
    "data",
    [AiModelUpdate(api_key=""), AiModelUpdate(api_key=None), AiModelUpdate()],
    ids=["empty", "null", "missing"],
)
def test_empty_null_or_missing_api_key_preserves_secret_and_verification(
    db_session: Session, data: AiModelUpdate
) -> None:
    entity = add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )
    original_ciphertext = entity.api_key_ciphertext

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1", model_id="model-1", data=data
    )

    db_session.refresh(entity)
    assert entity.api_key_ciphertext == original_ciphertext
    assert response.verification_status == "passed"


@pytest.mark.parametrize(
    "field",
    [
        "name",
        "provider_preset",
        "protocol",
        "endpoint_mode",
        "endpoint",
        "model_id",
        "parameters",
    ],
)
def test_null_patch_fields_are_treated_as_unchanged(
    db_session: Session, field: str
) -> None:
    entity = add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )
    original = {
        "name": entity.name,
        "provider_preset": entity.provider_preset,
        "protocol": entity.protocol,
        "endpoint_mode": entity.endpoint_mode,
        "endpoint": entity.endpoint,
        "model_id": entity.model_id,
        "parameters": entity.parameters_json,
    }

    response = AiModelService(db_session).update_model(
        tenant_id="tenant-1",
        model_id="model-1",
        data=AiModelUpdate(**{field: None}),
    )

    db_session.refresh(entity)
    assert getattr(response, field) == original[field]
    assert response.verification_status == "passed"
    assert entity.name is not None
    assert entity.endpoint is not None


class _PostgresConstraintError(Exception):
    def __init__(self, constraint_name: str) -> None:
        self.diag = type("Diag", (), {"constraint_name": constraint_name})()
        super().__init__(constraint_name)


def test_set_default_maps_default_constraint_and_rolls_back(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
        verification_status="passed",
    )
    original_commit = db_session.commit
    integrity_error = IntegrityError(
        "UPDATE ai_model_configs",
        {},
        _PostgresConstraintError("uq_ai_model_configs_tenant_default"),
    )
    monkeypatch.setattr(
        db_session,
        "commit",
        lambda: (_ for _ in ()).throw(integrity_error),
    )

    with pytest.raises(AiModelDefaultConflictError) as exc_info:
        AiModelService(db_session).set_default(
            tenant_id="tenant-1", model_id="model-1"
        )

    assert exc_info.value.model_id == "model-1"
    monkeypatch.setattr(db_session, "commit", original_commit)
    assert db_session.scalar(select(func.count()).select_from(AiModelConfig)) == 1
    assert db_session.get(AiModelConfig, "model-1").is_default is False


def test_unknown_integrity_error_is_not_misreported_as_name_conflict(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_commit = db_session.commit
    integrity_error = IntegrityError(
        "INSERT INTO ai_model_configs",
        {},
        _PostgresConstraintError("some_other_constraint"),
    )
    monkeypatch.setattr(
        db_session,
        "commit",
        lambda: (_ for _ in ()).throw(integrity_error),
    )

    with pytest.raises(IntegrityError) as exc_info:
        AiModelService(db_session).create_model(
            tenant_id="tenant-1", data=create_payload()
        )

    assert exc_info.value is integrity_error
    monkeypatch.setattr(db_session, "commit", original_commit)
    assert db_session.scalar(select(func.count()).select_from(AiModelConfig)) == 0


def test_corrupt_ciphertext_logs_model_id_without_secret(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    entity = add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
    )
    entity.api_key_ciphertext = "damaged-ciphertext"
    db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.domains.ai_models.service"):
        response = AiModelService(db_session).get_model(
            tenant_id="tenant-1", model_id="model-1"
        )

    assert response.api_key_masked == "****"
    assert "model-1" in caplog.text
    assert "damaged-ciphertext" not in caplog.text
    assert "stored-key" not in caplog.text


def test_secret_configuration_errors_are_not_silenced(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
    )
    monkeypatch.setattr(
        secret_crypto,
        "decrypt",
        lambda value: (_ for _ in ()).throw(RuntimeError("missing config")),
    )

    with pytest.raises(RuntimeError, match="missing config"):
        AiModelService(db_session).get_model(
            tenant_id="tenant-1", model_id="model-1"
        )


def test_delete_non_default_model_succeeds(db_session: Session) -> None:
    add_entity(
        db_session,
        model_id="model-1",
        tenant_id="tenant-1",
        name="One",
    )

    result = AiModelService(db_session).delete_model(
        tenant_id="tenant-1", model_id="model-1"
    )

    assert result is None
    assert db_session.get(AiModelConfig, "model-1") is None


def test_create_rejects_unsupported_control_map_role(db_session: Session) -> None:
    payload = create_payload().model_copy(
        update={"parameters": {"control_map_role": "instance"}}
    )
    with pytest.raises(AiModelCapabilityError, match="控制图角色"):
        AiModelService(db_session).create_model(tenant_id="tenant-1", data=payload)


@pytest.mark.parametrize("role", ["depth", "normal", "silhouette"])
def test_create_accepts_geometry_control_map_roles(
    db_session: Session, role: str
) -> None:
    payload = create_payload().model_copy(
        update={"name": f"Geometry {role}", "parameters": {"control_map_role": role}}
    )
    result = AiModelService(db_session).create_model(tenant_id="tenant-1", data=payload)
    assert result.parameters["control_map_role"] == role


def test_create_rejects_edit_when_protocol_lacks_support(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.domains.ai_models import service as service_module
    from app.integrations.ai_render.capabilities import ProtocolCapabilities

    monkeypatch.setattr(
        service_module, "get_capabilities",
        lambda protocol: ProtocolCapabilities(
            roles=frozenset({"lineart", "semantic"}), supports_edit=False
        ),
    )
    payload = create_payload().model_copy(update={"parameters": {"render_mode": "edit"}})
    with pytest.raises(AiModelCapabilityError, match="编辑模式"):
        AiModelService(db_session).create_model(tenant_id="tenant-1", data=payload)


def test_create_accepts_edit_when_protocol_supports_it(db_session: Session) -> None:
    # ali_multimodal 能力矩阵支持 edit —— 合法配置通过
    payload = create_payload().model_copy(update={"parameters": {"render_mode": "edit"}})
    result = AiModelService(db_session).create_model(tenant_id="tenant-1", data=payload)
    assert result.parameters["render_mode"] == "edit"


def test_create_rejects_retired_reference_mode(db_session: Session) -> None:
    payload = create_payload().model_copy(
        update={"parameters": {"render_mode": "reference"}}
    )
    with pytest.raises(AiModelCapabilityError, match="仅支持 render_mode=edit"):
        AiModelService(db_session).create_model(tenant_id="tenant-1", data=payload)


def test_update_rejects_unsupported_role(db_session: Session) -> None:
    service = AiModelService(db_session)
    created = service.create_model(tenant_id="tenant-1", data=create_payload())
    with pytest.raises(AiModelCapabilityError, match="控制图角色"):
        service.update_model(
            tenant_id="tenant-1",
            model_id=created.id,
            data=AiModelUpdate(parameters={"control_map_role": "instance"}),
        )


@pytest.mark.parametrize("role", ["depth", "normal", "silhouette"])
def test_update_accepts_geometry_control_map_roles(
    db_session: Session, role: str
) -> None:
    service = AiModelService(db_session)
    created = service.create_model(tenant_id="tenant-1", data=create_payload())
    updated = service.update_model(
        tenant_id="tenant-1",
        model_id=created.id,
        data=AiModelUpdate(parameters={"control_map_role": role}),
    )
    assert updated.parameters["control_map_role"] == role
