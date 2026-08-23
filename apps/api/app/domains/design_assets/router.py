from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.storage import build_design_model_storage
from app.db.session import get_db_session
from app.domains.design_assets.artifact_profiles import (
    derivation_profile_document,
    derivation_profile_hash,
)
from app.domains.design_assets.operations import (
    AssetOperationsError,
    DesignAssetOperationsService,
)
from app.domains.design_assets.schemas import (
    DesignAssetCreateRequest,
    DesignAssetDerivationJobView,
    DesignAssetDerivationProfileView,
    DesignAssetLifecycleRequest,
    DesignAssetOperationsDetail,
    DesignAssetOperationsView,
    DesignAssetReviewRequest,
    DesignAssetSemanticCategoryCatalogView,
    DesignAssetSemanticCategoryCreateRequest,
    DesignAssetSemanticCategoryUpdateRequest,
    DesignAssetSemanticCategoryView,
    DesignAssetSourceUploadCompletionRequest,
    DesignAssetSourceUploadIntentRequest,
    DesignAssetSourceUploadIntentView,
    DesignAssetUpdateRequest,
    DesignAssetVersionCreateRequest,
    DesignAssetVersionUpdateRequest,
)
from app.domains.design_assets.semantic_categories import (
    semantic_category_catalog_document,
)
from app.domains.identity.dependencies import CurrentSubject, require_module, require_permission
from app.workers.design_asset_tasks import CeleryDesignAssetDerivationQueue

router = APIRouter(prefix="/api/v1/admin/design-assets", tags=["admin-design-assets"])


def _service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DesignAssetOperationsService:
    return DesignAssetOperationsService(
        db,
        build_design_model_storage(settings),
        CeleryDesignAssetDerivationQueue(),
        derivation_max_attempts=settings.model_derivation_max_attempts,
    )


def _raise(error: AssetOperationsError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    ) from error


@router.get("", response_model=list[DesignAssetOperationsView])
def list_design_assets(
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
    keyword: str | None = Query(default=None),
    semantic_category: str | None = Query(default=None),
    asset_status: str | None = Query(default=None, alias="status"),
) -> list[DesignAssetOperationsView]:
    return svc.list_assets(
        tenant_id=subject.tenant_id or "",
        keyword=keyword,
        semantic_category=semantic_category,
        status=asset_status,
    )


