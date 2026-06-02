from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_id
from app.db.session import get_db_session
from app.domains.admin.config_service import get_effective_daily_free_quota
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import QuotaService
from app.domains.users.service import UserNotFoundError

router = APIRouter(tags=["quotas"])


def get_quota_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> QuotaService:
    return QuotaService(
        db_session=db_session,
        daily_limit=get_effective_daily_free_quota(db_session, settings),
    )


@router.get("/api/v1/quotas/me/today", response_model=QuotaSummary)
def get_my_today_quota(
    service: Annotated[QuotaService, Depends(get_quota_service)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> QuotaSummary:
    try:
        return service.get_today_quota(current_user_id)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
