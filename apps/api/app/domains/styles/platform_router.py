"""平台级全局风格模板与封面管理（STYLE-COVER-001-P1，#8 阶段 1）。

所有路由要求 ``platform:style:manage``，仅接受 ``subject_scope=platform``；
tenant subject 一律 403。与租户 admin style-template 写路由（已在 P0 全部 deny）
彻底分离。全局写操作在同一 DB 事务内写审计。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_current_trace_id, new_trace_id
from app.core.storage import build_storage
from app.db.session import SessionLocal, get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_platform_permission,
)
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
    STYLE_KIT_PROMPT_COMPILER_VERSION,
    RenderPromptBuilder,
)
from app.domains.rendering.prompt_preview import build_frozen_scene_prompt_preview
from app.domains.scenes.schemas_v2 import SceneSpecV2
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec
from app.domains.styles.audit import record_style_audit_isolated
from app.domains.styles.cover_service import (
    StyleCoverConflictError,
    StyleCoverNotFoundError,
    StyleCoverService,
    StyleCoverStorageError,
    StyleCoverValidationError,
)
from app.domains.styles.prompt_config import style_prompt_config_warnings
from app.domains.styles.schemas import (
    CreateStyleTemplateRequest,
    SetStyleCoverRequest,
    StyleCoverResponse,
    StylePromptPreviewRequest,
    StylePromptPreviewResponse,
    StyleTemplate,
    UpdateStyleTemplateRequest,
)
from app.domains.styles.service import (
    StyleTemplateBaseNotFoundError,
    StyleTemplateCodeConflictError,
    StyleTemplateNotFoundError,
    StyleTemplateService,
)
from app.domains.styles.style_kit import StyleKitError

router = APIRouter(tags=["platform-styles"])


def _get_style_template_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StyleTemplateService:
    return StyleTemplateService(db_session=db, storage=build_storage(settings))


def _get_cover_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StyleCoverService:
    # audit_session_factory：失败/冲突审计走独立事务（P2-1），不被业务回滚
    return StyleCoverService(
        db_session=db,
        storage=build_storage(settings),
        audit_session_factory=SessionLocal,
    )


def _trace_id() -> str:
    return get_current_trace_id() or new_trace_id()


# ----------------------------------------------------------------------
# 全局模板管理
# ----------------------------------------------------------------------
@router.get("/api/v1/platform/style-templates", response_model=list[StyleTemplate])
def list_style_templates(
    svc: Annotated[StyleTemplateService, Depends(_get_style_template_service)],
    _subject: Annotated[
        CurrentSubject, Depends(require_platform_permission("platform:style:manage"))
    ],
) -> list[StyleTemplate]:
    return svc.list_all_templates()


@router.post(
    "/api/v1/platform/style-templates/prompt-preview",
    response_model=StylePromptPreviewResponse,
)
def preview_style_prompt(
    body: StylePromptPreviewRequest,
    _subject: Annotated[
        CurrentSubject, Depends(require_platform_permission("platform:style:manage"))
    ],
) -> StylePromptPreviewResponse:
    """复用生产编译器生成只读预览，无持久化和外部调用。"""
    try:
        if body.scene_spec is not None:
            spec = SceneSpecV2.model_validate(body.scene_spec)
            validate_scene_spec(spec)
            rendered = build_frozen_scene_prompt_preview(
                spec,
                style_name=body.style_name,
                style_prompt_config=body.prompt_config,
                style_kit_config=body.style_kit_config,
            )
            target_room = next(room for room in spec.structure.rooms if room.is_target)
            context = {
                "context_mode": "frozen_scene",
                "scene_spec_content_hash": spec.metadata.content_hash,
                "camera_hash": spec.presentation.viewport_contract.camera_hash,
                "room_type": target_room.name or target_room.room_type,
            }
        else:
            rendered = RenderPromptBuilder().build(
                model=None,
                room_type=body.room_type,
                style_name=body.style_name,
                style_prompt_config=body.prompt_config,
                style_kit_config=body.style_kit_config,
            )
            context = {
                "context_mode": "style_fragment",
                "room_type": body.room_type,
            }
    except StyleKitError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"StyleKit 配置无效: {exc}",
        ) from exc
    except SceneSpecValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"冻结场景快照无效: {exc}",
        ) from exc
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="冻结 SceneSpec JSON 不符合当前 V2 契约",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"完整提示词预览失败: {exc}",
        ) from exc
    return StylePromptPreviewResponse(
        **context,
        prompt=rendered.prompt,
        negative_prompt=rendered.negative_prompt,
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        style_kit_compiler_version=STYLE_KIT_PROMPT_COMPILER_VERSION,
        warnings=style_prompt_config_warnings(
            body.prompt_config,
            has_structured_lighting=body.style_kit_config is not None,
        ),
    )


@router.post(
    "/api/v1/platform/style-templates",
    response_model=StyleTemplate,
    status_code=status.HTTP_201_CREATED,
)
def create_style_template(
    body: CreateStyleTemplateRequest,
    svc: Annotated[StyleTemplateService, Depends(_get_style_template_service)],
    subject: Annotated[
        CurrentSubject, Depends(require_platform_permission("platform:style:manage"))
    ],
) -> StyleTemplate:
    from app.domains.styles.service import TemplateAuditContext

    # P1-4：commit=False，审计与业务同一请求事务，由 get_db_session 统一提交
    auth = TemplateAuditContext(
        identity_user_id=subject.identity_user_id,
        client_id=subject.client_id,
        client_type=subject.client_type,
        trace_id=_trace_id(),
    )
    try:
        return svc.create_template(body, commit=False, auth=auth)
    except StyleTemplateCodeConflictError as exc:
        # P2-2：失败/冲突审计走独立事务，不随业务 HTTPException 回滚
        record_style_audit_isolated(
            SessionLocal,
            action="style_template.create",
            result="conflict",
            target_id=body.code,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=auth.trace_id,
            error_code="style_template_code_conflict",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"风格 code 已存在: {exc}",
        ) from exc
    except StyleTemplateBaseNotFoundError as exc:
        record_style_audit_isolated(
            SessionLocal,
            action="style_template.create",
            result="failure",
            target_id=body.code,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=auth.trace_id,
            error_code="style_template_base_not_found",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"基底模板不存在: {exc}",
        ) from exc
    except StyleKitError as exc:
        record_style_audit_isolated(
            SessionLocal,
            action="style_template.create",
            result="failure",
            target_id=body.code,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=auth.trace_id,
            error_code="style_template_stylekit_invalid",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"StyleKit 配置无效: {exc}",
        ) from exc


@router.patch(
    "/api/v1/platform/style-templates/{template_id}",
    response_model=StyleTemplate,
)
def update_style_template(
    template_id: str,
    body: UpdateStyleTemplateRequest,
    svc: Annotated[StyleTemplateService, Depends(_get_style_template_service)],
    subject: Annotated[
        CurrentSubject, Depends(require_platform_permission("platform:style:manage"))
    ],
) -> StyleTemplate:
    from app.domains.styles.service import TemplateAuditContext

    auth = TemplateAuditContext(
        identity_user_id=subject.identity_user_id,
        client_id=subject.client_id,
        client_type=subject.client_type,
        trace_id=_trace_id(),
    )
    try:
        return svc.update_template(template_id, body, commit=False, auth=auth)
    except StyleTemplateNotFoundError as exc:
        # P2-2：update 404 也记录独立失败审计
        record_style_audit_isolated(
            SessionLocal,
            action="style_template.update",
            result="failure",
            target_id=template_id,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=auth.trace_id,
            error_code="style_template_not_found",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleKitError as exc:
        record_style_audit_isolated(
            SessionLocal,
            action="style_template.update",
            result="failure",
            target_id=template_id,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=auth.trace_id,
            error_code="style_template_stylekit_invalid",
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"StyleKit 配置无效: {exc}",
        ) from exc


# ----------------------------------------------------------------------
# 全局封面
# ----------------------------------------------------------------------
@router.put(
    "/api/v1/platform/style-templates/{template_id}/cover",
    response_model=StyleCoverResponse,
)
def set_style_cover(
    template_id: str,
    body: SetStyleCoverRequest,
    svc: Annotated[StyleCoverService, Depends(_get_cover_service)],
    subject: Annotated[
        CurrentSubject, Depends(require_platform_permission("platform:style:manage"))
    ],
) -> StyleCoverResponse:
    try:
        result = svc.set_cover(
            style_template_id=template_id,
            image_base64=body.image_base64,
            mime_type=body.mime_type,
            expected_cover_content_hash=body.expected_cover_content_hash,
            source_name=body.source_name,
            source_url=body.source_url,
            license_name=body.license_name,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=_trace_id(),
        )
    except StyleCoverNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleCoverValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except StyleCoverConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "style_cover_conflict", "message": str(exc)},
        ) from exc
    except StyleCoverStorageError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return StyleCoverResponse(
        style_template_id=result.template_id,
        cover_asset_id=result.cover_asset_id,
        content_hash=result.content_hash,
        width=result.width,
        height=result.height,
        byte_size=result.byte_size,
        created=result.created,
    )


@router.delete(
    "/api/v1/platform/style-templates/{template_id}/cover",
    status_code=status.HTTP_204_NO_CONTENT,
)
def clear_style_cover(
    template_id: str,
    svc: Annotated[StyleCoverService, Depends(_get_cover_service)],
    subject: Annotated[
        CurrentSubject, Depends(require_platform_permission("platform:style:manage"))
    ],
    if_match: Annotated[str | None, Header()] = None,
) -> Response:
    # If-Match 携带当前 cover content hash 作为 CAS 前置条件；缺失按 422 处理
    if if_match is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="缺少 If-Match（当前封面 content hash）",
        )
    try:
        svc.clear_cover(
            style_template_id=template_id,
            expected_cover_content_hash=if_match,
            identity_user_id=subject.identity_user_id,
            client_id=subject.client_id,
            client_type=subject.client_type,
            trace_id=_trace_id(),
        )
    except StyleCoverNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleCoverConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": "style_cover_conflict", "message": str(exc)},
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
