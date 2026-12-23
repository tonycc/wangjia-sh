from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.plan_web.dependencies import (
    PlanWebSession,
    require_plan_web_enabled,
    require_plan_web_session,
)
from app.domains.plan_web.errors import PlanWebRoute, api_error, session_expired
from app.domains.plan_web.plans import (
    MAX_PLANS_PER_USER,
    UserPlanAccountGone,
    UserPlanLimitReached,
    UserPlanNotFound,
    UserPlanService,
    UserPlanSourceMismatch,
    UserPlanVersionConflict,
)
from app.domains.plan_web.schemas import (
    SaveUserPlanRequest,
    UserPlanPage,
    UserPlanSaved,
    UserPlanView,
)

router = APIRouter(
    prefix="/api/v1/plan-web/plans",
    tags=["plan-web"],
    dependencies=[Depends(require_plan_web_enabled)],
    route_class=PlanWebRoute,
)


def get_user_plan_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
) -> UserPlanService:
    return UserPlanService(db_session, session.user)


ServiceDep = Annotated[UserPlanService, Depends(get_user_plan_service)]


def _not_found() -> HTTPException:
    return api_error(status.HTTP_404_NOT_FOUND, "PLAN_NOT_FOUND", "方案不存在或已删除")


@router.get("", response_model=UserPlanPage, response_model_exclude_unset=True)
def list_plans(
    service: ServiceDep, page: Annotated[int, Query(ge=1, le=1000)] = 1
) -> UserPlanPage:
    """我的方案，按最近保存排序；含正文，供网页绘制缩略图。"""
    return service.list_plans(page)


@router.get("/{plan_id}", response_model=UserPlanView, response_model_exclude_unset=True)
def get_plan(plan_id: UUID, service: ServiceDep) -> UserPlanView:
    try:
        return service.get_plan(str(plan_id))
    except UserPlanNotFound as error:
        raise _not_found() from error


@router.put("/{plan_id}", response_model=UserPlanSaved)
def save_plan(
    plan_id: UUID, payload: SaveUserPlanRequest, service: ServiceDep
) -> UserPlanSaved:
    """新建或保存；内容与当前版本相同时直接返回当前版本。"""
    try:
        return service.save_plan(str(plan_id), payload.document, payload.expected_version)
    except UserPlanAccountGone as error:
        raise session_expired() from error
    except UserPlanNotFound as error:
        raise _not_found() from error
    except UserPlanVersionConflict as error:
        raise api_error(
            status.HTTP_409_CONFLICT, "PLAN_VERSION_CONFLICT", "这份方案已在其他地方保存过"
        ) from error
    except UserPlanLimitReached as error:
        raise api_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "PLAN_LIMIT_REACHED",
            f"最多保存 {MAX_PLANS_PER_USER} 份方案，请先删除不需要的方案",
        ) from error
    except UserPlanSourceMismatch as error:
        raise api_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "PLAN_SOURCE_MISMATCH", "方案与户型不匹配"
        ) from error


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_plan(plan_id: UUID, service: ServiceDep) -> None:
    """删除后不可恢复。"""
    try:
        service.delete_plan(str(plan_id))
    except UserPlanAccountGone as error:
        raise session_expired() from error
    except UserPlanNotFound as error:
        raise _not_found() from error
