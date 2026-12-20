"""2D 家具库业务服务（租户隔离、图片归档、3D 关联校验与目录发布）。"""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import Storage, StorageBackendError
from app.domains.design_assets import constants as DA
from app.domains.design_assets.active_artifacts import (
    PURPOSE_APPEARANCE_REF,
    PURPOSE_CANONICAL,
    PURPOSE_PLAN_2D,
    PURPOSE_PREVIEW_LOD1,
    PURPOSE_PREVIEW_LOD2,
    resolve_active_artifacts,
)
from app.domains.design_assets.models import DesignAsset
from app.domains.design_assets.semantic_categories import resolve_category
from app.domains.plan_furniture import constants as C
from app.domains.plan_furniture.image_processor import (
    PlanFurnitureImageError,
    process_plan_furniture_image,
)
from app.domains.plan_furniture.models import PlanFurnitureItem
from app.domains.plan_furniture.schemas import (
    PlanFurniture3DAssetCatalogItem,
    PlanFurnitureCatalogItem,
    PlanFurnitureCatalogResponse,
    PlanFurnitureCategoryOption,
    PlanFurnitureCreateRequest,
    PlanFurnitureImageUploadResponse,
    PlanFurnitureItemView,
    PlanFurnitureLinkedAssetView,
    PlanFurnitureUpdateRequest,
)
from app.domains.plan_furniture.seed import ensure_builtin_plan_furniture


class PlanFurnitureError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class PlanFurnitureNotFound(PlanFurnitureError):
    def __init__(self, message: str = "2D 家具不存在") -> None:
        super().__init__("PLAN_FURNITURE_NOT_FOUND", message, status_code=404)


def list_category_options() -> list[PlanFurnitureCategoryOption]:
    return [
        PlanFurnitureCategoryOption(
            code=item.code,
            label=item.label,
            space_group=item.space_group,
            default_width_mm=item.default_width_mm,
            default_depth_mm=item.default_depth_mm,
            default_height_mm=item.default_height_mm,
            design_asset_category=item.design_asset_category,
            supports_3d_binding=item.design_asset_category is not None,
        )
        for item in C.CATEGORY_META_LIST
    ]


def is_explicit_preset(preset_id: str | None) -> bool:
    """custom:<code> 与 asset:<id> 由用户指定资产，不参与品类绑定。

    指定的资产不可用时按类别与尺寸自动挑选，与编辑器 3D 预览一致，不改用品类绑定。
    """
    return (preset_id or "").startswith((C.CUSTOM_PRESET_PREFIX, C.ASSET_PRESET_PREFIX))


def resolve_replace_categories(
    db: Session, *, tenant_id: str, asset_categories: Iterable[str]
) -> dict[str, str]:
    """资产类别 → 编辑器类别；租户自定义类别按其绑定的标准类别换算，没有对应类别的不返回。"""

    def lookup(code: str) -> str | None:
        meta = C.CATEGORY_META_BY_DESIGN_ASSET_CATEGORY.get(code)
        return meta.code if meta else C.SIMILAR_LAYOUT_CATEGORIES.get(code)

    result: dict[str, str] = {}
    for code in sorted(set(asset_categories)):
        target = lookup(code)
        if target is None:
            row = resolve_category(db, tenant_id, code, enabled_only=False)
            target = lookup(row.layout_category or row.code) if row is not None else None
        if target is not None:
            result[code] = target
    return result


