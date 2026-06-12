from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest
from app.domains.styles.seed import DEFAULT_STYLE_TEMPLATE_ORDER, seed_default_style_templates


class StyleTemplateNotFoundError(Exception):
    pass


class StyleTemplateService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def list_all_templates(self) -> list[StyleTemplate]:
        templates = seed_default_style_templates(self.db_session)
        return [
            self._to_schema(template)
            for template in templates
            if template.code in DEFAULT_STYLE_TEMPLATE_ORDER
        ]

    def list_enabled_templates(self) -> list[StyleTemplate]:
        templates = seed_default_style_templates(self.db_session)
        return [
            self._to_schema(template)
            for template in templates
            if template.enabled and template.code in DEFAULT_STYLE_TEMPLATE_ORDER
        ]

    def update_template(
        self,
        template_id: str,
        request: UpdateStyleTemplateRequest,
        commit: bool = True,
    ) -> StyleTemplate:
        seed_default_style_templates(self.db_session)
        template = self.db_session.get(db_models.StyleTemplate, template_id)
        if template is None:
            raise StyleTemplateNotFoundError(template_id)

        if request.name is not None:
            template.name = request.name
        if request.description is not None:
            template.description = request.description
        if request.enabled is not None:
            template.enabled = request.enabled
        if request.prompt_config is not None:
            template.prompt_config = request.prompt_config

        if commit:
            self.db_session.commit()
        else:
            self.db_session.flush()
        self.db_session.refresh(template)
        return self._to_schema(template)

    def _to_schema(self, template: db_models.StyleTemplate) -> StyleTemplate:
        return StyleTemplate(
            id=template.id,
            code=template.code,
            name=template.name,
            description=template.description,
            enabled=template.enabled,
            prompt_config=template.prompt_config,
        )