@router.post("", response_model=DesignAssetOperationsDetail, status_code=status.HTTP_201_CREATED)
def create_design_asset(
    body: DesignAssetCreateRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.create_asset(
            tenant_id=subject.tenant_id or "",
            data=body,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.get("/derivation-profile", response_model=DesignAssetDerivationProfileView)
def get_design_asset_derivation_profile(
    _subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetDerivationProfileView:
    document = derivation_profile_document()
    return DesignAssetDerivationProfileView(
        **document,
        profile_hash=derivation_profile_hash(),
    )


@router.get(
    "/semantic-categories",
    response_model=DesignAssetSemanticCategoryCatalogView,
)
def get_design_asset_semantic_categories(
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetSemanticCategoryCatalogView:
    return DesignAssetSemanticCategoryCatalogView(
        **semantic_category_catalog_document(db, subject.tenant_id or "")
    )


@router.post(
    "/semantic-categories",
    response_model=DesignAssetSemanticCategoryView,
    status_code=status.HTTP_201_CREATED,
)
def create_design_asset_semantic_category(
    body: DesignAssetSemanticCategoryCreateRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetSemanticCategoryView:
    try:
        return DesignAssetSemanticCategoryView(
            **svc.create_semantic_category(
                tenant_id=subject.tenant_id or "",
                data=body,
                actor_id=subject.identity_user_id,
            )
        )
    except AssetOperationsError as error:
        _raise(error)


@router.patch(
    "/semantic-categories/{code}",
    response_model=DesignAssetSemanticCategoryView,
)
def update_design_asset_semantic_category(
    code: str,
    body: DesignAssetSemanticCategoryUpdateRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetSemanticCategoryView:
    try:
        return DesignAssetSemanticCategoryView(
            **svc.update_semantic_category(
                tenant_id=subject.tenant_id or "",
                code=code,
                data=body,
                actor_id=subject.identity_user_id,
            )
        )
    except AssetOperationsError as error:
        _raise(error)


@router.delete("/semantic-categories/{code}", status_code=status.HTTP_204_NO_CONTENT)
def delete_design_asset_semantic_category(
    code: str,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> None:
    try:
        svc.delete_semantic_category(
            tenant_id=subject.tenant_id or "",
            code=code,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_design_asset(
    asset_id: str,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> None:
    try:
        svc.delete_asset(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.get("/{asset_id}", response_model=DesignAssetOperationsDetail)
def get_design_asset(
    asset_id: str,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.get_asset(tenant_id=subject.tenant_id or "", asset_id=asset_id)
    except AssetOperationsError as error:
        _raise(error)


@router.patch("/{asset_id}", response_model=DesignAssetOperationsDetail)
def update_design_asset(
    asset_id: str,
    body: DesignAssetUpdateRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.update_asset(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            data=body,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post(
    "/{asset_id}/versions",
    response_model=DesignAssetOperationsDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_design_asset_version(
    asset_id: str,
    body: DesignAssetVersionCreateRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.create_version(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            data=body,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.patch("/{asset_id}/versions/{version_id}", response_model=DesignAssetOperationsDetail)
def update_design_asset_version(
    asset_id: str,
    version_id: str,
    body: DesignAssetVersionUpdateRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.update_version(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
            data=body,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post(
    "/{asset_id}/versions/{version_id}/source-upload-intents",
    response_model=DesignAssetSourceUploadIntentView,
    status_code=status.HTTP_201_CREATED,
)
def create_design_asset_source_upload_intent(
    asset_id: str,
    version_id: str,
    body: DesignAssetSourceUploadIntentRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetSourceUploadIntentView:
    try:
        return svc.create_source_upload_intent(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
            data=body,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post(
    "/{asset_id}/versions/{version_id}/source-upload-completions",
    response_model=DesignAssetOperationsDetail,
)
def complete_design_asset_source_upload(
    asset_id: str,
    version_id: str,
    body: DesignAssetSourceUploadCompletionRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.complete_source_upload(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
            upload_intent_id=body.upload_intent_id,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.get(
    "/{asset_id}/versions/{version_id}/derivation-jobs",
    response_model=list[DesignAssetDerivationJobView],
)
def list_design_asset_derivation_jobs(
    asset_id: str,
    version_id: str,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> list[DesignAssetDerivationJobView]:
    try:
        return svc.list_derivation_jobs(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post(
    "/{asset_id}/versions/{version_id}/derivation-jobs/{job_id}/retry",
    response_model=DesignAssetDerivationJobView,
)
def retry_design_asset_derivation_job(
    asset_id: str,
    version_id: str,
    job_id: str,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetDerivationJobView:
    try:
        return svc.retry_derivation_job(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
            job_id=job_id,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post(
    "/{asset_id}/versions/{version_id}/quality-reviews", response_model=DesignAssetOperationsDetail
)
def quality_review(
    asset_id: str,
    version_id: str,
    body: DesignAssetReviewRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:review"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.review(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
            review_type="quality",
            decision=body.decision,
            note=body.note,
            policy_version=body.policy_version,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post(
    "/{asset_id}/versions/{version_id}/activate", response_model=DesignAssetOperationsDetail
)
def activate_design_asset_version(
    asset_id: str,
    version_id: str,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:publish"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.activate(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            version_id=version_id,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post("/{asset_id}/retire", response_model=DesignAssetOperationsDetail)
def retire_design_asset(
    asset_id: str,
    body: DesignAssetLifecycleRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:publish"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.lifecycle(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            status="retired",
            reason=body.reason,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)


@router.post("/{asset_id}/block", response_model=DesignAssetOperationsDetail)
def block_design_asset(
    asset_id: str,
    body: DesignAssetLifecycleRequest,
    svc: Annotated[DesignAssetOperationsService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:publish"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> DesignAssetOperationsDetail:
    try:
        return svc.lifecycle(
            tenant_id=subject.tenant_id or "",
            asset_id=asset_id,
            status="blocked",
            reason=body.reason,
            actor_id=subject.identity_user_id,
        )
    except AssetOperationsError as error:
        _raise(error)
