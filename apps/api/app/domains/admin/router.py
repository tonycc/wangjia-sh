from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.runtime_config import MANAGED_CONFIG, get_effective_config, invalidate_cache
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.admin.schemas import (
    AdminFeatureFlagsConfig,
    AdminKujialeConfig,
    AdminQuotaConfig,
    AdminRenderingConfig,
    AdminSmsConfig,
    AdminWechatConfig,
    DashboardSummary,
    ProviderConnectionTestResult,
    ResetConfigFieldsRequest,
    UpdateAdminFeatureFlagsConfigRequest,
    UpdateAdminKujialeConfigRequest,
    UpdateAdminQuotaConfigRequest,
    UpdateAdminRenderingConfigRequest,
    UpdateAdminSmsConfigRequest,
    UpdateAdminWechatConfigRequest,
)
from app.domains.floorplans.service import FloorPlanService
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_any_permission,
    require_module,
    require_permission,
    require_subject,
)
from app.domains.leads.schemas import (
    ConsultLead,
    ConsultLeadDetail,
    UpdateConsultLeadRequest,
)
from app.domains.leads.service import (
    EmptyLeadUpdateError,
    LeadNotFoundError,
    LeadService,
)
from app.domains.quotas.service import QuotaService
from app.domains.rendering.schemas import AdminRenderJobDetail, RenderJob
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
)
from app.domains.styles.reference_service import (
    StyleReferenceAssetConflictError,
    StyleReferenceAssetNotFoundError,
    StyleReferenceAssetService,
    StyleReferenceAssetValidationError,
)
from app.domains.styles.schemas import (
    CreateStyleReferenceAssetRequest,
    CreateStyleTemplateRequest,
    StyleReferenceAsset,
    StyleTemplate,
    StyleTemplateOption,
    UpdateStyleReferenceAssetRequest,
    UpdateStyleTemplateRequest,
)
from app.domains.styles.service import (
    StyleTemplateBaseNotFoundError,
    StyleTemplateCodeConflictError,
    StyleTemplateNotFoundError,
    StyleTemplateService,
)
from app.domains.styles.style_kit import StyleKitError
from app.domains.users.schemas import CurrentUser, UserDetail, UserPage, UserSearchRequest
from app.domains.users.service import UserNotFoundError, UserService
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import LazyKujialeAdapter, build_kujiale_adapter
from app.workers.tasks import CeleryRenderJobQueue

_RENDER_JOB_READ = require_any_permission("render:job:read", "admin:read")
_ADMIN_USER_READ = require_any_permission("admin:user:read", "admin:read")
_LEAD_READ = require_any_permission("admin:leads:write", "admin:read")
_CONFIG_READ = require_any_permission("admin:config:write", "admin:read")

router = APIRouter(tags=["admin"])


def _get_render_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RenderJobService:
    # 懒构建:admin dashboard/列表/详情从不触 adapter;kujiale 错配不应炸掉这些端点。
    cfg = get_effective_config(db)
    storage = build_storage(settings)
    return RenderJobService(
        db_session=db,
        floorplan_service=FloorPlanService(
            db_session=db,
            adapter=LazyKujialeAdapter(lambda: build_kujiale_adapter(cfg)),
            cache=KujialeCache(db),
            storage=storage,
        ),
        quota_service=QuotaService(
            db_session=db, daily_limit=get_effective_config(db).daily_free_quota
        ),
        queue=CeleryRenderJobQueue(),
        scene_max_retries=settings.render_scene_max_retries,
        storage=storage,
    )


def _get_lead_service(db: Annotated[Session, Depends(get_db_session)]) -> LeadService:
    return LeadService(db_session=db)


def _get_user_service(db: Annotated[Session, Depends(get_db_session)]) -> UserService:
    return UserService(db_session=db)


def _get_style_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StyleTemplateService:
    return StyleTemplateService(db_session=db, storage=build_storage(settings))


def _get_style_reference_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StyleReferenceAssetService:
    return StyleReferenceAssetService(
        db_session=db,
        storage=build_storage(settings),
    )


