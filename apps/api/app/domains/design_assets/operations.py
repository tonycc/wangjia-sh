"""Operations-facing design asset workflow.

This layer deliberately uses the existing S3-compatible Storage abstraction. In
production that abstraction points at the private MinIO service; no COS SDK or
storage endpoint is leaked into the operations API.
"""

from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import Storage
from app.domains.design_assets import constants as C
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetLod,
    DesignAssetReview,
    DesignAssetVersion,
)
from app.domains.design_assets.schemas import (
    DesignAssetCreateRequest,
    DesignAssetLodView,
    DesignAssetOperationsDetail,
    DesignAssetOperationsView,
    DesignAssetUpdateRequest,
    DesignAssetVersionCreateRequest,
    DesignAssetVersionUpdateRequest,
    DesignAssetVersionView,
)


class AssetOperationsError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class AssetOperationsNotFound(AssetOperationsError):
    def __init__(self, message: str = "设计资产不存在") -> None:
        super().__init__("DESIGN_ASSET_NOT_FOUND", message, 404)


class DesignAssetOperationsService:
    def __init__(self, db: Session, storage: Storage | None = None) -> None:
        self.db = db
        self.storage = storage

    def list_assets(
        self,
        *,
        tenant_id: str,
        keyword: str | None = None,
        semantic_category: str | None = None,
        status: str | None = None,
    ) -> list[DesignAssetOperationsView]:
        stmt = select(DesignAsset).where(
            DesignAsset.tenant_id == tenant_id,
            DesignAsset.deleted_at.is_(None),
        )
        if keyword:
            needle = f"%{keyword.strip()}%"
            stmt = stmt.where(DesignAsset.name.ilike(needle) | DesignAsset.code.ilike(needle))
        if semantic_category:
            stmt = stmt.where(DesignAsset.semantic_category == semantic_category)
        if status:
            stmt = stmt.where(DesignAsset.status == status)
        assets = self.db.scalars(stmt.order_by(DesignAsset.updated_at.desc())).all()
        return [self._asset_view(asset) for asset in assets]

    def get_asset(self, *, tenant_id: str, asset_id: str) -> DesignAssetOperationsDetail:
        asset = self._asset(tenant_id, asset_id)
        view = self._asset_view(asset)
        version = self._projected_version(asset)
        return DesignAssetOperationsDetail(
            **view.model_dump(),
            version=self._version_view(version) if version else None,
        )

    def create_asset(
        self,
        *,
        tenant_id: str,
        data: DesignAssetCreateRequest,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        duplicate = self.db.scalar(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.code == data.code,
                DesignAsset.deleted_at.is_(None),
            )
        )
        if duplicate:
            raise AssetOperationsError("DESIGN_ASSET_CODE_CONFLICT", "资产编码已存在", 409)
        version_id = str(uuid4())
        asset_id = str(uuid4())
        asset = DesignAsset(
            id=asset_id,
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            semantic_category=data.semantic_category,
            asset_kind=C.ASSET_KIND_FURNITURE,
            content_version="v1",
            status=C.ASSET_STATUS_DRAFT,
            license_status=C.LICENSE_STATUS_UNVERIFIED,
            quality_status=C.QUALITY_STATUS_PENDING,
            created_by=actor_id,
            updated_by=actor_id,
        )
        version = DesignAssetVersion(
            id=version_id,
            tenant_id=tenant_id,
            design_asset_id=asset_id,
            content_version="v1",
            status=C.ASSET_STATUS_DRAFT,
            license_status=C.LICENSE_STATUS_UNVERIFIED,
            license_name=data.license_name,
            license_source_url=data.license_source_url,
            quality_status=C.QUALITY_STATUS_PENDING,
            width_mm=data.width_mm,
            depth_mm=data.depth_mm,
            height_mm=data.height_mm,
            default_orientation_deg=data.default_orientation_deg,
            source_uri=data.source_uri,
            source_registry=data.source_registry,
            canonical_frame_version=data.canonical_frame_version,
            source_to_canonical_matrix_json=data.source_to_canonical_matrix_json,
            canonical_bounds_json=data.canonical_bounds_json,
            canonical_forward_axis=data.canonical_forward_axis,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add_all([asset, version])
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def delete_asset(self, *, tenant_id: str, asset_id: str, actor_id: str) -> None:
        asset = self._asset(tenant_id, asset_id)
        if asset.status == C.ASSET_STATUS_ACTIVE:
            raise AssetOperationsError(
                "ASSET_DELETE_ACTIVE",
                "已发布资产不能直接删除，请先退役后再删除",
                409,
            )
        deleted_at = datetime.now(UTC)
        asset.deleted_at = deleted_at
        asset.updated_by = actor_id
        versions = self.db.scalars(
            select(DesignAssetVersion).where(
                DesignAssetVersion.tenant_id == tenant_id,
                DesignAssetVersion.design_asset_id == asset_id,
                DesignAssetVersion.deleted_at.is_(None),
            )
        ).all()
        for version in versions:
            version.deleted_at = deleted_at
            version.updated_by = actor_id
        lods = self.db.scalars(
            select(DesignAssetLod).where(
                DesignAssetLod.tenant_id == tenant_id,
                DesignAssetLod.design_asset_id == asset_id,
                DesignAssetLod.deleted_at.is_(None),
            )
        ).all()
        for lod in lods:
            lod.deleted_at = deleted_at
            lod.updated_by = actor_id
        self.db.flush()

    def update_asset(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        data: DesignAssetUpdateRequest,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        asset = self._asset(tenant_id, asset_id)
        if data.name is not None:
            asset.name = data.name
        if data.semantic_category is not None:
            asset.semantic_category = data.semantic_category
        asset.updated_by = actor_id
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def create_version(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        data: DesignAssetVersionCreateRequest,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        asset = self._asset(tenant_id, asset_id)
        if asset.status in {C.ASSET_STATUS_RETIRED, C.ASSET_STATUS_BLOCKED}:
            raise AssetOperationsError("ASSET_NOT_EDITABLE", "已退役或阻断的资产不可创建版本", 409)
        exists = self.db.scalar(
            select(DesignAssetVersion).where(
                DesignAssetVersion.tenant_id == tenant_id,
                DesignAssetVersion.design_asset_id == asset_id,
                DesignAssetVersion.content_version == data.content_version,
                DesignAssetVersion.deleted_at.is_(None),
            )
        )
        if exists:
            raise AssetOperationsError("ASSET_VERSION_CONFLICT", "内容版本已存在", 409)
        version = DesignAssetVersion(
            id=str(uuid4()),
            tenant_id=tenant_id,
            design_asset_id=asset_id,
            content_version=data.content_version,
            status=C.ASSET_STATUS_DRAFT,
            license_status=C.LICENSE_STATUS_UNVERIFIED,
            license_name=data.license_name,
            license_source_url=data.license_source_url,
            quality_status=C.QUALITY_STATUS_PENDING,
            width_mm=data.width_mm,
            depth_mm=data.depth_mm,
            height_mm=data.height_mm,
            default_orientation_deg=data.default_orientation_deg,
            source_uri=data.source_uri,
            source_registry=data.source_registry,
            canonical_frame_version=data.canonical_frame_version,
            source_to_canonical_matrix_json=data.source_to_canonical_matrix_json,
            canonical_bounds_json=data.canonical_bounds_json,
            canonical_forward_axis=data.canonical_forward_axis,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(version)
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def update_version(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        data: DesignAssetVersionUpdateRequest,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        version = self._version(tenant_id, asset_id, version_id)
        if version.status != C.ASSET_STATUS_DRAFT:
            raise AssetOperationsError("ASSET_VERSION_NOT_DRAFT", "只有草稿版本可编辑", 409)
        for field in (
            "width_mm",
            "depth_mm",
            "height_mm",
            "default_orientation_deg",
            "license_name",
            "license_source_url",
            "source_uri",
            "source_registry",
            "canonical_frame_version",
            "source_to_canonical_matrix_json",
            "canonical_bounds_json",
            "canonical_forward_axis",
        ):
            value = getattr(data, field)
            if value is not None:
                setattr(version, field, value)
        version.quality_status = C.QUALITY_STATUS_PENDING
        version.updated_by = actor_id
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def upload_lod(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        purpose: str,
        file_name: str,
        mime_type: str,
        content: bytes,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        if self.storage is None:
            raise AssetOperationsError("OBJECT_STORAGE_UNAVAILABLE", "对象存储未配置", 503)
        version = self._version(tenant_id, asset_id, version_id)
        if version.status != C.ASSET_STATUS_DRAFT:
            raise AssetOperationsError("ASSET_VERSION_NOT_DRAFT", "只有草稿版本可上传", 409)
        fmt = self._validate_file(purpose, file_name, mime_type, content)
        digest = hashlib.sha256(content).hexdigest()
        path = (
            f"design-assets/{tenant_id}/{asset_id}/{version.content_version}/"
            f"{purpose}/{digest}.{fmt}"
        )
        self.storage.put_bytes(path, mime_type, content, public_read=False)
        lod = self.db.scalar(
            select(DesignAssetLod).where(
                DesignAssetLod.tenant_id == tenant_id,
                DesignAssetLod.design_asset_id == asset_id,
                DesignAssetLod.design_asset_version_id == version_id,
                DesignAssetLod.purpose == purpose,
                DesignAssetLod.deleted_at.is_(None),
            )
        )
        if lod is None:
            lod = DesignAssetLod(
                id=str(uuid4()),
                tenant_id=tenant_id,
                design_asset_id=asset_id,
                design_asset_version_id=version_id,
                purpose=purpose,
                format=fmt,
                content_version=version.content_version,
                uri=f"storage://{path}",
                object_path=path,
                mime_type=mime_type,
                content_hash=digest,
                byte_size=len(content),
                quality_status=C.QUALITY_STATUS_PENDING,
                created_by=actor_id,
                updated_by=actor_id,
            )
            self.db.add(lod)
        else:
            lod.format = fmt
            lod.uri = f"storage://{path}"
            lod.object_path = path
            lod.mime_type = mime_type
            lod.content_hash = digest
            lod.byte_size = len(content)
            lod.quality_status = C.QUALITY_STATUS_PENDING
            lod.updated_by = actor_id
        version.quality_status = C.QUALITY_STATUS_PENDING
        version.updated_by = actor_id
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def review(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        review_type: str,
        decision: str,
        note: str | None,
        policy_version: str | None,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        version = self._version(tenant_id, asset_id, version_id)
        if version.status != C.ASSET_STATUS_DRAFT:
            raise AssetOperationsError("ASSET_VERSION_NOT_DRAFT", "只有草稿版本可审核", 409)
        if review_type != "quality" or decision not in {"passed", "failed"}:
            raise AssetOperationsError("INVALID_REVIEW_DECISION", "质量审核结论无效")
        version.quality_status = decision
        for lod in self._lods(version):
            lod.quality_status = decision
            lod.updated_by = actor_id
        self.db.add(
            DesignAssetReview(
                id=str(uuid4()),
                tenant_id=tenant_id,
                design_asset_id=asset_id,
                design_asset_version_id=version_id,
                review_type=review_type,
                decision=decision,
                note=note,
                policy_version=policy_version,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        version.updated_by = actor_id
        self.db.flush()
        if decision == C.QUALITY_STATUS_PASSED:
            issue = self._activation_issue(version)
            if issue:
                raise AssetOperationsError("ASSET_ACTIVATION_FAILED", issue["message"])
            return self.activate(
                tenant_id=tenant_id,
                asset_id=asset_id,
                version_id=version_id,
                actor_id=actor_id,
            )
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def activate(
        self, *, tenant_id: str, asset_id: str, version_id: str, actor_id: str
    ) -> DesignAssetOperationsDetail:
        asset = self._asset(tenant_id, asset_id)
        version = self._version(tenant_id, asset_id, version_id)
        issue = self._activation_issue(version)
        if issue:
            raise AssetOperationsError("ASSET_ACTIVATION_FAILED", issue["message"])
        if asset.active_version_id and asset.active_version_id != version.id:
            old = self._version(tenant_id, asset_id, asset.active_version_id)
            old.status = C.ASSET_STATUS_RETIRED
            old.updated_by = actor_id
        version.status = C.ASSET_STATUS_ACTIVE
        asset.active_version_id = version.id
        asset.status = C.ASSET_STATUS_ACTIVE
        asset.content_version = version.content_version
        asset.license_status = version.license_status
        asset.license_name = version.license_name
        asset.license_source_url = version.license_source_url
        asset.quality_status = version.quality_status
        asset.width_mm = version.width_mm
        asset.depth_mm = version.depth_mm
        asset.height_mm = version.height_mm
        asset.default_orientation_deg = version.default_orientation_deg
        asset.source_uri = version.source_uri
        asset.source_registry = version.source_registry
        asset.canonical_frame_version = version.canonical_frame_version
        asset.source_to_canonical_matrix_json = version.source_to_canonical_matrix_json
        asset.canonical_bounds_json = version.canonical_bounds_json
        asset.canonical_forward_axis = version.canonical_forward_axis
        asset.updated_by = actor_id
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def lifecycle(
        self, *, tenant_id: str, asset_id: str, status: str, reason: str, actor_id: str
    ) -> DesignAssetOperationsDetail:
        asset = self._asset(tenant_id, asset_id)
        if not reason.strip():
            raise AssetOperationsError("LIFECYCLE_REASON_REQUIRED", "必须填写操作原因")
        if status not in {C.ASSET_STATUS_RETIRED, C.ASSET_STATUS_BLOCKED}:
            raise AssetOperationsError("INVALID_LIFECYCLE_STATUS", "不支持的生命周期操作")
        asset.status = status
        asset.updated_by = actor_id
        if asset.active_version_id:
            version = self._version(tenant_id, asset_id, asset.active_version_id)
            version.status = status
            version.updated_by = actor_id
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def _asset(self, tenant_id: str, asset_id: str) -> DesignAsset:
        asset = self.db.scalar(
            select(DesignAsset).where(
                DesignAsset.id == asset_id,
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
            )
        )
        if asset is None:
            raise AssetOperationsNotFound()
        return asset

    def _version(self, tenant_id: str, asset_id: str, version_id: str) -> DesignAssetVersion:
        version = self.db.scalar(
            select(DesignAssetVersion).where(
                DesignAssetVersion.id == version_id,
                DesignAssetVersion.tenant_id == tenant_id,
                DesignAssetVersion.design_asset_id == asset_id,
                DesignAssetVersion.deleted_at.is_(None),
            )
        )
        if version is None:
            raise AssetOperationsError("DESIGN_ASSET_VERSION_NOT_FOUND", "内容版本不存在", 404)
        return version

    def _projected_version(self, asset: DesignAsset) -> DesignAssetVersion | None:
        if asset.active_version_id:
            active = self.db.get(DesignAssetVersion, asset.active_version_id)
            if active and active.deleted_at is None:
                return active
        return self.db.scalar(
            select(DesignAssetVersion)
            .where(
                DesignAssetVersion.tenant_id == asset.tenant_id,
                DesignAssetVersion.design_asset_id == asset.id,
                DesignAssetVersion.deleted_at.is_(None),
            )
            .order_by(DesignAssetVersion.created_at.desc())
        )

    def _lods(self, version: DesignAssetVersion) -> list[DesignAssetLod]:
        return list(
            self.db.scalars(
                select(DesignAssetLod).where(
                    DesignAssetLod.tenant_id == version.tenant_id,
                    DesignAssetLod.design_asset_id == version.design_asset_id,
                    DesignAssetLod.design_asset_version_id == version.id,
                    DesignAssetLod.deleted_at.is_(None),
                )
            ).all()
        )

    def _asset_view(self, asset: DesignAsset) -> DesignAssetOperationsView:
        version = self._projected_version(asset)
        version_view = self._version_view(version) if version else None
        return DesignAssetOperationsView(
            id=asset.id,
            code=asset.code,
            name=asset.name,
            semantic_category=asset.semantic_category,
            asset_kind=asset.asset_kind,
            status=asset.status,
            active_content_version=(
                version.content_version if asset.active_version_id and version else None
            ),
            working_content_version=(version.content_version if version else None),
            projected_version_id=(version.id if version else None),
            quality_status=(version.quality_status if version else asset.quality_status),
            license_status=(version.license_status if version else asset.license_status),
            layout_ready=bool(
                version_view
                and not version_view.missing_purposes
                and version_view.activation_issue is None
            ),
            resolver_ready=asset.status == C.ASSET_STATUS_ACTIVE,
            missing_purposes=(
                version_view.missing_purposes if version_view else list(C.LOD_PURPOSES)
            ),
            activation_issue=(version_view.activation_issue if version_view else None),
            updated_at=asset.updated_at,
        )

    def _version_view(self, version: DesignAssetVersion | None) -> DesignAssetVersionView | None:
        if version is None:
            return None
        lods = self._lods(version)
        missing = [
            purpose
            for purpose in sorted(C.LOD_PURPOSES)
            if not any(
                lod.purpose == purpose and lod.quality_status == C.QUALITY_STATUS_PASSED
                for lod in lods
            )
        ]
        return DesignAssetVersionView(
            id=version.id,
            content_version=version.content_version,
            status=version.status,
            license_status=version.license_status,
            license_name=version.license_name,
            license_source_url=version.license_source_url,
            quality_status=version.quality_status,
            width_mm=version.width_mm,
            depth_mm=version.depth_mm,
            height_mm=version.height_mm,
            default_orientation_deg=version.default_orientation_deg,
            source_uri=version.source_uri,
            source_registry=version.source_registry,
            canonical_frame_version=version.canonical_frame_version,
            canonical_bounds_json=version.canonical_bounds_json,
            canonical_forward_axis=version.canonical_forward_axis,
            lods=[
                DesignAssetLodView(
                    id=lod.id,
                    purpose=lod.purpose,
                    format=lod.format,
                    content_version=lod.content_version,
                    object_path=lod.object_path,
                    preview_url=(
                        self.storage.signed_url(lod.object_path, 600)
                        if self.storage and lod.object_path
                        else None
                    ),
                    mime_type=lod.mime_type,
                    pixel_width=lod.pixel_width,
                    pixel_height=lod.pixel_height,
                    content_hash=lod.content_hash,
                    byte_size=lod.byte_size,
                    quality_status=lod.quality_status,
                )
                for lod in lods
            ],
            missing_purposes=missing,
            activation_issue=self._activation_issue(version),
            created_at=version.created_at,
            updated_at=version.updated_at,
        )

    def _activation_issue(self, version: DesignAssetVersion) -> dict[str, str] | None:
        if version.quality_status != C.QUALITY_STATUS_PASSED:
            return {"code": "quality_not_passed", "message": "整体质量审核必须通过"}
        if not all(
            self._positive(v) for v in (version.width_mm, version.depth_mm, version.height_mm)
        ):
            return {"code": "dimensions_incomplete", "message": "宽、深、高必须为正数"}
        if not version.source_uri:
            return {"code": "source_incomplete", "message": "必须提供源文件来源"}
        if version.canonical_frame_version is None or version.canonical_forward_axis not in {
            "+X",
            "-X",
            "+Z",
            "-Z",
        }:
            return {"code": "canonical_frame_missing", "message": "标准坐标系信息不完整"}
        matrix = version.source_to_canonical_matrix_json
        if (
            not isinstance(matrix, list)
            or len(matrix) != 16
            or not all(
                isinstance(value, int | float) and math.isfinite(float(value)) for value in matrix
            )
        ):
            return {"code": "canonical_matrix_invalid", "message": "必须提供有效的 4×4 标准化矩阵"}
        bounds = version.canonical_bounds_json
        if not isinstance(bounds, dict) or not {"min_m", "max_m"}.issubset(bounds):
            return {"code": "canonical_bounds_missing", "message": "必须提供规范包围盒"}
        lods = {lod.purpose: lod for lod in self._lods(version)}
        for purpose in sorted(C.LOD_PURPOSES):
            lod = lods.get(purpose)
            if lod is None or lod.quality_status != C.QUALITY_STATUS_PASSED:
                return {"code": "lod_missing", "message": f"{purpose} 文件需先完成质量审核"}
            if not lod.object_path or not lod.content_hash or not lod.byte_size:
                return {"code": "lod_invalid", "message": f"{purpose} 文件元数据不完整"}
        return None

    @staticmethod
    def _positive(value: float | None) -> bool:
        return value is not None and math.isfinite(value) and value > 0

    @staticmethod
    def _validate_file(purpose: str, file_name: str, mime_type: str, content: bytes) -> str:
        if purpose not in C.LOD_PURPOSES:
            raise AssetOperationsError("INVALID_LOD_PURPOSE", "不支持的交付文件用途")
        suffix = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
        if purpose == C.LOD_PURPOSE_PLAN_2D:
            if suffix not in {"png", "webp"} or mime_type not in {"image/png", "image/webp"}:
                raise AssetOperationsError("UPLOAD_TYPE_INVALID", "2D 文件必须是 PNG 或 WebP")
            if not (content.startswith(b"\x89PNG") or content.startswith(b"RIFF")):
                raise AssetOperationsError("UPLOAD_SIGNATURE_INVALID", "2D 文件签名无效")
        else:
            if suffix != "glb" or mime_type not in {
                "model/gltf-binary",
                "application/octet-stream",
            }:
                raise AssetOperationsError("UPLOAD_TYPE_INVALID", "3D 文件必须是 GLB")
            if not content.startswith(b"glTF"):
                raise AssetOperationsError("UPLOAD_SIGNATURE_INVALID", "GLB 文件签名无效")
        return suffix
