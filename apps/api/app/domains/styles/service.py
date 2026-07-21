from copy import deepcopy

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest
from app.domains.styles.seed import DEFAULT_STYLE_TEMPLATE_ORDER, seed_default_style_templates
from app.domains.styles.style_kit import (
    StyleKitError,
    apply_style_kit_to_template,
    default_style_kit_for_code,
    load_validated_style_kit,
    parse_style_kit_config,
    template_has_style_kit,
    with_prompt_compat,
)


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
            try:
                self._sync_style_kit_with_prompt(template)
            except StyleKitError:
                if commit:
                    self.db_session.rollback()
                raise

        if commit:
            self.db_session.commit()
        else:
            self.db_session.flush()
        self.db_session.refresh(template)
        return self._to_schema(template)

    def _sync_style_kit_with_prompt(self, template: db_models.StyleTemplate) -> None:
        """旧 prompt_config 与 StyleKit AI 兼容配置、revision、hash 同事务同步。"""
        if template_has_style_kit(template):
            current = load_validated_style_kit(template)
        else:
            current = default_style_kit_for_code(
                template.code,
                prompt_config=None,
            )
        synced = with_prompt_compat(current, deepcopy(template.prompt_config))
        parsed = parse_style_kit_config(synced)
        apply_style_kit_to_template(template, parsed, bump_revision=True)

    def _to_schema(self, template: db_models.StyleTemplate) -> StyleTemplate:
        return StyleTemplate(
            id=template.id,
            code=template.code,
            name=template.name,
            description=template.description,
            enabled=template.enabled,
            prompt_config=template.prompt_config,
        )
