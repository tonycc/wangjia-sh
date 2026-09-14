import logging
import uuid
from copy import deepcopy
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.storage import Storage
from app.db import models as db_models
from app.domains.styles.prompt_config import style_prompt_config_warnings
from app.domains.styles.schemas import (
    CreateStyleTemplateRequest,
    PublicStyleTemplate,
    StyleTemplate,
    UpdateStyleTemplateRequest,
)
from app.domains.styles.seed import DEFAULT_STYLE_TEMPLATE_ORDER
from app.domains.styles.style_kit import (
    StyleKitError,
    apply_style_kit_to_template,
    default_style_kit_for_code,
    load_validated_style_kit,
    parse_style_kit_config,
    style_kit_content_hash,
    template_has_style_kit,
    with_prompt_compat,
)

_logger = logging.getLogger(__name__)


class StyleTemplateNotFoundError(Exception):
    pass


class StyleTemplateCodeConflictError(ValueError):
    pass


class StyleTemplateBaseNotFoundError(ValueError):
    pass


@dataclass(frozen=True)
class TemplateAuditContext:
    """平台模板写操作审计上下文（P1-4）：subject 身份与追踪。"""

    identity_user_id: str | None
    client_id: str
    client_type: str
    trace_id: str


class StyleTemplateService:
    def __init__(self, db_session: Session, storage: Storage | None = None) -> None:
        self.db_session = db_session
        self.storage = storage

    def _audit(
        self,
        *,
        action: str,
        target_id: str,
        result: str,
        auth: "TemplateAuditContext | None",
        payload_diff: dict | None = None,
        error_code: str | None = None,
    ) -> None:
        """P1-4：全局模板写操作审计，与业务修改同一请求事务。"""
        if auth is None:
            return
        from app.domains.identity.audit_schemas import SubjectScope
        from app.domains.identity.audit_service import IdentityAuditService

        IdentityAuditService(self.db_session).record_event(
            subject_scope=SubjectScope.PLATFORM,
            identity_user_id=auth.identity_user_id,
            client_id=auth.client_id,
            client_type=auth.client_type,
            action=action,
            target_type="style_template",
            target_id=target_id,
            payload_diff=payload_diff,
            result=result,
            error_code=error_code,
            trace_id=auth.trace_id,
        )

    # 读路径不触发 seed；默认模板由应用 lifespan 启动钩子保证落库。
    def list_all_templates(self) -> list[StyleTemplate]:
        return [self._to_schema(template) for template in self._ordered_templates()]

    def list_enabled_templates(self) -> list[StyleTemplate]:
        return [
            self._to_schema(template)
            for template in self._ordered_templates()
            if template.enabled
        ]

    def list_enabled_public_templates(self) -> list[PublicStyleTemplate]:
        return [
            PublicStyleTemplate(
                id=template.id,
                code=template.code,
                name=template.name,
                description=template.description,
                cover_image_url=self._cover_image_url(template),
                cover_content_hash=self._cover_content_hash(template),
            )
            for template in self._ordered_templates()
            if template.enabled
        ]

    def _cover_image_url(self, template: db_models.StyleTemplate) -> str | None:
        object_path = self._cover_object_path(template)
        if object_path is None or self.storage is None:
            return None
        try:
            return self.storage.signed_url(object_path, 3600)
        except Exception:
            # 签名失败仍返回模板，URL 置 null；按 template/hash 记录供可观测告警
            _logger.warning(
                "cover signed_url failed template=%s hash=%s",
                template.id,
                self._cover_content_hash(template),
            )
            return None

    def _cover_object_path(self, template: db_models.StyleTemplate) -> str | None:
        active = template.active_cover_asset
        if active is not None:
            return active.object_path
        return None

    def _cover_content_hash(self, template: db_models.StyleTemplate) -> str | None:
        active = template.active_cover_asset
        if active is not None:
            return active.content_hash
        return None

    def _ordered_templates(self) -> list[db_models.StyleTemplate]:
        # 全部模板：默认 3 个固定顺序在前，其余自定义模板按创建时间排后
        templates = list(self.db_session.scalars(select(db_models.StyleTemplate)).all())
        default_rank = {code: index for index, code in enumerate(DEFAULT_STYLE_TEMPLATE_ORDER)}
        default_last = len(DEFAULT_STYLE_TEMPLATE_ORDER)
        return sorted(
            templates,
            key=lambda t: (default_rank.get(t.code, default_last), t.created_at, t.id),
        )

    def create_template(
        self,
        request: CreateStyleTemplateRequest,
        commit: bool = True,
        auth: "TemplateAuditContext | None" = None,
    ) -> StyleTemplate:
        base_kit = self._resolve_base_kit(request)
        if request.style_kit_config is not None:
            # 自定义模式：显式 kit 覆盖基底（仍需 base 校验逻辑可走默认）
            base_kit = parse_style_kit_config(request.style_kit_config)
        template = db_models.StyleTemplate(
            id=str(uuid.uuid4()),
            code=request.code,
            name=request.name,
            description=request.description,
            enabled=request.enabled,
            prompt_config=request.prompt_config,
        )
        try:
            self.db_session.add(template)
            self.db_session.flush()
        except IntegrityError as exc:
            self.db_session.rollback()
            raise StyleTemplateCodeConflictError(request.code) from exc
        # StyleKit：以基底 kit 复制并叠加本次 prompt 快照，同事务写 hash/revision
        kit = with_prompt_compat(base_kit, deepcopy(template.prompt_config))
        apply_style_kit_to_template(template, parse_style_kit_config(kit), bump_revision=True)
        # P1-4：create 审计与业务同事务
        self._audit(
            action="style_template.create",
            target_id=template.id,
            result="success",
            auth=auth,
            payload_diff={
                "code": template.code,
                "name": template.name,
                "enabled": template.enabled,
            },
        )
        if commit:
            self.db_session.commit()
        else:
            self.db_session.flush()
        self.db_session.refresh(template)
        return self._to_schema(template)

    def _resolve_base_kit(self, request: CreateStyleTemplateRequest):
        if request.base_template_id is not None:
            base = self.db_session.get(db_models.StyleTemplate, request.base_template_id)
            if base is None:
                raise StyleTemplateBaseNotFoundError(request.base_template_id)
            if template_has_style_kit(base):
                return load_validated_style_kit(base)
            return default_style_kit_for_code(base.code, prompt_config=None)
        return default_style_kit_for_code(DEFAULT_STYLE_TEMPLATE_ORDER[0], prompt_config=None)

    def update_template(
        self,
        template_id: str,
        request: UpdateStyleTemplateRequest,
        commit: bool = True,
        auth: "TemplateAuditContext | None" = None,
    ) -> StyleTemplate:
        template = self.db_session.get(db_models.StyleTemplate, template_id)
        if template is None:
            raise StyleTemplateNotFoundError(template_id)

        changes: dict = {}
        if request.name is not None and request.name != template.name:
            changes["name"] = {"old": template.name, "new": request.name}
            template.name = request.name
        if request.description is not None and request.description != template.description:
            changes["description"] = {
                "old": template.description,
                "new": request.description,
            }
            template.description = request.description
        enabled_change: dict | None = None
        if request.enabled is not None and request.enabled != template.enabled:
            enabled_change = {"old": template.enabled, "new": request.enabled}
            template.enabled = request.enabled
        prompt_changed = False
        try:
            if request.prompt_config is not None:
                prompt_changed = request.prompt_config != template.prompt_config
                if prompt_changed:
                    changes["prompt_config"] = "updated"
                template.prompt_config = request.prompt_config
            if request.style_kit_config is not None:
                # 显式替换 StyleKit：叠加（可能刚更新的）prompt 快照，校验后落库
                if self._replace_style_kit(template, request.style_kit_config):
                    changes["style_kit_config"] = "updated"
            elif prompt_changed:
                self._sync_style_kit_with_prompt(template)
        except StyleKitError:
            if commit:
                self.db_session.rollback()
            raise

        # P1-4：enable/disable 单独审计动作；其余字段变化记 update（同事务）
        if enabled_change is not None:
            self._audit(
                action=(
                    "style_template.enable"
                    if enabled_change["new"]
                    else "style_template.disable"
                ),
                target_id=template.id,
                result="success",
                auth=auth,
                payload_diff={"enabled": enabled_change},
            )
        if changes:
            self._audit(
                action="style_template.update",
                target_id=template.id,
                result="success",
                auth=auth,
                payload_diff=changes,
            )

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

    def _replace_style_kit(
        self,
        template: db_models.StyleTemplate,
        style_kit_config: dict,
    ) -> bool:
        """整体替换 StyleKit：保留 ai_enhancement.prompt_compat 与当前 prompt 一致。"""
        parsed = parse_style_kit_config(style_kit_config)
        synced = with_prompt_compat(parsed, deepcopy(template.prompt_config))
        normalized = parse_style_kit_config(synced)
        if (
            template_has_style_kit(template)
            and template.style_kit_content_hash == style_kit_content_hash(normalized)
        ):
            return False
        apply_style_kit_to_template(template, normalized, bump_revision=True)
        return True

    def _to_schema(self, template: db_models.StyleTemplate) -> StyleTemplate:
        has_structured_lighting = bool(
            isinstance(template.style_kit_config, dict)
            and isinstance(template.style_kit_config.get("lighting_rig"), dict)
        )
        return StyleTemplate(
            id=template.id,
            code=template.code,
            name=template.name,
            description=template.description,
            enabled=template.enabled,
            prompt_config=template.prompt_config,
            style_kit_config=template.style_kit_config,
            style_kit_revision=template.style_kit_revision,
            style_kit_content_hash=template.style_kit_content_hash,
            prompt_config_warnings=style_prompt_config_warnings(
                template.prompt_config,
                has_structured_lighting=has_structured_lighting,
            ),
            cover_image_url=self._cover_image_url(template),
            cover_content_hash=self._cover_content_hash(template),
        )
