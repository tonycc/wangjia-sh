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
        assert first["sheet_id"] == second["sheet_id"]
        assert first["model_version_id"] == second["model_version_id"]
        assert first["deduplicated"] is False
        assert second["deduplicated"] is True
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


def test_ingestion_persists_parent_code_strategy_and_confidence():
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys = ON"))
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    payload = SuQuantityPayload.model_validate(
        {
            "protocol_version": 2,
            "idempotency_key": "idem-tree-1",
            "project": {"code": "XM-TREE", "name": "层级测试"},
            "model_key": "model-tree",
            "source_version": "v1",
            "components": [
                # 子组件在前，验证解析不依赖顺序
                {
                    "code": "door-1",
                    "parent_code": "cabinet-root",
                    "name": "柜门",
                    "component_type": "door",
                    "strategy": "face_area",
                    "confidence": "0.9250",
                },
                {
                    "code": "cabinet-root",
                    "name": "主橱柜",
                    "component_type": "cabinet",
                    "strategy": "rule_v2",
                    "confidence": 1,
                },
            ],
        }
    )
    with Session() as db:
        result = QuantityService(db).ingest("tenant-a", payload)
        assert result["deduplicated"] is False
        rows = {
            comp.code: comp
            for comp in db.scalars(
                select(QuantityComponent).where(
                    QuantityComponent.model_version_id == result["model_version_id"]
                )
            ).all()
        }
        assert rows["cabinet-root"].parent_id is None
        assert rows["door-1"].parent_id == rows["cabinet-root"].id
        assert rows["door-1"].strategy == "face_area"
        assert float(rows["door-1"].confidence) == pytest.approx(0.925)
        assert rows["cabinet-root"].strategy == "rule_v2"
        assert float(rows["cabinet-root"].confidence) == pytest.approx(1.0)


def test_payload_validates_codes_parent_references_confidence_and_limits():
    base = {
        "protocol_version": 2,
        "idempotency_key": "idem-v",
        "project": {"code": "XM-001", "name": "样板房"},
        "model_key": "model-1",
        "source_version": "v1",
    }

    with pytest.raises(ValidationError, match="control characters"):
        SuQuantityPayload.model_validate({**base, "model_key": "bad\nkey", "components": []})

    with pytest.raises(ValidationError, match="leading/trailing whitespace"):
        SuQuantityPayload.model_validate(
            {**base, "project": {"code": " XM-001 ", "name": "样板房"}, "components": []}
        )

    with pytest.raises(ValidationError):
        SuQuantityPayload.model_validate({**base, "idempotency_key": "x" * 129, "components": []})

    with pytest.raises(ValidationError, match="duplicate face code"):
        SuQuantityPayload.model_validate(
            {
                **base,
                "components": [
                    {
                        "code": "c1",
                        "name": "A",
                        "component_type": "wall",
                        "faces": [{"code": "f-dup", "area_m2": 1}],
                    },
                    {
                        "code": "c2",
                        "name": "B",
                        "component_type": "wall",
                        "faces": [{"code": "f-dup", "area_m2": 2}],
                    },
                ],
            }
        )

    with pytest.raises(ValidationError, match="duplicate part code"):
        SuQuantityPayload.model_validate(
            {
                **base,
                "components": [
                    {
                        "code": "c1",
                        "name": "A",
                        "component_type": "wall",
                        "parts": [{"code": "p-dup", "name": "板", "quantity": 1, "unit": "块"}],
                    },
                    {
                        "code": "c2",
                        "name": "B",
                        "component_type": "wall",
                        "parts": [{"code": "p-dup", "name": "板", "quantity": 2, "unit": "块"}],
                    },
                ],
            }
        )

    with pytest.raises(ValidationError, match="unknown parent_code"):
        SuQuantityPayload.model_validate(
            {
                **base,
                "components": [
                    {
                        "code": "c1",
                        "parent_code": "missing",
                        "name": "A",
                        "component_type": "wall",
                    }
                ],
            }
        )

    with pytest.raises(ValidationError, match="circular parent_code"):
        SuQuantityPayload.model_validate(
            {
                **base,
                "components": [
                    {"code": "a", "parent_code": "b", "name": "A", "component_type": "wall"},
                    {"code": "b", "parent_code": "a", "name": "B", "component_type": "wall"},
                ],
            }
        )

    with pytest.raises(ValidationError):
        SuQuantityPayload.model_validate(
            {
                **base,
                "components": [
                    {
                        "code": "c1",
                        "name": "A",
                        "component_type": "wall",
                        "confidence": 1.5,
                    }
                ],
            }
        )
