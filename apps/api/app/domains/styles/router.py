from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import require_admin_token
from app.db.session import get_db_session
from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest
from app.domains.styles.service import StyleTemplateNotFoundError, StyleTemplateService

router = APIRouter(tags=["styles"])


def get_style_template_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> StyleTemplateService:
    return StyleTemplateService(db_session=db_session)


@router.get("/api/v1/style-templates", response_model=list[StyleTemplate])
def list_style_templates(
    service: Annotated[StyleTemplateService, Depends(get_style_template_service)],
) -> list[StyleTemplate]:
    return service.list_enabled_templates()


@router.patch("/api/v1/admin/style-templates/{template_id}", response_model=StyleTemplate)
def update_style_template(
    template_id: str,
    request: UpdateStyleTemplateRequest,
    service: Annotated[StyleTemplateService, Depends(get_style_template_service)],
    _admin: Annotated[None, Depends(require_admin_token)] = None,
) -> StyleTemplate:
    try:
        return service.update_template(template_id, request)
    except StyleTemplateNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
