from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest
from app.domains.styles.service import StyleTemplateService

router = APIRouter(tags=["styles"])


def get_style_template_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> StyleTemplateService:
    return StyleTemplateService(db_session=db_session)


@router.get("/api/v1/style-templates", response_model=list[StyleTemplate])
def list_style_templates(
    service: Annotated[StyleTemplateService, Depends(get_style_template_service)],
    active_only: Annotated[bool, Query(...)] = False,
) -> list[StyleTemplate]:
    if active_only:
        return service.list_enabled_templates()
    return service.list_all_templates()


@router.patch("/api/v1/style-templates/{template_id}", response_model=StyleTemplate)
def update_style_template(
    template_id: str,
    request: UpdateStyleTemplateRequest,
    service: Annotated[StyleTemplateService, Depends(get_style_template_service)],
) -> StyleTemplate:
    return service.update_template(template_id, request)
