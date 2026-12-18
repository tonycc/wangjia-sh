"""小程序端 2D 家具目录只读接口。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_id
from app.core.storage import build_design_model_storage, build_storage
from app.core.tenancy import resolve_miniapp_tenant_context
from app.db.session import get_db_session
from app.domains.plan_furniture.schemas import PlanFurnitureCatalogResponse
from app.domains.plan_furniture.service import PlanFurnitureService

router = APIRouter(tags=["plan-furniture"], dependencies=[Depends(get_current_user_id)])


@router.get("/api/v1/plan-furniture-catalog", response_model=PlanFurnitureCatalogResponse)
def get_miniapp_plan_furniture_catalog(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PlanFurnitureCatalogResponse:
    tenant_id = resolve_miniapp_tenant_context(db, settings).tenant_id
    svc = PlanFurnitureService(
        db,
        build_storage(settings),
        design_model_storage=build_design_model_storage(settings),
    )
    return svc.list_published_catalog(tenant_id=tenant_id)
