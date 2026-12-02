from time import perf_counter
from typing import Annotated
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_any_permission,
    require_module,
    require_permission,
    require_subject,
)
from app.domains.identity.models import IdentityUser, TenantModuleAccess
from app.domains.identity.org_scope import (
    is_project_ops_code_in,
    resolve_company_scope,
    visible_project_codes,
)
from app.domains.quantity.errors import InvalidProjectProductError
from app.domains.quantity.models import QuantityModelVersion, QuantitySyncFailure
from app.domains.quantity.schemas import (
    OperationVersionCreate,
    PartOperationUpdate,
    QuantityComparisonResponse,
    QuantityExportCreate,
    QuantityExportResponse,
    QuantityFaceResponse,
    QuantityOperationVersionResponse,
    QuantityPartResponse,
    QuantitySheetDetailResponse,
    QuantitySheetListItem,
    QuantitySheetListResponse,
    QuantitySyncFailureResponse,
    QuantitySyncRecordListResponse,
    QuantitySyncRecordResponse,
)
from app.domains.quantity.service import QuantityService
from app.domains.quantity.su_schemas import SuQuantityIngestResponse, SuQuantityPayload
from app.workers.quantity_export_tasks import export_quantity

router = APIRouter(
    tags=["quantity"],
    dependencies=[Depends(require_module("project"))],
)


def _redact_comparison_prices(comparison: dict) -> dict:
    def redact_item(item: dict) -> dict:
        return {key: value for key, value in item.items() if key != "unit_price"}

    changed = []
    for item in comparison["changed"]:
        fields = [field for field in item["fields"] if field != "unit_price"]
        if fields:
            changed.append(
                {
                    "key": item["key"],
                    "fields": fields,
                    "before": redact_item(item["before"]),
                    "after": redact_item(item["after"]),
                }
            )
    return {
        "added": [redact_item(item) for item in comparison["added"]],
        "deleted": [redact_item(item) for item in comparison["deleted"]],
        "changed": changed,
    }


def _can_read_quantity_price(subject: CurrentSubject) -> bool:
    """价格字段仅对具备 quantity:price:read 的项目运营角色可见。"""
    if "quantity:price:read" not in subject.permissions:
        return False
    return not subject.roles or is_project_ops_code_in(subject.roles)


def get_quantity_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_subject)],
) -> QuantityService:
    service = QuantityService(db_session)
    service.visible_project_codes = visible_project_codes(
        db_session,
        subject.tenant_id,
        resolve_company_scope(db_session, subject),
    )
    return service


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
                TenantModuleAccess.module_code == "project",
            )
        )
        if module is None or not module.enabled:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail={"code": "MODULE_DISABLED"}
            )
        return subject

    return dependency


def _designer_account_for_subject(db_session: Session, subject: CurrentSubject) -> str:
    user = db_session.get(IdentityUser, subject.identity_user_id)
    if user is None:
        return subject.identity_user_id
    return user.display_name or user.email or user.phone or subject.identity_user_id


