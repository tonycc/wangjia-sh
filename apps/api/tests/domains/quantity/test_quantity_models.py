from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantitySheet,
)


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys = ON"))
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        yield db


def _sheet(tenant_id: str = "tenant-a", project_code: str = "XM-001") -> QuantitySheet:
    return QuantitySheet(
        id=str(uuid4()), tenant_id=tenant_id, project_code=project_code, name="测试算量单"
    )


def test_project_code_is_unique_within_tenant(session):
    session.add(_sheet())
    session.flush()
    session.add(_sheet())

    with pytest.raises(IntegrityError):
        session.flush()


def test_model_version_and_component_code_are_unique_within_model(session):
    sheet = _sheet()
    session.add(sheet)
    session.flush()
    model = QuantityModelVersion(
        id=str(uuid4()),
        tenant_id=sheet.tenant_id,
        sheet_id=sheet.id,
        version_no=1,
        model_key="su-model-1",
        source_version="v1",
        idempotency_key="idem-model-1",
    )
    session.add(model)
    session.flush()
    session.add(
        QuantityComponent(
            id=str(uuid4()),
            tenant_id=sheet.tenant_id,
            model_version_id=model.id,
            code="wall-001",
            name="主墙",
            component_type="wall",
        )
    )
    session.flush()
    session.add(
        QuantityComponent(
            id=str(uuid4()),
            tenant_id=sheet.tenant_id,
            model_version_id=model.id,
            code="wall-001",
            name="重复墙",
            component_type="wall",
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()


def test_operation_version_belongs_to_its_model_version(session):
    sheet = _sheet()
    session.add(sheet)
    session.flush()
    model = QuantityModelVersion(
        id=str(uuid4()),
        tenant_id=sheet.tenant_id,
        sheet_id=sheet.id,
        version_no=1,
        model_key="su-model-1",
        source_version="v1",
        idempotency_key="idem-model-1",
    )
    session.add(model)
    session.flush()
    operation = QuantityOperationVersion(
        id=str(uuid4()),
        tenant_id=sheet.tenant_id,
        model_version_id=model.id,
        version_no=1,
        status="draft",
    )
    session.add(operation)
    session.flush()

    assert operation.model_version_id == model.id
