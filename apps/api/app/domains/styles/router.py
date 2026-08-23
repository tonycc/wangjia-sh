from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.storage import build_storage
from app.db.session import get_db_session
from app.domains.styles.schemas import PublicStyleTemplate
from app.domains.styles.service import StyleTemplateService

router = APIRouter(tags=["styles"])


def get_style_template_service(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StyleTemplateService:
    return StyleTemplateService(
        db_session=db_session,
        storage=build_storage(settings),
    )


@router.get("/api/v1/style-templates", response_model=list[PublicStyleTemplate])
def list_style_templates(
    service: Annotated[StyleTemplateService, Depends(get_style_template_service)],
) -> list[PublicStyleTemplate]:
    # 公开端点只面向 C 端选风格：仅返回启用模板，且不暴露 prompt_config。
    return service.list_enabled_public_templates()