def resolve_custom_asset_bindings(
    db: Session,
    *,
    tenant_id: str,
    preset_ids: Iterable[str],
) -> dict[str, str]:
    """批量解析 custom:<code> 与 asset:<id> 到关联的 design_asset_id（仅租户内未删除条目）。"""
    pid_list = [pid for pid in preset_ids if isinstance(pid, str)]
    result: dict[str, str] = {}

    codes = sorted(
        {
            pid[len(C.CUSTOM_PRESET_PREFIX) :]
            for pid in pid_list
            if pid.startswith(C.CUSTOM_PRESET_PREFIX)
            and len(pid) > len(C.CUSTOM_PRESET_PREFIX)
        }
    )
    if codes:
        rows = db.scalars(
            select(PlanFurnitureItem).where(
                PlanFurnitureItem.tenant_id == tenant_id,
                PlanFurnitureItem.deleted_at.is_(None),
                PlanFurnitureItem.code.in_(codes),
                PlanFurnitureItem.design_asset_id.is_not(None),
            )
        ).all()
        for row in rows:
            if row.design_asset_id:
                result[f"{C.CUSTOM_PRESET_PREFIX}{row.code}"] = row.design_asset_id

    asset_ids = sorted(
        {
            pid[len(C.ASSET_PRESET_PREFIX) :]
            for pid in pid_list
            if pid.startswith(C.ASSET_PRESET_PREFIX)
            and len(pid) > len(C.ASSET_PRESET_PREFIX)
        }
    )
    if asset_ids:
        found_asset_ids = db.scalars(
            select(DesignAsset.id).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
                DesignAsset.id.in_(asset_ids),
            )
        ).all()
        for asset_id in found_asset_ids:
            result[f"{C.ASSET_PRESET_PREFIX}{asset_id}"] = asset_id

    return result


def resolve_builtin_asset_bindings(
    db: Session,
    *,
    tenant_id: str,
    categories: Iterable[str],
) -> dict[str, str]:
    """批量解析内置 2D 家具（source_kind=builtin）关联的默认 design_asset_id。"""
    cat_list = sorted({c for c in categories if isinstance(c, str) and c})
    if not cat_list:
        return {}
    rows = db.scalars(
        select(PlanFurnitureItem).where(
            PlanFurnitureItem.tenant_id == tenant_id,
            PlanFurnitureItem.deleted_at.is_(None),
            PlanFurnitureItem.source_kind == C.SOURCE_KIND_BUILTIN,
            PlanFurnitureItem.semantic_category.in_(cat_list),
            PlanFurnitureItem.design_asset_id.is_not(None),
        )
    ).all()
    return {row.semantic_category: row.design_asset_id for row in rows if row.design_asset_id}


def _preset_id_for_row(row: PlanFurnitureItem) -> str:
    if row.source_kind == C.SOURCE_KIND_BUILTIN:
        return f"{row.semantic_category}-1"
    return f"{C.CUSTOM_PRESET_PREFIX}{row.code}"