@router.post(
    "/api/v1/su/quantities",
    status_code=status.HTTP_200_OK,
    response_model=SuQuantityIngestResponse,
)
def ingest_quantity(
    payload: SuQuantityPayload,
    subject: Annotated[CurrentSubject, Depends(require_quantity_ingest_access())],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> dict:
    started_at = perf_counter()
    designer_account = _designer_account_for_subject(db_session, subject)
    try:
        result = service.ingest(subject.tenant_id, payload, designer_account=designer_account)
        duration_ms = max(0, int((perf_counter() - started_at) * 1000))
        model = db_session.get(QuantityModelVersion, result.get("model_version_id"))
        # 只为新版本写入处理耗时；幂等重放不能覆盖原始同步耗时。
        if model is not None and model.payload_json is not None and model.duration_ms is None:
            model.duration_ms = duration_ms
        db_session.commit()
        return result
    except PermissionError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PROJECT_SCOPE_DENIED", "message": str(error)},
        ) from error
    except InvalidProjectProductError as error:
        duration_ms = max(0, int((perf_counter() - started_at) * 1000))
        db_session.rollback()
        db_session.add(
            QuantitySyncFailure(
                id=str(uuid4()),
                tenant_id=subject.tenant_id,
                project_code=payload.project.code,
                designer_account=designer_account,
                error_code="INVALID_PROJECT_PRODUCT",
                error_message=str(error),
                duration_ms=duration_ms,
                payload_json=payload.model_dump(mode="json"),
            )
        )
        db_session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PROJECT_PRODUCT", "message": str(error)},
        ) from error
    except ValueError as error:
        duration_ms = max(0, int((perf_counter() - started_at) * 1000))
        db_session.rollback()
        db_session.add(
            QuantitySyncFailure(
                id=str(uuid4()),
                tenant_id=subject.tenant_id,
                project_code=payload.project.code,
                designer_account=designer_account,
                error_code="INVALID_QUANTITY_PAYLOAD",
                error_message=str(error),
                duration_ms=duration_ms,
                payload_json=payload.model_dump(mode="json"),
            )
        )
        db_session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_QUANTITY_PAYLOAD", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/su/quantities/failures/{failure_id}/retry",
    response_model=SuQuantityIngestResponse,
)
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
    if (
        service.visible_project_codes is not None
        and failure.project_code not in service.visible_project_codes
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PROJECT_SCOPE_DENIED", "message": "无权向该项目推送算量数据"},
        )
    if not failure.retriable or not failure.payload_json:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"code": "SYNC_FAILURE_NOT_RETRIABLE"}
        )
    payload = SuQuantityPayload.model_validate(failure.payload_json)
    try:
        result = service.ingest(
            subject.tenant_id,
            payload,
            designer_account=failure.designer_account or _designer_account_for_subject(
                db_session, subject
            ),
        )
    except PermissionError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PROJECT_SCOPE_DENIED", "message": str(error)},
        ) from error
    except InvalidProjectProductError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PROJECT_PRODUCT", "message": str(error)},
        ) from error
    except ValueError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_QUANTITY_PAYLOAD", "message": str(error)},
        ) from error
    failure.retriable = False
    db_session.commit()
    return result


@router.get(
    "/api/v1/supply/quantities",
    response_model=QuantitySheetListResponse,
    response_model_exclude_none=True,
)
def list_quantity_sheets(
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:read"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
) -> QuantitySheetListResponse:
    can_read_price = _can_read_quantity_price(subject)
    summaries = service.list_sheet_summaries(subject.tenant_id, can_read_price=can_read_price)
    items = [QuantitySheetListItem(**summary) for summary in summaries]
    return QuantitySheetListResponse(total=len(items), items=items)


@router.get(
    "/api/v1/supply/quantities/sync-records",
    response_model=QuantitySyncRecordListResponse,
    response_model_exclude_none=True,
)
def list_quantity_sync_records(
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("quantity:sync:read", "quantity:read")),
    ],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    keyword: Annotated[str | None, Query()] = None,
    record_status: Annotated[str | None, Query(alias="status")] = None,
) -> QuantitySyncRecordListResponse:
    if record_status not in (None, "success", "failed"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_SYNC_RECORD_STATUS"},
        )
    records = service.list_sync_records(subject.tenant_id, keyword, record_status)
    return QuantitySyncRecordListResponse(
        total=len(records),
        items=[QuantitySyncRecordResponse.model_validate(record) for record in records],
    )


@router.get(
    "/api/v1/supply/quantities/sync-records/{record_id}",
    response_model=QuantitySyncRecordResponse,
    response_model_exclude_none=True,
)
def get_quantity_sync_record(
    record_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("quantity:sync:read", "quantity:read")),
    ],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
) -> QuantitySyncRecordResponse:
    try:
        record = service.get_sync_record(
            subject.tenant_id,
            record_id,
            include_prices=_can_read_quantity_price(subject),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUANTITY_SYNC_RECORD_NOT_FOUND"},
        ) from error
    return QuantitySyncRecordResponse.model_validate(record)


