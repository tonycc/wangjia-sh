from __future__ import annotations

import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.outbound_url import UnsafeOutboundUrlError
from app.core.runtime_config import MANAGED_CONFIG, get_effective_config, invalidate_cache
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import get_db_session
from app.domains.admin.schemas import (
    AdminAiProviderConfig,
    AdminFeatureFlagsConfig,
    AdminKujialeConfig,
    AdminQuotaConfig,
    AdminRenderingConfig,
    AdminWechatConfig,
    DashboardSummary,
    ProviderConnectionTestResult,
    ResetConfigFieldsRequest,
    UpdateAdminAiProviderConfigRequest,
    UpdateAdminFeatureFlagsConfigRequest,
    UpdateAdminKujialeConfigRequest,
    UpdateAdminQuotaConfigRequest,
    UpdateAdminRenderingConfigRequest,
    UpdateAdminWechatConfigRequest,
)
from app.domains.floorplans.service import FloorPlanService
from app.domains.identity.dependencies import CurrentSubject, require_module, require_permission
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
from app.domains.rendering.schemas import RenderJob
from app.domains.rendering.service import (
    RenderJobNotFoundError,
    RenderJobService,
)
from app.domains.styles.schemas import StyleTemplate, UpdateStyleTemplateRequest
from app.domains.styles.service import StyleTemplateNotFoundError, StyleTemplateService
from app.domains.users.schemas import CurrentUser, UserDetail
from app.domains.users.service import UserNotFoundError, UserService
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.factory import ALI_GENERATION_PATH
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.workers.tasks import CeleryRenderJobQueue

router = APIRouter(tags=["admin"])


def _get_render_service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RenderJobService:
    return RenderJobService(
        db_session=db,
        floorplan_service=FloorPlanService(
            db_session=db,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db),
            storage=build_storage(settings),
        ),
        quota_service=QuotaService(
            db_session=db, daily_limit=get_effective_config(db).daily_free_quota
        ),
        queue=CeleryRenderJobQueue(),
    )


def _get_lead_service(db: Annotated[Session, Depends(get_db_session)]) -> LeadService:
    return LeadService(db_session=db)


def _get_user_service(db: Annotated[Session, Depends(get_db_session)]) -> UserService:
    return UserService(db_session=db)


def _get_style_service(db: Annotated[Session, Depends(get_db_session)]) -> StyleTemplateService:
    return StyleTemplateService(db_session=db)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/dashboard/summary", response_model=DashboardSummary)