class PlanFurnitureService:
    def __init__(
        self,
        db: Session,
        storage: Storage,
        design_model_storage: Storage | None = None,
    ) -> None:
        self.db = db
        self.storage = storage
        self.design_model_storage = design_model_storage or storage

    def upload_image(
        self,
        *,
        tenant_id: str,
        raw_bytes: bytes,
        file_name: str,
    ) -> PlanFurnitureImageUploadResponse:
        try:
            processed = process_plan_furniture_image(raw_bytes, file_name)
        except PlanFurnitureImageError as exc:
            raise PlanFurnitureError(exc.code, exc.message, status_code=422) from exc

        object_path = f"plan-furniture/{tenant_id}/{processed.content_hash}.webp"
        try:
            self.storage.put_bytes(
                object_path,
                "image/webp",
                processed.webp_bytes,
                public_read=False,
                metadata={"sha256": processed.content_hash},
            )
            image_url = self.storage.signed_url(object_path, C.SIGNED_URL_EXPIRES_SECONDS)
        except StorageBackendError as exc:
            raise PlanFurnitureError(
                "OBJECT_STORAGE_UNAVAILABLE", "对象存储写入失败", status_code=503
            ) from exc

        return PlanFurnitureImageUploadResponse(
            image_object_path=object_path,
            image_content_hash=processed.content_hash,
            image_byte_size=processed.byte_size,
            image_width_px=processed.width_px,
            image_height_px=processed.height_px,
            aspect_ratio=processed.aspect_ratio,
            trimmed=processed.trimmed,
            has_transparency=processed.has_transparency,
            image_url=image_url,
            suggested_name=processed.hints.suggested_name,
            detected_width_mm=processed.hints.detected_width_mm,
            detected_depth_mm=processed.hints.detected_depth_mm,
            detected_height_mm=processed.hints.detected_height_mm,
        )

    def list_items(
        self,
        *,
        tenant_id: str,
        status: str | None = None,
        semantic_category: str | None = None,
        source_kind: str | None = None,
        keyword: str | None = None,
        has_3d_asset: bool | None = None,
    ) -> list[PlanFurnitureItemView]:
        if ensure_builtin_plan_furniture(self.db, tenant_id) > 0:
            self.db.commit()
        query = select(PlanFurnitureItem).where(
            PlanFurnitureItem.tenant_id == tenant_id,
            PlanFurnitureItem.deleted_at.is_(None),
        )
        if status:
            query = query.where(PlanFurnitureItem.status == status)
        if semantic_category:
            query = query.where(PlanFurnitureItem.semantic_category == semantic_category)
        if source_kind:
            query = query.where(PlanFurnitureItem.source_kind == source_kind)
        if has_3d_asset is True:
            query = query.where(PlanFurnitureItem.design_asset_id.is_not(None))
        elif has_3d_asset is False:
            query = query.where(PlanFurnitureItem.design_asset_id.is_(None))
        rows = list(
            self.db.scalars(
                query.order_by(
                    PlanFurnitureItem.source_kind.desc(),
                    PlanFurnitureItem.created_at.desc(),
                )
            ).all()
        )
        needle = (keyword or "").strip().lower()
        if needle:
            rows = [
                row
                for row in rows
                if needle in row.name.lower() or needle in row.code.lower()
            ]
        assets_by_id = self._load_linked_assets(tenant_id, rows)
        return [self._to_view(row, assets_by_id.get(row.design_asset_id or "")) for row in rows]

    def list_published_catalog(self, *, tenant_id: str) -> PlanFurnitureCatalogResponse:
        if ensure_builtin_plan_furniture(self.db, tenant_id) > 0:
            self.db.commit()
        rows = list(
            self.db.scalars(
                select(PlanFurnitureItem)
                .where(
                    PlanFurnitureItem.tenant_id == tenant_id,
                    PlanFurnitureItem.deleted_at.is_(None),
                    PlanFurnitureItem.status == C.STATUS_ACTIVE,
                )
                .order_by(
                    PlanFurnitureItem.source_kind.desc(),
                    PlanFurnitureItem.created_at.desc(),
                )
            ).all()
        )
        assets_by_id = self._load_linked_assets(tenant_id, rows)
        model_glb_urls = self._resolve_model_glb_urls(assets_by_id)
        items: list[PlanFurnitureCatalogItem] = []
        for row in rows:
            linked = assets_by_id.get(row.design_asset_id or "")
            items.append(
                PlanFurnitureCatalogItem(
                    id=row.id,
                    code=row.code,
                    preset_id=_preset_id_for_row(row),
                    name=row.name,
                    semantic_category=row.semantic_category,
                    space_group=row.space_group,
                    source_kind=row.source_kind,  # type: ignore[arg-type]
                    width_mm=row.width_mm,
                    depth_mm=row.depth_mm,
                    height_mm=row.height_mm,
                    resize_mode=row.resize_mode,  # type: ignore[arg-type]
                    design_asset_id=row.design_asset_id,
                    linked_asset_code=linked.code if linked else None,
                    linked_asset_name=linked.name if linked else None,
                    model_glb_url=model_glb_urls.get(linked.id) if linked else None,
                    image_url=self._sign_url(row.image_object_path)
                    if row.image_object_path
                    else None,
                    image_content_hash=row.image_content_hash,
                    image_width_px=row.image_width_px,
                    image_height_px=row.image_height_px,
                )
            )
        assets_3d = self._list_active_3d_assets(tenant_id=tenant_id)
        return PlanFurnitureCatalogResponse(
            items=items,
            assets_3d=assets_3d,
            url_expires_in_seconds=C.SIGNED_URL_EXPIRES_SECONDS,
        )

    def create_item(
        self,
        *,
        tenant_id: str,
        data: PlanFurnitureCreateRequest,
        actor_id: str,
    ) -> PlanFurnitureItemView:
        meta = self._validate_category(data.semantic_category)
        self._validate_image_path(tenant_id, data.image_object_path)
        design_asset_id = self._validate_linked_3d_asset(
            tenant_id=tenant_id,
            semantic_category=meta.code,
            design_asset_id=data.design_asset_id,
        )
        name = data.name.strip()
        if not name:
            raise PlanFurnitureError("PLAN_FURNITURE_NAME_REQUIRED", "家具名称不能为空")

        row = PlanFurnitureItem(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=self._generate_code(tenant_id),
            name=name,
            semantic_category=meta.code,
            space_group=meta.space_group,
            source_kind=C.SOURCE_KIND_CUSTOM,
            width_mm=data.width_mm,
            depth_mm=data.depth_mm,
            height_mm=data.height_mm,
            resize_mode=data.resize_mode,
            design_asset_id=design_asset_id,
            image_object_path=data.image_object_path,
            image_content_hash=data.image_content_hash,
            image_byte_size=data.image_byte_size,
            image_width_px=data.image_width_px,
            image_height_px=data.image_height_px,
            status=C.STATUS_ACTIVE if data.publish else C.STATUS_DRAFT,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(row)
        self.db.flush()
        linked = self._load_linked_assets(tenant_id, [row]).get(row.design_asset_id or "")
        return self._to_view(row, linked)

    def update_item(
        self,
        *,
        tenant_id: str,
        item_id: str,
        data: PlanFurnitureUpdateRequest,
        actor_id: str,
    ) -> PlanFurnitureItemView:
        row = self._get_or_404(tenant_id, item_id)
        fields = data.model_fields_set

        next_category = row.semantic_category
        if "semantic_category" in fields and data.semantic_category is not None:
            if (
                row.source_kind == C.SOURCE_KIND_BUILTIN
                and data.semantic_category != row.semantic_category
            ):
                raise PlanFurnitureError(
                    "PLAN_FURNITURE_BUILTIN_CATEGORY_LOCKED",
                    "系统内置家具类别不可修改",
                    status_code=409,
                )
            meta = self._validate_category(data.semantic_category)
            next_category = meta.code
            row.semantic_category = meta.code
            row.space_group = meta.space_group

        if "name" in fields and data.name is not None:
            cleaned = data.name.strip()
            if not cleaned:
                raise PlanFurnitureError("PLAN_FURNITURE_NAME_REQUIRED", "家具名称不能为空")
            row.name = cleaned

        if "width_mm" in fields and data.width_mm is not None:
            row.width_mm = data.width_mm
        if "depth_mm" in fields and data.depth_mm is not None:
            row.depth_mm = data.depth_mm
        if "height_mm" in fields and data.height_mm is not None:
            row.height_mm = data.height_mm
        if "resize_mode" in fields and data.resize_mode is not None:
            row.resize_mode = data.resize_mode

        if "image_object_path" in fields:
            if data.image_object_path is None:
                if row.source_kind != C.SOURCE_KIND_BUILTIN:
                    raise PlanFurnitureError(
                        "PLAN_FURNITURE_IMAGE_REQUIRED", "自定义家具必须保留 2D 俯视图"
                    )
                row.image_object_path = None
                row.image_content_hash = None
                row.image_byte_size = None
                row.image_width_px = None
                row.image_height_px = None
            else:
                self._validate_image_path(tenant_id, data.image_object_path)
                if (
                    not data.image_content_hash
                    or not data.image_byte_size
                    or not data.image_width_px
                    or not data.image_height_px
                ):
                    raise PlanFurnitureError(
                        "PLAN_FURNITURE_IMAGE_METADATA_INCOMPLETE", "更新图片时需提供完整图片元数据"
                    )
                row.image_object_path = data.image_object_path
                row.image_content_hash = data.image_content_hash
                row.image_byte_size = data.image_byte_size
                row.image_width_px = data.image_width_px
                row.image_height_px = data.image_height_px

        if "design_asset_id" in fields:
            row.design_asset_id = self._validate_linked_3d_asset(
                tenant_id=tenant_id,
                semantic_category=next_category,
                design_asset_id=data.design_asset_id,
            )
        elif next_category in C.NO_3D_CATEGORIES and row.design_asset_id is not None:
            row.design_asset_id = None

        row.updated_by = actor_id
        self.db.flush()
        linked = self._load_linked_assets(tenant_id, [row]).get(row.design_asset_id or "")
        return self._to_view(row, linked)

    def set_status(
        self,
        *,
        tenant_id: str,
        item_id: str,
        target_status: str,
        actor_id: str,
    ) -> PlanFurnitureItemView:
        row = self._get_or_404(tenant_id, item_id)
        if target_status not in {C.STATUS_ACTIVE, C.STATUS_RETIRED}:
            raise PlanFurnitureError("PLAN_FURNITURE_STATUS_INVALID", "不支持的状态操作")
        row.status = target_status
        row.updated_by = actor_id
        self.db.flush()
        linked = self._load_linked_assets(tenant_id, [row]).get(row.design_asset_id or "")
        return self._to_view(row, linked)

    def delete_item(self, *, tenant_id: str, item_id: str, actor_id: str) -> None:
        row = self._get_or_404(tenant_id, item_id)
        if row.source_kind == C.SOURCE_KIND_BUILTIN:
            raise PlanFurnitureError(
                "PLAN_FURNITURE_BUILTIN_UNDELETABLE",
                "系统内置家具不能删除，如需隐藏请下线",
                status_code=409,
            )
        if row.status == C.STATUS_ACTIVE:
            raise PlanFurnitureError(
                "PLAN_FURNITURE_DELETE_ACTIVE",
                "已发布家具不能直接删除，请先下线",
                status_code=409,
            )
        row.deleted_at = datetime.now(UTC)
        row.updated_by = actor_id
        self.db.flush()

    def _get_or_404(self, tenant_id: str, item_id: str) -> PlanFurnitureItem:
        row = self.db.scalar(
            select(PlanFurnitureItem).where(
                PlanFurnitureItem.id == item_id,
                PlanFurnitureItem.tenant_id == tenant_id,
                PlanFurnitureItem.deleted_at.is_(None),
            )
        )
        if row is None:
            raise PlanFurnitureNotFound()
        return row

    @staticmethod
    def _validate_category(code: str) -> C.PlanFurnitureCategoryMeta:
        meta = C.CATEGORY_META_BY_CODE.get(code)
        if meta is None:
            raise PlanFurnitureError("PLAN_FURNITURE_CATEGORY_INVALID", "请选择受支持的家具类别")
        return meta

    @staticmethod
    def _validate_image_path(tenant_id: str, object_path: str) -> None:
        prefix = f"plan-furniture/{tenant_id}/"
        if not object_path.startswith(prefix) or ".." in object_path:
            raise PlanFurnitureError("PLAN_FURNITURE_IMAGE_PATH_INVALID", "图片对象路径无效")

    def _validate_linked_3d_asset(
        self,
        *,
        tenant_id: str,
        semantic_category: str,
        design_asset_id: str | None,
    ) -> str | None:
        if not design_asset_id:
            return None
        if semantic_category in C.NO_3D_CATEGORIES:
            raise PlanFurnitureError(
                "PLAN_FURNITURE_SOFT_DECOR_NO_3D", "软装类别不进入控制图，不支持关联 3D 家具"
            )
        asset = self.db.scalar(
            select(DesignAsset).where(
                DesignAsset.id == design_asset_id,
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
                DesignAsset.status == DA.ASSET_STATUS_ACTIVE,
            )
        )
        if asset is None:
            raise PlanFurnitureError(
                "PLAN_FURNITURE_3D_ASSET_INVALID", "关联的 3D 家具不存在或未发布"
            )
        return asset.id

    def _generate_code(self, tenant_id: str) -> str:
        for _ in range(C.PLAN_FURNITURE_CODE_GENERATE_MAX_ATTEMPTS):
            suffix = secrets.token_hex(C.PLAN_FURNITURE_CODE_RANDOM_LENGTH // 2).upper()
            candidate = f"{C.PLAN_FURNITURE_CODE_PREFIX}{suffix}"
            exists = self.db.scalar(
                select(PlanFurnitureItem.id).where(
                    PlanFurnitureItem.tenant_id == tenant_id,
                    PlanFurnitureItem.code == candidate,
                    PlanFurnitureItem.deleted_at.is_(None),
                )
            )
            if exists is None:
                return candidate
        raise PlanFurnitureError(
            "PLAN_FURNITURE_CODE_CONFLICT", "生成家具编码失败，请重试", status_code=409
        )

    def _load_linked_assets(
        self, tenant_id: str, rows: list[PlanFurnitureItem]
    ) -> dict[str, DesignAsset]:
        asset_ids = sorted({row.design_asset_id for row in rows if row.design_asset_id})
        if not asset_ids:
            return {}
        assets = self.db.scalars(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
                DesignAsset.id.in_(asset_ids),
            )
        ).all()
        return {asset.id: asset for asset in assets}

    def _list_active_3d_assets(self, *, tenant_id: str) -> list[PlanFurniture3DAssetCatalogItem]:
        assets = list(
            self.db.scalars(
                select(DesignAsset)
                .where(
                    DesignAsset.tenant_id == tenant_id,
                    DesignAsset.deleted_at.is_(None),
                    DesignAsset.status == DA.ASSET_STATUS_ACTIVE,
                )
                .order_by(DesignAsset.code.asc())
            ).all()
        )
        glb_priority = (PURPOSE_PREVIEW_LOD2, PURPOSE_PREVIEW_LOD1, PURPOSE_CANONICAL)
        thumb_priority = (PURPOSE_APPEARANCE_REF, PURPOSE_PLAN_2D)
        replace_categories = resolve_replace_categories(
            self.db,
            tenant_id=tenant_id,
            asset_categories=(asset.semantic_category for asset in assets),
        )
        result: list[PlanFurniture3DAssetCatalogItem] = []
        for asset in assets:
            artifacts = resolve_active_artifacts(self.db, asset)
            glb_url = ""
            for purpose in glb_priority:
                artifact = artifacts.get(purpose)
                if (
                    artifact is None
                    or artifact.format != DA.LOD_FORMAT_GLB
                    or not artifact.object_path
                ):
                    continue
                signed = self._sign_model_url(artifact.object_path)
                if signed:
                    glb_url = signed
                    break
            if not glb_url:
                continue

            thumb_url: str | None = None
            for purpose in thumb_priority:
                artifact = artifacts.get(purpose)
                if artifact is None or not artifact.object_path:
                    continue
                signed = self._sign_model_url(artifact.object_path)
                if signed:
                    thumb_url = signed
                    break

            meta = C.CATEGORY_META_BY_DESIGN_ASSET_CATEGORY.get(asset.semantic_category)
            width_mm = (
                round(asset.width_mm)
                if asset.width_mm and asset.width_mm > 0
                else (meta.default_width_mm if meta else 1000)
            )
            depth_mm = (
                round(asset.depth_mm)
                if asset.depth_mm and asset.depth_mm > 0
                else (meta.default_depth_mm if meta else 800)
            )
            height_mm = (
                round(asset.height_mm)
                if asset.height_mm and asset.height_mm > 0
                else (meta.default_height_mm if meta else 800)
            )
            result.append(
                PlanFurniture3DAssetCatalogItem(
                    id=asset.id,
                    code=asset.code,
                    name=asset.name,
                    semantic_category=asset.semantic_category,
                    layout_category=meta.code if meta else None,
                    replace_category=replace_categories.get(asset.semantic_category),
                    space_group=meta.space_group if meta else "其他",
                    width_mm=width_mm,
                    depth_mm=depth_mm,
                    height_mm=height_mm,
                    model_glb_url=glb_url,
                    thumbnail_url=thumb_url,
                )
            )
        return result

    def _resolve_model_glb_urls(
        self, assets_by_id: dict[str, DesignAsset]
    ) -> dict[str, str]:
        urls: dict[str, str] = {}
        priority = (PURPOSE_PREVIEW_LOD2, PURPOSE_PREVIEW_LOD1, PURPOSE_CANONICAL)
        for asset_id, asset in assets_by_id.items():
            artifacts = resolve_active_artifacts(self.db, asset)
            for purpose in priority:
                artifact = artifacts.get(purpose)
                if artifact is None or artifact.format != DA.LOD_FORMAT_GLB:
                    continue
                if not artifact.object_path:
                    continue
                signed = self._sign_model_url(artifact.object_path)
                if signed:
                    urls[asset_id] = signed
                    break
        return urls

    def _sign_model_url(self, object_path: str) -> str:
        try:
            return self.design_model_storage.signed_url(
                object_path, C.SIGNED_URL_EXPIRES_SECONDS
            )
        except StorageBackendError:
            return ""

    def _sign_url(self, object_path: str) -> str:
        try:
            return self.storage.signed_url(object_path, C.SIGNED_URL_EXPIRES_SECONDS)
        except StorageBackendError:
            return ""

    def _to_view(
        self, row: PlanFurnitureItem, linked: DesignAsset | None
    ) -> PlanFurnitureItemView:
        meta = C.CATEGORY_META_BY_CODE.get(row.semantic_category)
        has_custom_image = bool(row.image_object_path)
        return PlanFurnitureItemView(
            id=row.id,
            code=row.code,
            preset_id=_preset_id_for_row(row),
            name=row.name,
            semantic_category=row.semantic_category,
            semantic_label=meta.label if meta else row.semantic_category,
            space_group=row.space_group,
            source_kind=row.source_kind,  # type: ignore[arg-type]
            has_custom_image=has_custom_image,
            width_mm=row.width_mm,
            depth_mm=row.depth_mm,
            height_mm=row.height_mm,
            resize_mode=row.resize_mode,  # type: ignore[arg-type]
            design_asset_id=row.design_asset_id,
            linked_asset=(
                PlanFurnitureLinkedAssetView(
                    id=linked.id,
                    code=linked.code,
                    name=linked.name,
                    semantic_category=linked.semantic_category,
                    status=linked.status,
                    width_mm=linked.width_mm,
                    depth_mm=linked.depth_mm,
                    height_mm=linked.height_mm,
                )
                if linked is not None
                else None
            ),
            image_object_path=row.image_object_path,
            image_content_hash=row.image_content_hash,
            image_byte_size=row.image_byte_size,
            image_width_px=row.image_width_px,
            image_height_px=row.image_height_px,
            image_url=self._sign_url(row.image_object_path) if row.image_object_path else None,
            status=row.status,  # type: ignore[arg-type]
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
