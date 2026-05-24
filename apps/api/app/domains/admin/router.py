from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import require_admin_token
from app.db.session import get_db_session
from app.domains.admin.dashboard import AdminDashboardService, AdminDashboardSummary

router = APIRouter(tags=["admin"])


@router.get("/api/v1/admin/dashboard/summary", response_model=AdminDashboardSummary)
def get_admin_dashboard_summary(
    db_session: Annotated[Session, Depends(get_db_session)],
    _admin: Annotated[None, Depends(require_admin_token)] = None,
) -> AdminDashboardSummary:
    return AdminDashboardService(db_session).get_summary()