def get_dashboard_summary(
    db: Annotated[Session, Depends(get_db_session)],
    render_svc: Annotated[RenderJobService, Depends(_get_render_service)],
    lead_svc: Annotated[LeadService, Depends(_get_lead_service)],
    style_svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> list[RenderJob]:
    return svc.list_admin_render_jobs()


@router.get("/api/v1/admin/render-jobs/{job_id}", response_model=RenderJob)
def get_admin_render_job(
    job_id: str,
    svc: Annotated[RenderJobService, Depends(_get_render_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> RenderJob:
    try:
        return svc.get_admin_render_job(job_id)
    except RenderJobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/users", response_model=list[CurrentUser])
def list_users(
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
) -> list[CurrentUser]:
    return svc.list_users()


@router.get("/api/v1/admin/users/{user_id}", response_model=UserDetail)
def get_user_detail(
    user_id: str,
    svc: Annotated[UserService, Depends(_get_user_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("ops"))],
    lead_status: Annotated[str | None, Query(alias="status")] = None,
) -> list[ConsultLead]:
    return svc.list_admin_leads(status=lead_status)


@router.get("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
def get_admin_lead(
    lead_id: str,
    svc: Annotated[LeadService, Depends(_get_lead_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
            commit=False,
        )
    except LeadNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except EmptyLeadUpdateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="status or follow_up_note is required",
        ) from exc


# ---------------------------------------------------------------------------
# Style Templates (admin write)
# ---------------------------------------------------------------------------

@router.patch(
    "/api/v1/admin/style-templates/{template_id}",
    response_model=StyleTemplate,
)
def update_style_template(
    template_id: str,
    body: UpdateStyleTemplateRequest,
    svc: Annotated[StyleTemplateService, Depends(_get_style_service)],
    _subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> StyleTemplate:
    try:
        return svc.update_template(template_id, body, commit=False)
    except StyleTemplateNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc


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
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
    if patch:
        _upsert_config(db, subject.tenant_id, "rendering", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    return get_rendering_config(db=db, settings=settings, subject=subject)


# ---------------------------------------------------------------------------
# Config - Feature Flags
# ---------------------------------------------------------------------------

@router.get("/api/v1/admin/config/feature-flags", response_model=AdminFeatureFlagsConfig)
def get_feature_flags_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
    return get_feature_flags_config(db=db, settings=settings, subject=subject)


# ---------------------------------------------------------------------------
# Config - AI Providers
# ---------------------------------------------------------------------------

_AI_FIELDS = [
    "ai_render_provider",
    "openai_base_url",
    "openai_image_model",
    "openai_image_size",
    "openai_image_quality",
    "openai_image_output_format",
    "openai_request_timeout_seconds",
    "api_key",
    "wanxiang_endpoint",
    "wanxiang_model",
    "wanxiang_image_size",
    "wanxiang_request_timeout_seconds",
    "wanxiang_api_key",
]

def _customized_ai_fields(stored: dict | None) -> list[str]:
    return list(stored) if stored else []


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


def _build_ai_provider_response(stored: dict | None, settings: Settings) -> AdminAiProviderConfig:
    return AdminAiProviderConfig(
        ai_render_provider=(
            stored.get("ai_render_provider", settings.ai_render_provider)
            if stored else settings.ai_render_provider
        ),
        openai_base_url=(
            stored.get("openai_base_url", settings.openai_base_url)
            if stored else settings.openai_base_url
        ),
        openai_image_model=(
            stored.get("openai_image_model", settings.openai_image_model)
            if stored else settings.openai_image_model
        ),
        openai_image_size=(
            stored.get("openai_image_size", settings.openai_image_size)
            if stored else settings.openai_image_size
        ),
        openai_image_quality=(
            stored.get("openai_image_quality", settings.openai_image_quality)
            if stored else settings.openai_image_quality
        ),
        openai_image_output_format=(
            stored.get("openai_image_output_format", settings.openai_image_output_format)
            if stored else settings.openai_image_output_format
        ),
        openai_request_timeout_seconds=(
            stored.get(
                "openai_request_timeout_seconds",
                int(settings.openai_request_timeout_seconds),
            )
            if stored else int(settings.openai_request_timeout_seconds)
        ),
        api_key_configured=(
            bool(stored.get("openai_api_key")) if stored else bool(settings.openai_api_key)
        ),
        api_key_masked=_mask_secret(
            _decrypt_stored(stored, "openai_api_key") or settings.openai_api_key
        ),
        wanxiang_endpoint=(
            stored.get("wanxiang_endpoint", settings.wanxiang_endpoint)
            if stored else settings.wanxiang_endpoint
        ),
        wanxiang_model=(
            stored.get("wanxiang_model", settings.wanxiang_model)
            if stored else settings.wanxiang_model
        ),
        wanxiang_image_size=(
            stored.get("wanxiang_image_size", settings.wanxiang_image_size)
            if stored else settings.wanxiang_image_size
        ),
        wanxiang_request_timeout_seconds=(
            int(stored.get("wanxiang_request_timeout_seconds",
                           int(settings.wanxiang_request_timeout_seconds)))
            if stored else int(settings.wanxiang_request_timeout_seconds)
        ),
        wanxiang_api_key_configured=(
            bool(stored.get("wanxiang_api_key")) if stored else bool(settings.wanxiang_api_key)
        ),
        wanxiang_api_key_masked=_mask_secret(
            _decrypt_stored(stored, "wanxiang_api_key") or settings.wanxiang_api_key
        ),
        customized_fields=_customized_ai_fields(stored),
    )


@router.get("/api/v1/admin/config/ai-providers", response_model=AdminAiProviderConfig)
def get_ai_provider_config(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminAiProviderConfig:
    stored = _get_stored_config(db, subject.tenant_id, "ai_providers")
    return _build_ai_provider_response(stored, settings)


@router.patch("/api/v1/admin/config/ai-providers", response_model=AdminAiProviderConfig)
def update_ai_provider_config(
    body: UpdateAdminAiProviderConfigRequest,
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> AdminAiProviderConfig:
    patch: dict = {}
    if body.ai_render_provider is not None:
        if body.ai_render_provider not in ("openai", "wanxiang"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="ai_render_provider must be 'openai' or 'wanxiang'",
            )
        patch["ai_render_provider"] = body.ai_render_provider
    if body.openai_base_url is not None:
        patch["openai_base_url"] = body.openai_base_url
    if body.openai_image_model is not None:
        patch["openai_image_model"] = body.openai_image_model
    if body.openai_image_size is not None:
        patch["openai_image_size"] = body.openai_image_size
    if body.openai_image_quality is not None:
        patch["openai_image_quality"] = body.openai_image_quality
    if body.openai_image_output_format is not None:
        patch["openai_image_output_format"] = body.openai_image_output_format
    if body.openai_request_timeout_seconds is not None:
        patch["openai_request_timeout_seconds"] = body.openai_request_timeout_seconds
    if body.api_key is not None and body.api_key != "":
        patch["openai_api_key"] = secret_crypto.encrypt(body.api_key)
    if body.wanxiang_endpoint is not None:
        patch["wanxiang_endpoint"] = body.wanxiang_endpoint
    if body.wanxiang_model is not None:
        patch["wanxiang_model"] = body.wanxiang_model
    if body.wanxiang_image_size is not None:
        patch["wanxiang_image_size"] = body.wanxiang_image_size
    if body.wanxiang_request_timeout_seconds is not None:
        patch["wanxiang_request_timeout_seconds"] = body.wanxiang_request_timeout_seconds
    if body.wanxiang_api_key is not None and body.wanxiang_api_key != "":
        patch["wanxiang_api_key"] = secret_crypto.encrypt(body.wanxiang_api_key)
    if patch:
        _upsert_config(db, subject.tenant_id, "ai_providers", patch, subject.identity_user_id)
        invalidate_cache(subject.tenant_id)
    stored = _get_stored_config(db, subject.tenant_id, "ai_providers")
    return _build_ai_provider_response(stored, settings)


def _probe_ai_provider(cfg: Settings) -> ProviderConnectionTestResult:
    """对生效供应商发起一次最小鉴权请求(列模型),验证密钥是否真的可用。"""
    if cfg.ai_render_provider == "wanxiang":
        provider, key = "wanxiang", cfg.wanxiang_api_key
        url = cfg.wanxiang_endpoint.rstrip("/") + "/compatible-mode/v1/models"
    else:
        provider, key = "openai", cfg.openai_api_key
        url = cfg.openai_base_url.rstrip("/") + "/models"
    if not key:
        return ProviderConnectionTestResult(provider=provider, success=False, message="未配置密钥")
    try:
        resp = httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=10.0)
    except httpx.HTTPError as error:
        return ProviderConnectionTestResult(
            provider=provider, success=False, message=f"无法连接:{error.__class__.__name__}"
        )
    if resp.is_success:
        if provider == "wanxiang":
            try:
                payload = resp.json()
            except ValueError:
                return ProviderConnectionTestResult(
                    provider=provider,
                    success=False,
                    message="基础连接成功，但模型列表响应无法解析",
                )
            items = payload.get("data", []) if isinstance(payload, dict) else []
            model_ids = {
                str(item.get("id"))
                for item in items
                if isinstance(item, dict) and item.get("id")
            }
            if cfg.wanxiang_model not in model_ids:
                return ProviderConnectionTestResult(
                    provider=provider,
                    success=False,
                    message=f"基础连接成功，但未发现已配置模型 {cfg.wanxiang_model}",
                )
            return ProviderConnectionTestResult(
                provider=provider,
                success=True,
                message=(
                    f"基础连接成功，已识别 {cfg.wanxiang_model}；"
                    "未验证图片生成权限"
                ),
            )
        return ProviderConnectionTestResult(
            provider=provider, success=True, message="连接成功,密钥有效"
        )
    if resp.status_code in (401, 403):
        return ProviderConnectionTestResult(
            provider=provider, success=False, message=f"密钥被拒绝(HTTP {resp.status_code})"
        )
    return ProviderConnectionTestResult(
        provider=provider, success=False, message=f"连接异常(HTTP {resp.status_code})"
    )


@router.post("/api/v1/admin/config/ai-providers/test", response_model=ProviderConnectionTestResult)
def test_ai_provider_config(
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> ProviderConnectionTestResult:
    return _probe_ai_provider(get_effective_config(db, subject.tenant_id))


def _probe_wanxiang_generation(cfg: Settings) -> ProviderConnectionTestResult:
    if cfg.ai_render_provider != "wanxiang":
        return ProviderConnectionTestResult(
            provider=cfg.ai_render_provider,
            success=False,
            message="实际生成测试当前仅支持万相",
        )
    if not cfg.wanxiang_api_key:
        return ProviderConnectionTestResult(
            provider="wanxiang",
            success=False,
            message="未配置万相密钥",
        )

    adapter = AliMultimodalRenderAdapter(
        api_key=cfg.wanxiang_api_key,
        endpoint_url=f"{cfg.wanxiang_endpoint.rstrip('/')}{ALI_GENERATION_PATH}",
        model=cfg.wanxiang_model,
        size="1K",
        timeout_seconds=cfg.wanxiang_request_timeout_seconds,
    )
    try:
        adapter.render_scene(
            AiRenderRequest(
                job_id="admin-config-generation-test",
                scene_id=str(uuid.uuid4()),
                room_type="配置检测",
                style_code="test",
                prompt="生成一张简洁的室内空间测试图",
            )
        )
    except (AiRenderError, UnsafeOutboundUrlError):
        return ProviderConnectionTestResult(
            provider="wanxiang",
            success=False,
            message="实际生成失败：AI 渲染请求失败",
        )
    finally:
        adapter.close()

    return ProviderConnectionTestResult(
        provider="wanxiang",
        success=True,
        message=f"实际生成成功，{cfg.wanxiang_model} 图片生成权限可用",
    )


@router.post(
    "/api/v1/admin/config/ai-providers/test-generation",
    response_model=ProviderConnectionTestResult,
)
def test_ai_provider_generation_config(
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:config:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> ProviderConnectionTestResult:
    return _probe_wanxiang_generation(get_effective_config(db, subject.tenant_id))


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
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
    subject: Annotated[CurrentSubject, Depends(require_permission("admin:read"))],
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