@router.get(
    "/api/v1/supply/quantities/{sheet_id}",
    response_model=QuantitySheetDetailResponse,
    response_model_exclude_none=True,
)
def get_quantity_sheet(
    sheet_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:read"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    operation_version_id: Annotated[str | None, Query()] = None,
) -> QuantitySheetDetailResponse:
    try:
        sheet = service.get_sheet(subject.tenant_id, sheet_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"code": "QUANTITY_SHEET_NOT_FOUND"}
        ) from error
    model_versions = service.get_model_versions(subject.tenant_id, sheet.id)
    operation_versions = service.get_operation_versions(subject.tenant_id, sheet.id)
    if operation_version_id:
        active_operation = next(
            (operation for operation in operation_versions if operation.id == operation_version_id),
            None,
        )
        if active_operation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "QUANTITY_OPERATION_VERSION_NOT_FOUND"},
            )
    else:
        active_operation = operation_versions[0] if operation_versions else None
    active_operation_id = active_operation.id if active_operation else None
    can_read_price = _can_read_quantity_price(subject)
    component_names = (
        service.get_model_component_names(
            subject.tenant_id, active_operation.model_version_id
        )
        if active_operation
        else {}
    )
    component_products = (
        service.get_model_project_product_mappings(
            subject.tenant_id, active_operation.model_version_id,
        )
        if active_operation
        else {}
    )
    parts = []
    for part in (
        service.get_model_parts(subject.tenant_id, active_operation.model_version_id)
        if active_operation
        else []
    ):
        snapshot = (
            service.get_part_snapshot(subject.tenant_id, active_operation_id, part.id)
            if active_operation_id
            else None
        )
        parts.append(
            QuantityPartResponse(
                id=part.id,
                component_id=part.component_id,
                component_name=component_names.get(part.component_id),
                face_id=part.face_id,
                code=part.code,
                name=part.name,
                quantity=snapshot.quantity if snapshot else part.quantity,
                unit=part.unit,
                material_tag=part.material_tag,
                mapped_sku_id=snapshot.sku_id if snapshot else None,
                mapped_sku_name=snapshot.sku_name if snapshot else None,
                **component_products.get(part.component_id, {}),
                notes=snapshot.notes if snapshot else None,
                unit_price=snapshot.unit_price if snapshot and can_read_price else None,
                subtotal=snapshot.subtotal if snapshot and can_read_price else None,
                price_list_name=snapshot.price_list_name if snapshot and can_read_price else None,
            )
        )
    return QuantitySheetDetailResponse(
        id=sheet.id,
        project_code=sheet.project_code,
        name=sheet.name,
        status=sheet.status,
        model_versions=[
            {
                "id": model.id,
                "version_no": model.version_no,
                "model_key": model.model_key,
                "source_version": model.source_version,
                "status": model.status,
            }
            for model in model_versions
        ],
        operation_versions=[
            {
                "id": operation.id,
                "model_version_id": operation.model_version_id,
                "version_no": operation.version_no,
                "status": operation.status,
            }
            for operation in operation_versions
        ],
        parts=parts,
        faces=[
            QuantityFaceResponse(
                id=face.id,
                component_id=face.component_id,
                component_name=component_names.get(face.component_id),
                code=face.code,
                material_tag=face.material_tag,
                area_m2=face.area_m2,
            )
            for face in (
                service.get_model_faces(subject.tenant_id, active_operation.model_version_id)
                if active_operation
                else []
            )
        ],
        total_amount=(
            service.get_operation_total(subject.tenant_id, active_operation_id)
            if active_operation_id and can_read_price
            else None
        ),
    )


