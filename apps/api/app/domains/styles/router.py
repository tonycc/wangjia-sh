from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.styles.schemas import StyleTemplate
from app.domains.styles.service import StyleTemplateService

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
