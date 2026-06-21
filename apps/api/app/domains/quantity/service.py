from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.quantity.models import (
    QuantityComponent,
    QuantityFace,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantityPart,
    QuantitySheet,
    QuantitySyncFailure,
)
from app.domains.quantity.su_schemas import SuQuantityPayload


class QuantityService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def ingest(self, tenant_id: str, payload: SuQuantityPayload) -> dict:
        if payload.protocol_version != 2:
            raise ValueError("Unsupported protocol version")
        existing = self.db_session.scalar(
            select(QuantityModelVersion).where(
                QuantityModelVersion.tenant_id == tenant_id,
                QuantityModelVersion.idempotency_key == payload.idempotency_key,
            )
        )
        if existing:
            return {"sheet_id": existing.sheet_id, "model_version_id": existing.id}
        sheet = self.db_session.scalar(
            select(QuantitySheet).where(
                QuantitySheet.tenant_id == tenant_id,
                QuantitySheet.project_code == payload.project.code,
            )
        )
        if sheet is None:
            sheet = QuantitySheet(
                id=str(uuid4()),
                tenant_id=tenant_id,
                project_code=payload.project.code,
                name=payload.project.name,
            )
            self.db_session.add(sheet)
            self.db_session.flush()
        version_no = (
            self.db_session.scalar(
                select(QuantityModelVersion.version_no)
                .where(QuantityModelVersion.sheet_id == sheet.id)
                .order_by(QuantityModelVersion.version_no.desc())
            )
            or 0
        ) + 1
        model = QuantityModelVersion(
            id=str(uuid4()),
            tenant_id=tenant_id,
            sheet_id=sheet.id,
            version_no=version_no,
            model_key=payload.model_key,
            source_version=payload.source_version,
            idempotency_key=payload.idempotency_key,
        )
        self.db_session.add(model)
        self.db_session.flush()
        for component_data in payload.components:
            component = QuantityComponent(
                id=str(uuid4()),
                tenant_id=tenant_id,
                model_version_id=model.id,
                code=component_data.code,
                name=component_data.name,
                component_type=component_data.component_type,
            )
            self.db_session.add(component)
            self.db_session.flush()
            for face_data in component_data.faces:
                self.db_session.add(
                    QuantityFace(
                        id=str(uuid4()),
                        tenant_id=tenant_id,
                        model_version_id=model.id,
                        component_id=component.id,
                        code=face_data.code,
                        material_tag=face_data.material_tag,
                        area_m2=face_data.area_m2,
                    )
                )
            for part_data in component_data.parts:
                self.db_session.add(
                    QuantityPart(
                        id=str(uuid4()),
                        tenant_id=tenant_id,
                        model_version_id=model.id,
                        component_id=component.id,
                        code=part_data.code,
                        name=part_data.name,
                        quantity=part_data.quantity,
                        unit=part_data.unit,
                        material_tag=part_data.material_tag,
                    )
                )
        self.db_session.add(
            QuantityOperationVersion(
                id=str(uuid4()),
                tenant_id=tenant_id,
                model_version_id=model.id,
                version_no=1,
                status="draft",
            )
        )
        self.db_session.flush()
        return {"sheet_id": sheet.id, "model_version_id": model.id}

    def record_transient_failure(
        self, tenant_id: str, payload: dict, message: str
    ) -> QuantitySyncFailure:
        failure = QuantitySyncFailure(
            id=str(uuid4()),
            tenant_id=tenant_id,
            project_code=payload["project"]["code"],
            error_code="TRANSIENT_SYNC_FAILURE",
            error_message=message,
            retriable=True,
            payload_json=payload,
        )
        self.db_session.add(failure)
        return failure