def deny_global_style_write(
    _subject: Annotated[CurrentSubject, Depends(require_subject)],
) -> None:
    """P0 权限止血：全局 StyleTemplate 与封面写操作对所有 HTTP subject fail-closed。

    平台管理入口由 STYLE-COVER-001-P1 的 platform scope API 提供；此处统一拒绝，
    禁止 tenant subject 修改全局目录，也避免在 P1 前暴露半成品写入口。
    应用启动 seed 等内部流程直接调用 service，不经过本 HTTP 边界，不受影响。
    """
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "GLOBAL_STYLE_WRITE_REQUIRES_PLATFORM",
            "message": "全局风格模板与封面由平台统一管理，平台入口将在后续版本提供",
        },
    )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/dashboard/summary", response_model=DashboardSummary)
def get_dashboard_summary(
    db: Annotated[Session, Depends(get_db_session)],
    render_svc: Annotated[RenderJobService, Depends(_get_render_service)],
    lead_svc: Annotated[LeadService, Depends(_get_lead_service)],
    style_svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[
        CurrentSubject,
        Depends(require_permission("analytics:dashboard:read")),
    ],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> DashboardSummary:
    task_rows = db.execute(
        select(db_models.RenderJob.status, func.count())
        .group_by(db_models.RenderJob.status)
    ).all()
    task_counts = {row[0]: row[1] for row in task_rows}

    failed_scene_count = db.scalar(
        select(func.count()).select_from(db_models.RenderScene)
        .where(db_models.RenderScene.status == "FAILED")
    ) or 0

    lead_rows = db.execute(
        select(db_models.ConsultLead.status, func.count())
        .group_by(db_models.ConsultLead.status)
    ).all()
    lead_counts = {row[0]: row[1] for row in lead_rows}

    enabled_style_count = len(style_svc.list_enabled_templates())

    recent_jobs = render_svc.list_admin_render_jobs()[:5]
    recent_leads = lead_svc.list_admin_leads()[:5]

    return DashboardSummary(
        task_counts=task_counts,
        failed_scene_count=failed_scene_count,
        enabled_style_count=enabled_style_count,
        lead_counts=lead_counts,
        api_health={"status": "ok", "message": "API is running"},
        recent_render_jobs=recent_jobs,
        recent_leads=recent_leads,
    )


# ---------------------------------------------------------------------------
# Render Jobs
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/render-jobs", response_model=list[RenderJob])
def list_admin_render_jobs(
    svc: Annotated[RenderJobService, Depends(_get_render_service)],
    _subject: Annotated[CurrentSubject, Depends(_RENDER_JOB_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> list[RenderJob]:
    return svc.list_admin_render_jobs()


@router.get("/api/v1/admin/render-jobs/{job_id}", response_model=AdminRenderJobDetail)
def get_admin_render_job(
    job_id: str,
    svc: Annotated[RenderJobService, Depends(_get_render_service)],
    _subject: Annotated[CurrentSubject, Depends(_RENDER_JOB_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminRenderJobDetail:
    try:
        return svc.get_admin_render_job(job_id)
    except RenderJobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

# 已由 /users/search 取代；保留一个版本，供已打开的旧页面使用。
@router.get("/api/v1/admin/users", response_model=list[CurrentUser], deprecated=True)
def list_users(
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(_ADMIN_USER_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
) -> list[CurrentUser]:
    return svc.list_users()


# 关键字可能是完整手机号，放在正文里才不会写进访问日志。
@router.post("/api/v1/admin/users/search", response_model=UserPage)
def search_users(
    payload: UserSearchRequest,
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(_ADMIN_USER_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
) -> UserPage:
    return svc.search_users(
        keyword=payload.keyword, page=payload.page, page_size=payload.page_size
    )


@router.get("/api/v1/admin/users/{user_id}", response_model=UserDetail)
def get_user_detail(
    user_id: str,
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(_ADMIN_USER_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
) -> UserDetail:
    try:
        return svc.get_user_detail(user_id)
    except UserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/leads", response_model=list[ConsultLead])
def list_admin_leads(
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    _subject: Annotated[CurrentSubject, Depends(_LEAD_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
    lead_status: Annotated[str | None, Query(alias="status")] = None,
) -> list[ConsultLead]:
    return svc.list_admin_leads(status=lead_status)


@router.get("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def get_admin_lead(
    lead_id: str,
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    _subject: Annotated[CurrentSubject, Depends(_LEAD_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
) -> ConsultLeadDetail:
    try:
        return svc.get_admin_lead(lead_id)
    except LeadNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


@router.patch("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def update_admin_lead(
    lead_id: str,
    body: UpdateConsultLeadRequest,
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:leads:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
) -> ConsultLeadDetail:
    try:
        return svc.update_admin_lead(
            lead_id,
            status=body.status,
            follow_up_note=body.follow_up_note,
            operator_id=subject.identity_user_id,
            tenant_id=subject.tenant_id,
            commit=False,
        )
    except LeadNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except EmptyLeadUpdateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="status or follow_up_note is required",
        ) from exc


# ---------------------------------------------------------------------------
# Style Templates (admin write)
# ---------------------------------------------------------------------------

@router.get(
    "/api/v1/admin/style-templates",
    response_model=list[StyleTemplate],
)
def list_style_templates(
    svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("style:manage"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> list[StyleTemplate]:
    return svc.list_all_templates()


@router.get(
    "/api/v1/admin/style-templates/options",
    response_model=list[StyleTemplateOption],
)
def list_style_template_options(
    svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[CurrentSubject, Depends(require_subject)],
) -> list[StyleTemplateOption]:
    # 供线索、设计资产等页面做风格下拉/筛选：仅认证即可，返回全量（含禁用）。
    return [
        StyleTemplateOption(id=t.id, code=t.code, name=t.name, enabled=t.enabled)
        for t in svc.list_all_templates()
    ]


@router.post(
    "/api/v1/admin/style-templates",
    response_model=StyleTemplate,
    status_code=status.HTTP_201_CREATED,
)
def create_style_template(
    body: CreateStyleTemplateRequest,
    svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _deny: Annotated[None, Depends(deny_global_style_write)],
) -> StyleTemplate:
    try:
        return svc.create_template(body, commit=False)
    except StyleTemplateCodeConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"风格 code 已存在: {exc}",
        ) from exc
    except StyleTemplateBaseNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"基底模板不存在: {exc}",
        ) from exc
    except StyleKitError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"StyleKit 配置无效: {exc}",
        ) from exc


@router.patch(
    "/api/v1/admin/style-templates/{template_id}",
    response_model=StyleTemplate,
)
def update_style_template(
    template_id: str,
    body: UpdateStyleTemplateRequest,
    svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _deny: Annotated[None, Depends(deny_global_style_write)],
) -> StyleTemplate:
    try:
        return svc.update_template(template_id, body, commit=False)
    except StyleTemplateNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleKitError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"StyleKit 配置无效: {exc}",
        ) from exc


@router.get(
    "/api/v1/admin/style-templates/{template_id}/style-reference-assets",
    response_model=list[StyleReferenceAsset],
)
def list_style_reference_assets(
    template_id: str,
    svc: Annotated[
        StyleReferenceAssetService,
        Depends(_get_style_reference_service),
    ],
    subject: Annotated[CurrentSubject, Depends(require_permission("style:manage"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
    room_family: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int | None, Query(ge=1, le=200)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[StyleReferenceAsset]:
    try:
        return svc.list_assets(
            tenant_id=subject.tenant_id,
            style_template_id=template_id,
            room_family=room_family,
            limit=limit,
            offset=offset,
        )
    except StyleReferenceAssetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


@router.post(
    "/api/v1/admin/style-templates/{template_id}/style-reference-assets",
    response_model=StyleReferenceAsset,
    status_code=status.HTTP_201_CREATED,
)
def create_style_reference_asset(
    template_id: str,
    body: CreateStyleReferenceAssetRequest,
    svc: Annotated[
        StyleReferenceAssetService,
        Depends(_get_style_reference_service),
    ],
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("style:manage")),
    ],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> StyleReferenceAsset:
    try:
        return svc.create_asset(
            tenant_id=subject.tenant_id,
            style_template_id=template_id,
            request=body,
            created_by_identity_user_id=subject.identity_user_id,
        )
    except StyleReferenceAssetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleReferenceAssetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except StyleReferenceAssetConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/api/v1/admin/style-reference-assets/{asset_id}",
    response_model=StyleReferenceAsset,
)
def update_style_reference_asset(
    asset_id: str,
    body: UpdateStyleReferenceAssetRequest,
    svc: Annotated[
        StyleReferenceAssetService,
        Depends(_get_style_reference_service),
    ],
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("style:manage")),
    ],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> StyleReferenceAsset:
    try:
        return svc.update_asset(
            tenant_id=subject.tenant_id,
            asset_id=asset_id,
            request=body,
        )
    except StyleReferenceAssetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleReferenceAssetConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.delete(
    "/api/v1/admin/style-reference-assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_style_reference_asset(
    asset_id: str,
    svc: Annotated[
        StyleReferenceAssetService,
        Depends(_get_style_reference_service),
    ],
    subject: Annotated[
        CurrentSubject,
        Depends(require_permission("style:manage")),
    ],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> None:
    try:
        svc.delete_asset(tenant_id=subject.tenant_id, asset_id=asset_id)
    except StyleReferenceAssetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except StyleReferenceAssetConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------

def _get_stored_config(db: Session, tenant_id: str, key: str) -> dict | None:
    row = db.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == key,
        )
    )
    return row.value_json if row else None


def _upsert_config(
    db: Session,
    tenant_id: str,
    key: str,
    value: dict,
    updated_by: str,
) -> dict:
    row = db.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == key,
        )
    )
    if row:
        merged = {**row.value_json, **value}
        row.value_json = merged
        row.updated_by_identity_user_id = updated_by
    else:
        row = db_models.AdminConfig(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            key=key,
            value_json=value,
            updated_by_identity_user_id=updated_by,
        )
        db.add(row)
    db.flush()
    return row.value_json


# ---------------------------------------------------------------------------
# Config - Quota
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/config/quota", response_model=AdminQuotaConfig)
def get_quota_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(_CONFIG_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminQuotaConfig:
    stored = _get_stored_config(db, subject.tenant_id, "quota")
    daily = (
        stored.get("daily_free_quota", settings.daily_free_quota)
        if stored else settings.daily_free_quota
    )
    return AdminQuotaConfig(
        daily_free_quota=daily,
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.patch("/api/v1/admin/config/quota", response_model=AdminQuotaConfig)
def update_quota_config(
    body: UpdateAdminQuotaConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminQuotaConfig:
    patch: dict = {}
    if body.daily_free_quota is not None:
        patch["daily_free_quota"] = body.daily_free_quota
    if not patch:
        stored = _get_stored_config(db, subject.tenant_id, "quota")
        daily = (
            stored.get("daily_free_quota", settings.daily_free_quota)
            if stored else settings.daily_free_quota
        )
        return AdminQuotaConfig(
        daily_free_quota=daily,
        customized_fields=list(stored.keys()) if stored else [],
    )
    merged = _upsert_config(db, subject.tenant_id, "quota", patch, subject.identity_user_id)
    invalidate_cache(subject.tenant_id)
    return AdminQuotaConfig(
        daily_free_quota=merged["daily_free_quota"],
        customized_fields=list(merged.keys()),
    )


# ---------------------------------------------------------------------------
# Config - Rendering
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/config/rendering", response_model=AdminRenderingConfig)
def get_rendering_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(_CONFIG_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminRenderingConfig:
    stored = _get_stored_config(db, subject.tenant_id, "rendering")
    return AdminRenderingConfig(
        render_job_queue_backend=settings.render_job_queue_backend,
        render_job_expire_after_minutes=(
            stored.get("render_job_expire_after_minutes", settings.render_job_expire_after_minutes)
            if stored else settings.render_job_expire_after_minutes
        ),
        render_job_expiry_check_interval_seconds=(
            stored.get(
                "render_job_expiry_check_interval_seconds",
                settings.render_job_expiry_check_interval_seconds,
            )
            if stored else settings.render_job_expiry_check_interval_seconds
        ),
        render_quality_model_name=(
            stored.get("render_quality_model_name", settings.render_quality_model_name)
            if stored else settings.render_quality_model_name
        ),
        render_quality_q0_mode="enforce",
        render_quality_q1_mode="enforce",
        render_quality_q2_mode=(
            stored.get("render_quality_q2_mode", settings.render_quality_q2_mode)
            if stored else settings.render_quality_q2_mode
        ),
        render_quality_q3_mode=(
            stored.get("render_quality_q3_mode", settings.render_quality_q3_mode)
            if stored else settings.render_quality_q3_mode
        ),
        render_style_reference_mode=(
            stored.get(
                "render_style_reference_mode",
                settings.render_style_reference_mode,
            )
            if stored else settings.render_style_reference_mode
        ),
        render_recovery_mode=(
            stored.get("render_recovery_mode", settings.render_recovery_mode)
            if stored else settings.render_recovery_mode
        ),
        render_recovery_policy_version=(
            stored.get("render_recovery_policy_version", settings.render_recovery_policy_version)
            if stored else settings.render_recovery_policy_version
        ),
        render_recovery_max_generation_attempts=(
            stored.get(
                "render_recovery_max_generation_attempts",
                settings.render_recovery_max_generation_attempts,
            )
            if stored else settings.render_recovery_max_generation_attempts
        ),
        render_recovery_max_repair_attempts=(
            stored.get(
                "render_recovery_max_repair_attempts",
                settings.render_recovery_max_repair_attempts,
            )
            if stored else settings.render_recovery_max_repair_attempts
        ),
        render_recovery_max_total_cost_fen=(
            stored.get(
                "render_recovery_max_total_cost_fen",
                settings.render_recovery_max_total_cost_fen,
            )
            if stored else settings.render_recovery_max_total_cost_fen
        ),
        render_recovery_deadline_seconds=(
            stored.get(
                "render_recovery_deadline_seconds",
                settings.render_recovery_deadline_seconds,
            )
            if stored else settings.render_recovery_deadline_seconds
        ),
        render_recovery_quality_admission_decision=(
            stored.get(
                "render_recovery_quality_admission_decision",
                settings.render_recovery_quality_admission_decision,
            )
            if stored else settings.render_recovery_quality_admission_decision
        ),
        render_recovery_quality_admission_record_hash=(
            stored.get(
                "render_recovery_quality_admission_record_hash",
                settings.render_recovery_quality_admission_record_hash,
            )
            if stored else settings.render_recovery_quality_admission_record_hash
        ),
        render_recovery_quality_policy_hash=(
            stored.get(
                "render_recovery_quality_policy_hash",
                settings.render_recovery_quality_policy_hash,
            )
            if stored else settings.render_recovery_quality_policy_hash
        ),
        render_recovery_quality_model_config_hash=(
            stored.get(
                "render_recovery_quality_model_config_hash",
                settings.render_recovery_quality_model_config_hash,
            )
            if stored else settings.render_recovery_quality_model_config_hash
        ),
        render_repair_model_name=(
            stored.get("render_repair_model_name", settings.render_repair_model_name)
            if stored else settings.render_repair_model_name
        ),
        render_backup_model_name=(
            stored.get("render_backup_model_name", settings.render_backup_model_name)
            if stored else settings.render_backup_model_name
        ),
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.patch("/api/v1/admin/config/rendering", response_model=AdminRenderingConfig)
def update_rendering_config(
    body: UpdateAdminRenderingConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminRenderingConfig:
    patch: dict = {}
    if body.render_job_expire_after_minutes is not None:
        patch["render_job_expire_after_minutes"] = body.render_job_expire_after_minutes
    if body.render_job_expiry_check_interval_seconds is not None:
        patch["render_job_expiry_check_interval_seconds"] = (
            body.render_job_expiry_check_interval_seconds
        )
    if body.render_quality_model_name is not None:
        patch["render_quality_model_name"] = body.render_quality_model_name
    for field in (
        "render_quality_q2_mode",
        "render_quality_q3_mode",
        "render_style_reference_mode",
        "render_recovery_mode",
        "render_recovery_policy_version",
        "render_recovery_max_generation_attempts",
        "render_recovery_max_repair_attempts",
        "render_recovery_max_total_cost_fen",
        "render_recovery_deadline_seconds",
        "render_recovery_quality_admission_decision",
        "render_recovery_quality_admission_record_hash",
        "render_recovery_quality_policy_hash",
        "render_recovery_quality_model_config_hash",
        "render_repair_model_name",
        "render_backup_model_name",
    ):
        value = getattr(body, field)
        if value is not None:
            patch[field] = value
    if patch:
        _upsert_config(db, subject.tenant_id, "rendering", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    # _module 仅为 DI 权限守卫,函数体内未用;直调时透传 subject 满足签名
    return get_rendering_config(db=db, settings=settings, subject=subject, _module=subject)


# ---------------------------------------------------------------------------
# Config - Feature Flags
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/config/feature-flags", response_model=AdminFeatureFlagsConfig)
def get_feature_flags_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(_CONFIG_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminFeatureFlagsConfig:
    stored = _get_stored_config(db, subject.tenant_id, "feature_flags")
    return AdminFeatureFlagsConfig(
        consult_lead_enabled=stored.get("consult_lead_enabled", True) if stored else True,
        render_retry_enabled=stored.get("render_retry_enabled", True) if stored else True,
        wechat_subscribe_message_enabled=(
            stored.get(
                "wechat_subscribe_message_enabled",
                settings.wechat_subscribe_message_enabled,
            )
            if stored else settings.wechat_subscribe_message_enabled
        ),
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.patch("/api/v1/admin/config/feature-flags", response_model=AdminFeatureFlagsConfig)
def update_feature_flags_config(
    body: UpdateAdminFeatureFlagsConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminFeatureFlagsConfig:
    patch: dict = {}
    if body.consult_lead_enabled is not None:
        patch["consult_lead_enabled"] = body.consult_lead_enabled
    if body.render_retry_enabled is not None:
        patch["render_retry_enabled"] = body.render_retry_enabled
    if body.wechat_subscribe_message_enabled is not None:
        patch["wechat_subscribe_message_enabled"] = body.wechat_subscribe_message_enabled
    if patch:
        _upsert_config(db, subject.tenant_id, "feature_flags", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    # _module 仅为 DI 权限守卫,函数体内未用;直调时透传 subject 满足签名
    return get_feature_flags_config(
        db=db, settings=settings, subject=subject, _module=subject
    )


def _mask_secret(value: str | None) -> str:
    """前 4 + 后 4，中间打码;太短则全打码,空则返回空串(=未配置)。"""
    if not value:
        return ""
    if len(value) <= 8:
        return "••••••••"
    return f"{value[:4]}••••{value[-4:]}"


def _decrypt_stored(stored: dict | None, key: str) -> str | None:
    raw = stored.get(key) if stored else None
    if not raw:
        return None
    try:
        return secret_crypto.decrypt(raw)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Config - Kujiale
# ---------------------------------------------------------------------------

def _build_kujiale_response(stored: dict | None, settings: Settings) -> AdminKujialeConfig:
    return AdminKujialeConfig(
        kujiale_mode=(
            stored.get("kujiale_mode", settings.kujiale_mode)
            if stored else settings.kujiale_mode
        ),
        app_key_configured=bool(stored.get("kujiale_app_key")) if stored else False,
        app_key_masked=_mask_secret(_decrypt_stored(stored, "kujiale_app_key")),
        app_secret_configured=bool(stored.get("kujiale_app_secret")) if stored else False,
        app_secret_masked=_mask_secret(_decrypt_stored(stored, "kujiale_app_secret")),
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.get("/api/v1/admin/config/kujiale", response_model=AdminKujialeConfig)
def get_kujiale_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(_CONFIG_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminKujialeConfig:
    stored = _get_stored_config(db, subject.tenant_id, "kujiale")
    return _build_kujiale_response(stored, settings)


@router.patch("/api/v1/admin/config/kujiale", response_model=AdminKujialeConfig)
def update_kujiale_config(
    body: UpdateAdminKujialeConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminKujialeConfig:
    patch: dict = {}
    if body.kujiale_mode is not None:
        patch["kujiale_mode"] = body.kujiale_mode
    if body.app_key is not None and body.app_key != "":
        patch["kujiale_app_key"] = secret_crypto.encrypt(body.app_key)
    if body.app_secret is not None and body.app_secret != "":
        patch["kujiale_app_secret"] = secret_crypto.encrypt(body.app_secret)
    if patch:
        _upsert_config(db, subject.tenant_id, "kujiale", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    stored = _get_stored_config(db, subject.tenant_id, "kujiale")
    return _build_kujiale_response(stored, settings)


@router.post("/api/v1/admin/config/kujiale/test", response_model=ProviderConnectionTestResult)
def test_kujiale_config(
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> ProviderConnectionTestResult:
    return ProviderConnectionTestResult(
        provider="kujiale",
        success=True,
        message="Connection test not yet implemented — check credentials manually.",
    )


# ---------------------------------------------------------------------------
# Config - WeChat
# ---------------------------------------------------------------------------

def _build_wechat_response(stored: dict | None, settings: Settings) -> AdminWechatConfig:
    return AdminWechatConfig(
        wechat_app_id=(
            stored.get("wechat_app_id", settings.wechat_app_id)
            if stored else settings.wechat_app_id
        ),
        wechat_subscribe_template_render_done=(
            stored.get(
                "wechat_subscribe_template_render_done",
                settings.wechat_subscribe_template_render_done,
            )
            if stored else settings.wechat_subscribe_template_render_done
        ),
        app_secret_configured=(
            bool(stored.get("wechat_app_secret")) if stored else bool(settings.wechat_app_secret)
        ),
        app_secret_masked=_mask_secret(
            _decrypt_stored(stored, "wechat_app_secret") or settings.wechat_app_secret
        ),
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.get("/api/v1/admin/config/wechat", response_model=AdminWechatConfig)
def get_wechat_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(_CONFIG_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminWechatConfig:
    stored = _get_stored_config(db, subject.tenant_id, "wechat")
    return _build_wechat_response(stored, settings)


@router.patch("/api/v1/admin/config/wechat", response_model=AdminWechatConfig)
def update_wechat_config(
    body: UpdateAdminWechatConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminWechatConfig:
    patch: dict = {}
    if body.wechat_app_id is not None:
        patch["wechat_app_id"] = body.wechat_app_id
    if body.wechat_subscribe_template_render_done is not None:
        patch["wechat_subscribe_template_render_done"] = (
            body.wechat_subscribe_template_render_done
        )
    if body.wechat_app_secret is not None and body.wechat_app_secret != "":
        patch["wechat_app_secret"] = secret_crypto.encrypt(body.wechat_app_secret)
    if patch:
        _upsert_config(db, subject.tenant_id, "wechat", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    stored = _get_stored_config(db, subject.tenant_id, "wechat")
    return _build_wechat_response(stored, settings)


# ---------------------------------------------------------------------------
# Config - SMS (Plan Web 短信与人机验证)
# ---------------------------------------------------------------------------

def _build_sms_response(stored: dict | None, settings: Settings) -> AdminSmsConfig:
    secret_id = (
        _decrypt_stored(stored, "plan_web_tencent_secret_id")
        or settings.plan_web_tencent_secret_id
    )
    secret_key = (
        _decrypt_stored(stored, "plan_web_tencent_secret_key")
        or settings.plan_web_tencent_secret_key
    )
    captcha_secret = (
        _decrypt_stored(stored, "plan_web_captcha_app_secret_key")
        or settings.plan_web_captcha_app_secret_key
    )
    return AdminSmsConfig(
        plan_web_enabled=(
            bool(stored.get("plan_web_enabled", settings.plan_web_enabled))
            if stored else settings.plan_web_enabled
        ),
        plan_web_sms_daily_limit=(
            int(stored.get("plan_web_sms_daily_limit", settings.plan_web_sms_daily_limit))
            if stored else settings.plan_web_sms_daily_limit
        ),
        plan_web_sms_region=(
            stored.get("plan_web_sms_region", settings.plan_web_sms_region)
            if stored else settings.plan_web_sms_region
        ),
        plan_web_sms_sdk_app_id=(
            stored.get("plan_web_sms_sdk_app_id", settings.plan_web_sms_sdk_app_id)
            if stored else settings.plan_web_sms_sdk_app_id
        ),
        plan_web_sms_sign_name=(
            stored.get("plan_web_sms_sign_name", settings.plan_web_sms_sign_name)
            if stored else settings.plan_web_sms_sign_name
        ),
        plan_web_sms_template_id=(
            stored.get("plan_web_sms_template_id", settings.plan_web_sms_template_id)
            if stored else settings.plan_web_sms_template_id
        ),
        plan_web_captcha_app_id=(
            stored.get("plan_web_captcha_app_id", settings.plan_web_captcha_app_id)
            if stored else settings.plan_web_captcha_app_id
        ),
        tencent_secret_id_configured=bool(secret_id),
        tencent_secret_id_masked=_mask_secret(secret_id),
        tencent_secret_key_configured=bool(secret_key),
        tencent_secret_key_masked=_mask_secret(secret_key),
        captcha_app_secret_key_configured=bool(captcha_secret),
        captcha_app_secret_key_masked=_mask_secret(captcha_secret),
        customized_fields=list(stored.keys()) if stored else [],
    )


@router.get("/api/v1/admin/config/sms", response_model=AdminSmsConfig)
def get_sms_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(_CONFIG_READ)],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminSmsConfig:
    stored = _get_stored_config(db, subject.tenant_id, "sms")
    return _build_sms_response(stored, settings)


@router.patch("/api/v1/admin/config/sms", response_model=AdminSmsConfig)
def update_sms_config(
    body: UpdateAdminSmsConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> AdminSmsConfig:
    patch: dict = {}
    if body.plan_web_enabled is not None:
        patch["plan_web_enabled"] = body.plan_web_enabled
    if body.plan_web_sms_daily_limit is not None:
        patch["plan_web_sms_daily_limit"] = body.plan_web_sms_daily_limit
    if body.plan_web_sms_region is not None:
        patch["plan_web_sms_region"] = body.plan_web_sms_region.strip() or "ap-guangzhou"
    if body.plan_web_sms_sdk_app_id is not None:
        patch["plan_web_sms_sdk_app_id"] = body.plan_web_sms_sdk_app_id.strip() or None
    if body.plan_web_sms_sign_name is not None:
        patch["plan_web_sms_sign_name"] = body.plan_web_sms_sign_name.strip() or None
    if body.plan_web_sms_template_id is not None:
        patch["plan_web_sms_template_id"] = body.plan_web_sms_template_id.strip() or None
    if body.plan_web_captcha_app_id is not None:
        patch["plan_web_captcha_app_id"] = body.plan_web_captcha_app_id or None
    if (
        body.plan_web_tencent_secret_id is not None
        and body.plan_web_tencent_secret_id.strip() != ""
    ):
        patch["plan_web_tencent_secret_id"] = secret_crypto.encrypt(
            body.plan_web_tencent_secret_id.strip()
        )
    if (
        body.plan_web_tencent_secret_key is not None
        and body.plan_web_tencent_secret_key.strip() != ""
    ):
        patch["plan_web_tencent_secret_key"] = secret_crypto.encrypt(
            body.plan_web_tencent_secret_key.strip()
        )
    if (
        body.plan_web_captcha_app_secret_key is not None
        and body.plan_web_captcha_app_secret_key.strip() != ""
    ):
        patch["plan_web_captcha_app_secret_key"] = secret_crypto.encrypt(
            body.plan_web_captcha_app_secret_key.strip()
        )
    if patch:
        _upsert_config(db, subject.tenant_id, "sms", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    stored = _get_stored_config(db, subject.tenant_id, "sms")
    return _build_sms_response(stored, settings)


# ---------------------------------------------------------------------------
# Config - 重置/清除字段(回落到默认 / 清除已配置密钥)
# ---------------------------------------------------------------------------

@router.post("/api/v1/admin/config/{group}/reset")
def reset_config_fields(
    group: str,
    body: ResetConfigFieldsRequest,
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render", "ops"))],
) -> dict:
    group = group.replace("-", "_")  # 路径用连字符,配置键用下划线
    if group not in MANAGED_CONFIG:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    row = db.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == subject.tenant_id,
            db_models.AdminConfig.key == group,
        )
    )
    if row and row.value_json:
        drop = set(body.fields)
        row.value_json = {k: v for k, v in row.value_json.items() if k not in drop}
        row.updated_by_identity_user_id = subject.identity_user_id
        db.flush()
        invalidate_cache(subject.tenant_id)
    return {"ok": True}
