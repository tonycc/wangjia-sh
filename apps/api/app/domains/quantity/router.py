from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.domains.quantity.models import QuantitySyncFailure
from app.domains.quantity.service import QuantityService
from app.domains.quantity.su_schemas import SuQuantityPayload

router = APIRouter(tags=["quantity"])


def get_quantity_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> QuantityService:
    return QuantityService(db_session)


def require_quantity_ingest_access():
    def dependency(
        subject: Annotated[CurrentSubject, Depends(require_subject)],
        db_session: Annotated[Session, Depends(get_db_session)],
    ) -> CurrentSubject:
        if subject.client_id != "su-plugin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail={"code": "WRONG_CLIENT"}
            )
        if "quantity:ingest" not in subject.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail={"code": "PERMISSION_DENIED"}
            )
        module = db_session.scalar(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == subject.tenant_id,
                TenantModuleAccess.module_code == "supply",
            )
        )
        if module is None or not module.enabled:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail={"code": "MODULE_DISABLED"}
            )
        return subject

    return dependency


@router.post("/api/v1/su/quantities", status_code=status.HTTP_200_OK)
def ingest_quantity(
    payload: SuQuantityPayload,
    subject: Annotated[CurrentSubject, Depends(require_quantity_ingest_access())],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> dict:
    try:
        result = service.ingest(subject.tenant_id, payload)
        db_session.commit()
        return result
    except ValueError as error:
        db_session.rollback()
        db_session.add(
            QuantitySyncFailure(
                id=payload.idempotency_key,
                tenant_id=subject.tenant_id,
                project_code=payload.project.code,
                error_code="INVALID_QUANTITY_PAYLOAD",
                error_message=str(error),
            )
        )
        db_session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_QUANTITY_PAYLOAD", "message": str(error)},
        ) from error


@router.post("/api/v1/su/quantities/failures/{failure_id}/retry")
def retry_quantity_failure(
    failure_id: str,
    subject: Annotated[CurrentSubject, Depends(require_quantity_ingest_access())],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> dict:
    failure = db_session.scalar(
        select(QuantitySyncFailure).where(
            QuantitySyncFailure.id == failure_id,
            QuantitySyncFailure.tenant_id == subject.tenant_id,
        )
    )
    if failure is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"code": "SYNC_FAILURE_NOT_FOUND"}
        )
    if not failure.retriable or not failure.payload_json:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"code": "SYNC_FAILURE_NOT_RETRIABLE"}
        )
    payload = SuQuantityPayload.model_validate(failure.payload_json)
    result = service.ingest(subject.tenant_id, payload)
    failure.retriable = False
    db_session.commit()
    return result
