import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityFace,
    QuantityModelVersion,
    QuantityPart,
    QuantitySyncFailure,
)
from app.domains.quantity.service import QuantityService
from app.domains.quantity.su_schemas import SuQuantityPayload


def test_ingestion_is_idempotent_and_persists_component_tree():
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys = ON"))
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    payload = SuQuantityPayload.model_validate(
        {
            "protocol_version": 2,
            "idempotency_key": "idem-1",
            "project": {"code": "XM-001", "name": "样板房"},
            "model_key": "model-1",
            "source_version": "20260622-1",
            "components": [
                {
                    "code": "cabinet-1",
                    "name": "橱柜",
                    "component_type": "cabinet",
                    "faces": [{"code": "face-1", "material_tag": "wood", "area_m2": 2.5}],
                    "parts": [
                        {
                            "code": "part-1",
                            "name": "地柜",
                            "quantity": 1,
                            "unit": "套",
                            "material_tag": "wood",
                        }
                    ],
                }
            ],
        }
    )
    with Session() as db:
        service = QuantityService(db)
        first = service.ingest("tenant-a", payload)
        second = service.ingest("tenant-a", payload)
        assert first == second
        assert len(db.scalars(select(QuantityModelVersion)).all()) == 1
        assert len(db.scalars(select(QuantityComponent)).all()) == 1
        assert len(db.scalars(select(QuantityFace)).all()) == 1
        assert len(db.scalars(select(QuantityPart)).all()) == 1


def test_payload_rejects_duplicate_component_codes():
    with pytest.raises(ValidationError, match="duplicate component code"):
        SuQuantityPayload.model_validate(
            {
                "protocol_version": 2,
                "idempotency_key": "idem-1",
                "project": {"code": "XM-001", "name": "样板房"},
                "model_key": "model-1",
                "source_version": "20260622-1",
                "components": [
                    {"code": "same", "name": "A", "component_type": "wall"},
                    {"code": "same", "name": "B", "component_type": "wall"},
                ],
            }
        )


def test_transient_failure_keeps_payload_for_retry():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        failure = QuantityService(db).record_transient_failure(
            tenant_id="tenant-a",
            payload={"idempotency_key": "retry-1", "project": {"code": "XM-R"}},
            message="storage unavailable",
        )
        db.flush()
        saved = db.get(QuantitySyncFailure, failure.id)
        assert saved.retriable is True
        assert saved.payload_json["idempotency_key"] == "retry-1"
