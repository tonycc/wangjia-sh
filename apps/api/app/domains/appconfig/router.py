from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.runtime_config import get_effective_config
from app.db.session import get_db_session
from app.domains.appconfig.schemas import AppConfig

router = APIRouter(tags=["app-config"])


@router.get("/api/v1/app-config", response_model=AppConfig)
def get_app_config(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> AppConfig:
    cfg = get_effective_config(db_session)
    return AppConfig(
        consult_lead_enabled=cfg.consult_lead_enabled,
        render_space_plan_enabled=cfg.render_space_plan_enabled,
    )
