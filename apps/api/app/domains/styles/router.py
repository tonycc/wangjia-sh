from fastapi import APIRouter, HTTPException, status

from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest

router = APIRouter(tags=["styles"])


@router.get("/api/v1/style-templates", response_model=list[StyleTemplate])
def list_style_templates() -> list[StyleTemplate]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.patch("/api/v1/admin/style-templates/{template_id}", response_model=StyleTemplate)
def update_style_template(
    template_id: str,
    _: UpdateStyleTemplateRequest,
) -> StyleTemplate:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