@router.post(
    "/api/v1/supply/quantities/{sheet_id}/operation-versions",
    status_code=status.HTTP_201_CREATED,
    response_model=QuantityOperationVersionResponse,
)
def create_operation_version(
    sheet_id: str,
    data: OperationVersionCreate,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:write"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> QuantityOperationVersionResponse:
    try:
        operation = service.create_operation_version(
            tenant_id=subject.tenant_id,
            sheet_id=sheet_id,
            model_version_id=data.model_version_id,
            source_operation_version_id=data.source_operation_version_id,
            subject=subject,
        )
        db_session.commit()
        return QuantityOperationVersionResponse.model_validate(operation, from_attributes=True)
    except ValueError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_OPERATION_VERSION", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/quantities/{sheet_id}/operation-versions/{operation_version_id}/publish",
    response_model=QuantityOperationVersionResponse,
)
def publish_operation_version(
    sheet_id: str,
    operation_version_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:write"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> QuantityOperationVersionResponse:
    try:
        service.get_sheet(subject.tenant_id, sheet_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUANTITY_SHEET_NOT_FOUND"},
        ) from error
    operations = service.get_operation_versions(subject.tenant_id, sheet_id)
    operation = next((item for item in operations if item.id == operation_version_id), None)
    if operation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUANTITY_OPERATION_VERSION_NOT_FOUND"},
        )
    try:
        service.publish_operation_version(subject.tenant_id, operation_version_id, subject)
        db_session.commit()
        return QuantityOperationVersionResponse.model_validate(operation, from_attributes=True)
    except ValueError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_OPERATION_VERSION", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/quantities/{sheet_id}/exports",
    response_model=list[QuantityExportResponse],
    response_model_exclude_none=True,
)
def list_quantity_exports(
    sheet_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:read"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
) -> list[QuantityExportResponse]:
    service.get_sheet(subject.tenant_id, sheet_id)
    own_exports_only = not _can_read_quantity_price(subject)
    return [
        QuantityExportResponse.model_validate(export, from_attributes=True)
        for export in service.list_exports(
            subject.tenant_id,
            sheet_id,
            subject.identity_user_id if own_exports_only else None,
        )
    ]


@router.get(
    "/api/v1/supply/quantities/{sheet_id}/sync-failures",
    response_model=list[QuantitySyncFailureResponse],
)
def list_quantity_sync_failures(
    sheet_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:read"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
) -> list[QuantitySyncFailureResponse]:
    sheet = service.get_sheet(subject.tenant_id, sheet_id)
    return [
        QuantitySyncFailureResponse.model_validate(failure, from_attributes=True)
        for failure in service.list_sync_failures(subject.tenant_id, sheet.project_code)
    ]


@router.post(
    "/api/v1/supply/quantities/{sheet_id}/sync-failures/{failure_id}/retry",
    response_model=SuQuantityIngestResponse,
)
def retry_quantity_sync_failure(
    sheet_id: str,
    failure_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:ingest"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> dict:
    sheet = service.get_sheet(subject.tenant_id, sheet_id)
    failure = db_session.scalar(
        select(QuantitySyncFailure).where(
            QuantitySyncFailure.id == failure_id,
            QuantitySyncFailure.tenant_id == subject.tenant_id,
            QuantitySyncFailure.project_code == sheet.project_code,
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
    try:
        result = service.ingest(
            subject.tenant_id,
            SuQuantityPayload.model_validate(failure.payload_json),
            designer_account=failure.designer_account or _designer_account_for_subject(
                db_session, subject
            ),
        )
        failure.retriable = False
        db_session.commit()
        return result
    except PermissionError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PROJECT_SCOPE_DENIED", "message": str(error)},
        ) from error
    except InvalidProjectProductError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PROJECT_PRODUCT", "message": str(error)},
        ) from error
    except ValueError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_QUANTITY_PAYLOAD", "message": str(error)},
        ) from error


