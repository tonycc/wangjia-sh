from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import QuotaService
from app.domains.users.service import UserNotFoundError

router = APIRouter(tags=["quotas"])


def get_quota_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> QuotaService:
    return QuotaService(db_session=db_session, daily_limit=settings.daily_free_quota)


@router.get("/api/v1/quotas/me/today", response_model=QuotaSummary)
def get_my_today_quota(
    service: Annotated[QuotaService, Depends(get_quota_service)],
    mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
) -> QuotaSummary:
    if mock_user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        return service.get_today_quota(mock_user_id)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
