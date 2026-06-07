from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_permission,
)
from app.domains.quote.errors import (
    BomItemNotFoundError,
    QuoteNotFoundError,
)
from app.domains.quote.schemas import (
    BomItemResponse,
    BomItemUpdate,
    QuoteDetailResponse,
    QuoteListResponse,
    QuoteProjectListItem,
)
from app.domains.quote.service import QuoteService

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