@router.patch(
    "/api/v1/supply/quantities/{sheet_id}/operation-versions/{operation_version_id}/parts/{part_id}",
    response_model=QuantityPartResponse,
)
def update_quantity_part(
    sheet_id: str,
    operation_version_id: str,
    part_id: str,
    data: PartOperationUpdate,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:write"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> QuantityPartResponse:
    try:
        service.get_sheet(subject.tenant_id, sheet_id)
        snapshot = service.update_part(
            subject.tenant_id,
            operation_version_id,
            part_id,
            data.sku_id,
            data.quantity,
            data.notes,
            subject,
        )
        operation = service._get_operation(subject.tenant_id, operation_version_id)
        part = service.get_model_parts(subject.tenant_id, operation.model_version_id)
        selected = next(item for item in part if item.id == part_id)
        component_names = service.get_model_component_names(
            subject.tenant_id, operation.model_version_id
        )
        component_products = service.get_model_project_product_mappings(
            subject.tenant_id, operation.model_version_id,
        )
        db_session.commit()
        return QuantityPartResponse(
            id=selected.id,
            component_id=selected.component_id,
            component_name=component_names.get(selected.component_id),
            face_id=selected.face_id,
            code=selected.code,
            name=selected.name,
            quantity=snapshot.quantity,
            unit=selected.unit,
            material_tag=selected.material_tag,
            mapped_sku_id=snapshot.sku_id,
            mapped_sku_name=snapshot.sku_name,
            **component_products.get(selected.component_id, {}),
            notes=snapshot.notes,
        )
    except (StopIteration, ValueError) as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_PART_UPDATE", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/quantities/{sheet_id}/compare",
    response_model=QuantityComparisonResponse,
)
def compare_quantity_operations(
    sheet_id: str,
    left_operation_version_id: str,
    right_operation_version_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:read"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
) -> QuantityComparisonResponse:
    try:
        service.get_sheet(subject.tenant_id, sheet_id)
        comparison = service.compare_operation_versions(
            subject.tenant_id, left_operation_version_id, right_operation_version_id
        )
        return QuantityComparisonResponse(
            **(
                comparison
                if _can_read_quantity_price(subject)
                else _redact_comparison_prices(comparison)
            )
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_VERSION_COMPARISON", "message": str(error)},
        ) from error


@router.post(
    "/api/v1/supply/quantities/{sheet_id}/exports",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=QuantityExportResponse,
    response_model_exclude_none=True,
)
def create_quantity_export(
    sheet_id: str,
    data: QuantityExportCreate,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:export"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> QuantityExportResponse:
    if data.include_prices and not _can_read_quantity_price(subject):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PRICE_EXPORT_FORBIDDEN"},
        )
    try:
        export = service.create_export(
            subject.tenant_id,
            sheet_id,
            data.operation_version_id,
            data.format,
            data.template,
            data.include_prices,
            subject,
        )
        db_session.commit()
        task = export_quantity.delay(export.id, subject.tenant_id, data.operation_version_id)
        service.set_export_task_id(subject.tenant_id, export.id, task.id)
        db_session.commit()
        return QuantityExportResponse.model_validate(export, from_attributes=True)
    except ValueError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_QUANTITY_EXPORT", "message": str(error)},
        ) from error


@router.post("/api/v1/supply/quantities/{sheet_id}/exports/download")
def download_quantity_export(
    sheet_id: str,
    data: QuantityExportCreate,
    subject: Annotated[CurrentSubject, Depends(require_permission("quantity:export"))],
    service: Annotated[QuantityService, Depends(get_quantity_service)],
    db_session: Annotated[Session, Depends(get_db_session)],
) -> Response:
    if data.include_prices and not _can_read_quantity_price(subject):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PRICE_EXPORT_FORBIDDEN"},
        )
    try:
        content, content_type, filename = service.render_export_file(
            subject.tenant_id,
            sheet_id,
            data.operation_version_id,
            data.format,
            data.template,
            data.include_prices,
            subject,
        )
        db_session.commit()
        encoded_name = quote(filename)
        return Response(
            content=content,
            media_type=content_type,
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{encoded_name}"; '
                    f"filename*=UTF-8''{encoded_name}"
                ),
            },
        )
    except ValueError as error:
        db_session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_QUANTITY_EXPORT", "message": str(error)},
        ) from error
