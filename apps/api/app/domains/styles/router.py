from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import require_admin_roles
from app.db.session import get_db_session
from app.domains.admin.audit import AdminAuditService
from app.domains.admin.auth import AdminPrincipal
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
    db_session: Annotated[Session, Depends(get_db_session)] = None,
    admin: Annotated[
        AdminPrincipal,
        Depends(require_admin_roles("config-admin")),
    ] = None,
) -> StyleTemplate:
    try:
        updated = service.update_template(template_id, request, commit=False)
        AdminAuditService(db_session).record_event(
            admin_user_id=admin.admin_user_id,
            tenant_id=admin.tenant_id,
            action="style_template.update",
            target_type="style_template",
            target_id=template_id,
            metadata={"fields": request.model_dump(exclude_none=True)},
            allow_missing_admin_user=admin.is_token_fallback,
        )
        db_session.commit()
        return updated
    except StyleTemplateNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
