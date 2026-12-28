"""C 端户型编辑网站（plan-web）AI 出图、额度、风格与咨询留资路由。"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.runtime_config import get_effective_config
from app.core.storage import build_storage
from app.core.tenancy import resolve_plan_web_tenant_context
from app.db.session import get_db_session
from app.domains.leads.schemas import ConsultLead, CreateConsultLeadRequest
from app.domains.leads.service import LeadService
from app.domains.plan_web.dependencies import (
    PlanWebSession,
    require_plan_web_enabled,
    require_plan_web_session,
)
from app.domains.plan_web.errors import PlanWebRoute, api_error
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.image_validation import BASE_IMAGE_MAX_BYTES
from app.domains.rendering.schemas import (
    CreateDirectRenderJobPayload,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
)
from app.domains.rendering.service import (
    DirectRenderError,
    RenderJobNotFoundError,
    RenderJobService,
)
from app.domains.styles.schemas import StyleTemplate
from app.domains.styles.service import StyleTemplateService
from app.workers.tasks import CeleryRenderJobQueue

router = APIRouter(
    prefix="/api/v1/plan-web",
    tags=["plan-web"],
    dependencies=[Depends(require_plan_web_enabled)],
    route_class=PlanWebRoute,
)


def _get_service(
    db_session: Session,
    settings: Settings,
) -> tuple[RenderJobService, str]:
    tenant_id = resolve_plan_web_tenant_context(db_session, settings).tenant_id
    cfg = get_effective_config(db_session, tenant_id=tenant_id)
    storage = build_storage(settings)
    quota_service = QuotaService(db_session=db_session, daily_limit=cfg.daily_free_quota)
    service = RenderJobService(
        db_session=db_session,
        quota_service=quota_service,
        queue=CeleryRenderJobQueue(),
        storage=storage,
    )
    return service, tenant_id


@router.get("/styles", response_model=list[StyleTemplate])
def list_plan_web_styles(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
) -> list[StyleTemplate]:
    storage = build_storage(settings)
    return StyleTemplateService(db_session=db_session, storage=storage).list_enabled_templates()


@router.get("/quota", response_model=QuotaSummary)
def get_plan_web_quota(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
) -> QuotaSummary:
    tenant_id = resolve_plan_web_tenant_context(db_session, settings).tenant_id
    cfg = get_effective_config(db_session, tenant_id=tenant_id)
    return QuotaService(db_session=db_session, daily_limit=cfg.daily_free_quota).get_today_quota(
        session.user.id
    )


@router.post(
    "/render-jobs",
    response_model=RenderJob,
    status_code=status.HTTP_201_CREATED,
)
async def create_plan_web_render_job(
    payload: Annotated[str, Form()],
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
    base_image: Annotated[UploadFile | None, File()] = None,
    preview_image: Annotated[UploadFile | None, File()] = None,
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=128),
    ] = None,
) -> RenderJob:
    try:
        parsed_payload = CreateDirectRenderJobPayload.model_validate_json(payload)
    except ValidationError as error:
        raise api_error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "INVALID_PAYLOAD",
            "建单参数格式不正确",
        ) from error

    image_bytes: bytes | None = None
    if base_image is not None:
        raw = await base_image.read(BASE_IMAGE_MAX_BYTES + 1)
        if len(raw) > BASE_IMAGE_MAX_BYTES:
            raise api_error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "BASE_IMAGE_TOO_LARGE",
                "底图体积超过 1MB 上限，请重新生成底图后再试",
            )
        image_bytes = raw

    preview_bytes: bytes | None = None
    if preview_image is not None:
        raw_preview = await preview_image.read(BASE_IMAGE_MAX_BYTES + 1)
        if len(raw_preview) <= BASE_IMAGE_MAX_BYTES and raw_preview:
            preview_bytes = raw_preview

    service, tenant_id = _get_service(db_session, settings)
    try:
        return service.create_direct_render_job(
            user_id=session.user.id,
            tenant_id=tenant_id,
            payload=parsed_payload,
            base_image_bytes=image_bytes,
            preview_image_bytes=preview_bytes,
            idempotency_key=idempotency_key,
        )
    except QuotaExceededError as error:
        raise api_error(
            status.HTTP_409_CONFLICT,
            "QUOTA_EXCEEDED",
            "今日免费生成次数已用完，请明天再试或预约设计师出图。",
        ) from error
    except DirectRenderError as error:
        raise api_error(error.status_code, error.code.upper(), error.message) from error


@router.get("/render-jobs", response_model=list[RenderJobListItem])
def list_plan_web_render_jobs(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
    user_plan_id: Annotated[str | None, Query(max_length=36)] = None,
    status_filter: Annotated[RenderJobStatus | None, Query(alias="status")] = None,
) -> list[RenderJobListItem]:
    service, _ = _get_service(db_session, settings)
    return service.list_user_render_jobs(
        session.user.id,
        status_filter=status_filter,
        user_plan_id=user_plan_id,
    )


@router.get("/render-jobs/{job_id}", response_model=RenderJob)
def get_plan_web_render_job(
    job_id: str,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
) -> RenderJob:
    service, _ = _get_service(db_session, settings)
    try:
        return service.get_render_job(session.user.id, job_id)
    except RenderJobNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.post(
    "/leads",
    response_model=ConsultLead,
    status_code=status.HTTP_201_CREATED,
)
def create_plan_web_lead(
    request: CreateConsultLeadRequest,
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[PlanWebSession, Depends(require_plan_web_session)],
) -> ConsultLead:
    storage = build_storage(settings)
    return LeadService(db_session=db_session, storage=storage).create_lead(
        session.user.id, request
    )
