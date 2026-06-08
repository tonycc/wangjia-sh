from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_permission,
    require_subject,
)
from app.domains.identity.models import TenantModuleAccess
from app.domains.quote.errors import (
    BomItemNotFoundError,
    QuoteNotFoundError,
)
from app.domains.quote.rate_limit import QuoteSuRateLimiter
from app.domains.quote.schemas import (
    BomItemResponse,
    BomItemUpdate,
    CreateExportRequest,
    ExportStatusResponse,
    QuoteDetailResponse,
    QuoteListResponse,
    QuoteProjectListItem,
)
from app.domains.quote.service import QuoteService
from app.domains.quote.su_adapter import SuAdapter
from app.domains.quote.su_schemas import SuIngestPayload

router = APIRouter(tags=["quote"])


def get_quote_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> QuoteService:
    return QuoteService(db_session=db_session)


# ---------------------------------------------------------------------------
# List quotes
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/quotes",
    response_model=QuoteListResponse,
)
def list_quotes(
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:read")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
    keyword: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> QuoteListResponse:
    result = service.list_quotes(
        tenant_id=subject.tenant_id,
        keyword=keyword,
        status=status,
        page=page,
        page_size=page_size,
    )
    return QuoteListResponse(**result)


# ---------------------------------------------------------------------------
# Get quote detail
# ---------------------------------------------------------------------------
@router.get(
    "/api/v1/supply/quotes/{quote_id}",
    response_model=QuoteDetailResponse,
)
def get_quote_detail(
    quote_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:read")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
) -> QuoteDetailResponse:
    try:
        result = service.get_quote_detail(subject.tenant_id, quote_id)
        return QuoteDetailResponse(**result)
    except QuoteNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUOTE_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Update BoM item
# ---------------------------------------------------------------------------
@router.patch(
    "/api/v1/supply/quotes/{quote_id}/bom/{item_id}",
    response_model=BomItemResponse,
)
def update_bom_item(
    quote_id: str,
    item_id: str,
    data: BomItemUpdate,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:write")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> BomItemResponse:
    try:
        result = service.update_bom_item(
            subject.tenant_id, quote_id, item_id, data, subject
        )
        db.commit()
        return BomItemResponse(**result)
    except QuoteNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUOTE_NOT_FOUND", "message": str(error)},
        ) from error
    except BomItemNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "BOM_ITEM_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Archive quote
# ---------------------------------------------------------------------------
@router.post(
    "/api/v1/supply/quotes/{quote_id}/archive",
    response_model=QuoteProjectListItem,
)
def archive_quote(
    quote_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:write")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> QuoteProjectListItem:
    try:
        service.archive_quote(subject.tenant_id, quote_id, subject)
        db.commit()
        # Fetch the updated project to return
        project = service._get_project_or_raise(quote_id, subject.tenant_id)
        return QuoteProjectListItem.model_validate(project)
    except QuoteNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUOTE_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# Delete quote
# ---------------------------------------------------------------------------
@router.delete(
    "/api/v1/supply/quotes/{quote_id}",
)
def delete_quote(
    quote_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:write")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
    db: Annotated[Session, Depends(get_db_session)],
) -> dict:
    try:
        service.delete_quote(subject.tenant_id, quote_id, subject)
        db.commit()
        return {"status": "deleted", "id": quote_id}
    except QuoteNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "QUOTE_NOT_FOUND", "message": str(error)},
        ) from error


# ---------------------------------------------------------------------------
# SU Ingestion dependency & endpoint
# ---------------------------------------------------------------------------
def require_su_ingest_access():
    """Combined dependency that validates SU plugin access.

    Checks:
    1. Client ID is 'su-plugin'
    2. Subject has 'quote:ingest' permission
    3. Tenant has 'supply' module enabled
    """

    def dependency(
        subject: Annotated[CurrentSubject, Depends(require_subject)],
        db_session: Annotated[Session, Depends(get_db_session)],
    ) -> CurrentSubject:
        # 1. Client check
        if subject.client_id != "su-plugin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "WRONG_CLIENT",
                    "message": "Only SU plugin clients are allowed",
                },
            )

        # 2. Permission check
        if "quote:ingest" not in subject.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "PERMISSION_DENIED",
                    "message": "Missing permission: quote:ingest",
                },
            )

        # 3. Module access check
        module = db_session.scalar(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == subject.tenant_id,
                TenantModuleAccess.module_code == "supply",
            )
        )
        if module is None or not module.enabled:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "MODULE_DISABLED",
                    "message": "Supply chain module not enabled",
                },
            )

        return subject

    return dependency


@router.post(
    "/api/v1/su/quotes",
    status_code=status.HTTP_200_OK,
)
def su_ingest_quote(
    payload: SuIngestPayload,
    subject: Annotated[CurrentSubject, Depends(require_su_ingest_access())],
    service: Annotated[QuoteService, Depends(get_quote_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[Session, Depends(get_db_session)],
):
    """SU plugin push endpoint. Idempotent.

    Accepts a SketchUp model export payload, creates or updates a quote
    project with scenes and bill-of-materials items. Rate-limited to 60
    requests per minute per session.
    """
    # Rate limit check
    # TODO: pass a real Redis client once a connection pool is available
    rate_limiter = QuoteSuRateLimiter(
        settings=settings,
        redis_client=None,
    )
    allowed, retry = rate_limiter.check_rate_limit(subject.session_id)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many requests",
                "retry_after_seconds": retry,
            },
        )

    # Protocol version check
    try:
        SuAdapter.validate_protocol_version(payload)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_PROTOCOL_VERSION",
                "message": str(error),
            },
        ) from error

    # Perform ingestion
    result = service.ingest_su_payload(subject.tenant_id, payload, subject)
    db.commit()
    return result


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
@router.post(
    "/api/v1/supply/quotes/{quote_id}/exports",
    status_code=status.HTTP_202_ACCEPTED,
)
def create_export(
    quote_id: str,
    body: CreateExportRequest,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:export")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
    db: Annotated[Session, Depends(get_db_session)],
):
    try:
        result = service.create_export(
            subject.tenant_id, quote_id, body.format, body.template, subject
        )
        db.commit()
        return result
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_PARAMETER", "message": str(error)},
        ) from error
    except QuoteNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": str(error)},
        ) from error


@router.get(
    "/api/v1/supply/quotes/{quote_id}/exports/{export_id}",
)
def get_export_status(
    quote_id: str,
    export_id: str,
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("quote:export")),
    ],
    service: Annotated[QuoteService, Depends(get_quote_service)],
):
    try:
        return service.get_export_status(subject.tenant_id, quote_id, export_id)
    except QuoteNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": str(error)},
        ) from error
