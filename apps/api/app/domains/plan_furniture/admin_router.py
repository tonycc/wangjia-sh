"""2D 家具库管理端路由（租户隔离 + render 模块权限）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.storage import build_design_model_storage, build_storage
from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_any_permission,
    require_module,
    require_permission,
)
from app.domains.plan_furniture import constants as C
from app.domains.plan_furniture.schemas import (
    PlanFurnitureCatalogResponse,
    PlanFurnitureCategoryOption,
    PlanFurnitureCreateRequest,
    PlanFurnitureImageUploadResponse,
    PlanFurnitureItemView,
    PlanFurnitureUpdateRequest,
)
from app.domains.plan_furniture.service import (
    PlanFurnitureError,
    PlanFurnitureService,
    list_category_options,
)

router = APIRouter(prefix="/api/v1/admin/plan-furniture", tags=["admin-plan-furniture"])


def _service(
    db: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PlanFurnitureService:
    return PlanFurnitureService(
        db,
        build_storage(settings),
        design_model_storage=build_design_model_storage(settings),
    )


def _raise(error: PlanFurnitureError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    ) from error


@router.get("/categories", response_model=list[PlanFurnitureCategoryOption])
def get_plan_furniture_categories(
    _subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> list[PlanFurnitureCategoryOption]:
    return list_category_options()


@router.get("/published-catalog", response_model=PlanFurnitureCatalogResponse)
def get_admin_published_plan_furniture_catalog(
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    subject: Annotated[
        CurrentSubject,
        Depends(require_any_permission("ops:plan_layout:write", "design_asset:read")),
    ],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> PlanFurnitureCatalogResponse:
    return svc.list_published_catalog(tenant_id=subject.tenant_id or "")


@router.get("", response_model=list[PlanFurnitureItemView])
def list_plan_furniture_items(
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:read"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
    item_status: str | None = Query(default=None, alias="status"),
    semantic_category: str | None = Query(default=None),
    source_kind: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    has_3d_asset: bool | None = Query(default=None),
) -> list[PlanFurnitureItemView]:
    return svc.list_items(
        tenant_id=subject.tenant_id or "",
        status=item_status,
        semantic_category=semantic_category,
        source_kind=source_kind,
        keyword=keyword,
        has_3d_asset=has_3d_asset,
    )


@router.post(
    "/image-uploads",
    response_model=PlanFurnitureImageUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_plan_furniture_image(
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
    file: Annotated[UploadFile, File(...)],
) -> PlanFurnitureImageUploadResponse:
    raw = await file.read(C.MAX_IMAGE_BYTES + 1)
    try:
        return svc.upload_image(
            tenant_id=subject.tenant_id or "",
            raw_bytes=raw,
            file_name=file.filename or "furniture.png",
        )
    except PlanFurnitureError as error:
        _raise(error)


@router.post("", response_model=PlanFurnitureItemView, status_code=status.HTTP_201_CREATED)
def create_plan_furniture_item(
    body: PlanFurnitureCreateRequest,
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> PlanFurnitureItemView:
    if body.publish and "design_asset:publish" not in subject.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PERMISSION_DENIED",
                "message": "Missing permission: design_asset:publish",
            },
        )
    try:
        result = svc.create_item(
            tenant_id=subject.tenant_id or "",
            data=body,
            actor_id=subject.identity_user_id,
        )
        db.commit()
        return result
    except PlanFurnitureError as error:
        db.rollback()
        _raise(error)


@router.patch("/{item_id}", response_model=PlanFurnitureItemView)
def update_plan_furniture_item(
    item_id: str,
    body: PlanFurnitureUpdateRequest,
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> PlanFurnitureItemView:
    try:
        result = svc.update_item(
            tenant_id=subject.tenant_id or "",
            item_id=item_id,
            data=body,
            actor_id=subject.identity_user_id,
        )
        db.commit()
        return result
    except PlanFurnitureError as error:
        db.rollback()
        _raise(error)


@router.post("/{item_id}/publish", response_model=PlanFurnitureItemView)
def publish_plan_furniture_item(
    item_id: str,
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:publish"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> PlanFurnitureItemView:
    try:
        result = svc.set_status(
            tenant_id=subject.tenant_id or "",
            item_id=item_id,
            target_status=C.STATUS_ACTIVE,
            actor_id=subject.identity_user_id,
        )
        db.commit()
        return result
    except PlanFurnitureError as error:
        db.rollback()
        _raise(error)


@router.post("/{item_id}/retire", response_model=PlanFurnitureItemView)
def retire_plan_furniture_item(
    item_id: str,
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:publish"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> PlanFurnitureItemView:
    try:
        result = svc.set_status(
            tenant_id=subject.tenant_id or "",
            item_id=item_id,
            target_status=C.STATUS_RETIRED,
            actor_id=subject.identity_user_id,
        )
        db.commit()
        return result
    except PlanFurnitureError as error:
        db.rollback()
        _raise(error)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_plan_furniture_item(
    item_id: str,
    svc: Annotated[PlanFurnitureService, Depends(_service)],
    db: Annotated[Session, Depends(get_db_session)],
    subject: Annotated[CurrentSubject, Depends(require_permission("design_asset:write"))],
    _module: Annotated[CurrentSubject, Depends(require_module("render"))],
) -> None:
    try:
        svc.delete_item(
            tenant_id=subject.tenant_id or "",
            item_id=item_id,
            actor_id=subject.identity_user_id,
        )
        db.commit()
    except PlanFurnitureError as error:
        db.rollback()
        _raise(error)
