"""Operations-facing design asset workflow.

This layer deliberately uses the existing S3-compatible Storage abstraction.
Production can point it at private COS and local development at MinIO; no vendor
SDK or storage endpoint is leaked into the domain API.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol, cast
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import Storage, StorageBackendError, StorageObjectNotFoundError
from app.db.models import StyleTemplate
from app.domains.design_assets import constants as C
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.category_registry import ROOM_TYPE_BY_CODE
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetReview,
    DesignAssetSemanticCategory,
    DesignAssetSourceUploadIntent,
    DesignAssetStyleBinding,
    DesignAssetValidationReport,
    DesignAssetVersion,
)
from app.domains.design_assets.schemas import (
    DesignAssetArtifactView,
    DesignAssetCreateRequest,
    DesignAssetDerivationJobView,
    DesignAssetOperationsDetail,
    DesignAssetOperationsView,
    DesignAssetSemanticCategoryCreateRequest,
    DesignAssetSemanticCategoryUpdateRequest,
    DesignAssetSourceUploadIntentRequest,
    DesignAssetSourceUploadIntentView,
    DesignAssetSourceView,
    DesignAssetUpdateRequest,
    DesignAssetValidationReportView,
    DesignAssetVersionCreateRequest,
    DesignAssetVersionUpdateRequest,
    DesignAssetVersionView,
)
from app.domains.design_assets.semantic_categories import (
    LAYOUT_CATEGORY_CODES,
    normalize_semantic_category,
    resolve_category,
)
from app.domains.design_assets.source_ingestion import (
    SOURCE_UPLOAD_URL_EXPIRES_SECONDS,
    SourceIngestionError,
    inspect_source_object,
    validate_source_upload_request,
)

logger = logging.getLogger(__name__)


class AssetOperationsError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class AssetOperationsNotFound(AssetOperationsError):
    def __init__(self, message: str = "3D 家具不存在") -> None:
        super().__init__("DESIGN_ASSET_NOT_FOUND", message, 404)


class DesignAssetDerivationQueue(Protocol):
    def enqueue_design_asset_derivation(self, job_id: str) -> None: ...


class DesignAssetOperationsService:
    def __init__(
        self,
        db: Session,
        storage: Storage | None = None,
        derivation_queue: DesignAssetDerivationQueue | None = None,
        derivation_max_attempts: int = 3,
    ) -> None:
        if derivation_max_attempts <= 0:
            raise ValueError("derivation max attempts must be positive")
        self.db = db
        self.storage = storage
        self.derivation_queue = derivation_queue
        self.derivation_max_attempts = derivation_max_attempts

    # ---- Semantic category management ----

    def create_semantic_category(
        self,
        *,
        tenant_id: str,
        data: DesignAssetSemanticCategoryCreateRequest,
        actor_id: str,
    ) -> dict:
        code = (data.code or "").strip().lower()
        if not code:
            code = self._generate_semantic_category_code(tenant_id)
        elif not re.fullmatch(r"[a-z0-9][a-z0-9_]{0,63}", code):
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_CODE_INVALID",
                "类别编码仅支持小写字母、数字、下划线，且须以字母或数字开头",
            )
        if data.layout_category is not None and data.layout_category not in LAYOUT_CATEGORY_CODES:
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_LAYOUT_INVALID",
                "请选择受支持的布局类别",
            )
        existing = resolve_category(self.db, tenant_id, code, enabled_only=False)
        if existing is not None:
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_CONFLICT",
                f"类别编码 {code} 已存在",
                409,
            )
        # 软删除记录仍受 (tenant_id, code) 唯一约束约束：resolve_category 已过滤 deleted_at，
        # 需单独检查软删占用，避免重建同 code 时由 flush 抛出未处理 IntegrityError(500)
        soft_deleted = self.db.scalars(
            select(DesignAssetSemanticCategory.id).where(
                DesignAssetSemanticCategory.tenant_id == tenant_id,
                DesignAssetSemanticCategory.code == code,
                DesignAssetSemanticCategory.deleted_at.is_not(None),
            )
        ).first()
        if soft_deleted is not None:
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_CONFLICT",
                f"类别编码 {code} 已被删除的类别占用，请更换编码",
                409,
            )
        for alias in data.aliases:
            if resolve_category(self.db, tenant_id, alias, enabled_only=False) is not None:
                raise AssetOperationsError(
                    "SEMANTIC_CATEGORY_ALIAS_CONFLICT",
                    f"别名 {alias} 已被占用",
                    409,
                )
        row = DesignAssetSemanticCategory(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=code,
            label=data.label.strip(),
            layout_category=data.layout_category,
            aliases_json=[a.strip().lower() for a in data.aliases if a.strip()],
            enabled=True,
            sort_order=1000,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(row)
        self.db.flush()
        return self._semantic_category_view(row)

    def update_semantic_category(
        self,
        *,
        tenant_id: str,
        code: str,
        data: DesignAssetSemanticCategoryUpdateRequest,
        actor_id: str,
    ) -> dict:
        row = self._tenant_semantic_category(tenant_id, code)
        if data.layout_category is not None and data.layout_category not in LAYOUT_CATEGORY_CODES:
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_LAYOUT_INVALID",
                "请选择受支持的布局类别",
            )
        if data.label is not None:
            row.label = data.label.strip()
        # 区分「未提交」与「显式清空」：仅当字段出现在请求里才更新，允许置 None
        if "layout_category" in data.model_fields_set:
            row.layout_category = data.layout_category
        if data.aliases is not None:
            aliases = [a.strip().lower() for a in data.aliases if a.strip()]
            for alias in aliases:
                hit = resolve_category(self.db, tenant_id, alias, enabled_only=False)
                if hit is not None and hit.id != row.id:
                    raise AssetOperationsError(
                        "SEMANTIC_CATEGORY_ALIAS_CONFLICT",
                        f"别名 {alias} 已被占用",
                        409,
                    )
            row.aliases_json = aliases
        if data.enabled is not None:
            row.enabled = data.enabled
        row.updated_by = actor_id
        self.db.flush()
        return self._semantic_category_view(row)

    def delete_semantic_category(self, *, tenant_id: str, code: str, actor_id: str) -> None:
        row = self._tenant_semantic_category(tenant_id, code)
        in_use = self.db.scalar(
            select(DesignAsset.id).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.semantic_category == row.code,
                DesignAsset.deleted_at.is_(None),
            )
        )
        if in_use is not None:
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_IN_USE",
                "该类别下仍有 3D 家具，无法删除",
                409,
            )
        row.deleted_at = datetime.now(UTC)
        row.updated_by = actor_id
        self.db.flush()

    def _tenant_semantic_category(
        self, tenant_id: str, code: str
    ) -> DesignAssetSemanticCategory:
        row = self.db.scalar(
            select(DesignAssetSemanticCategory).where(
                DesignAssetSemanticCategory.tenant_id == tenant_id,
                DesignAssetSemanticCategory.code == code.strip().lower(),
                DesignAssetSemanticCategory.deleted_at.is_(None),
            )
        )
        if row is None:
            raise AssetOperationsError(
                "SEMANTIC_CATEGORY_NOT_FOUND",
                "类别不存在或不可编辑（全局类别不支持修改）",
                404,
            )
        return row

    @staticmethod
    def _semantic_category_view(row: DesignAssetSemanticCategory) -> dict:
        return {
            "code": row.code,
            "label": row.label,
            "layout_category": row.layout_category,
            "aliases": list(row.aliases_json or []),
            "enabled": row.enabled,
            "custom": row.tenant_id != DesignAssetSemanticCategory.GLOBAL_TENANT_ID,
        }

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
        try:
            semantic_category = normalize_semantic_category(
                self.db, tenant_id, data.semantic_category
            )
        except ValueError as error:
            raise AssetOperationsError(
                "DESIGN_ASSET_SEMANTIC_CATEGORY_INVALID",
                "请选择受支持的语义类别",
            ) from error
        applicable_room_type_codes = self._normalize_applicable_room_type_codes(
            data.applicable_room_type_codes
        )
        version_id = str(uuid4())
        asset_uuid = uuid4()
        asset_id = str(asset_uuid)
        asset = DesignAsset(
            id=asset_id,
            tenant_id=tenant_id,
            code=self._generate_asset_code(tenant_id),
            name=data.name,
            semantic_category=semantic_category,
            applicable_room_type_codes_json=applicable_room_type_codes,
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
        semantic_category = asset.semantic_category
        if data.semantic_category is not None:
            try:
                semantic_category = normalize_semantic_category(
                    self.db, tenant_id, data.semantic_category
                )
            except ValueError as error:
                raise AssetOperationsError(
                    "DESIGN_ASSET_SEMANTIC_CATEGORY_INVALID",
                    "请选择受支持的语义类别",
                ) from error
        applicable_room_type_codes = list(asset.applicable_room_type_codes_json or [])
        if data.applicable_room_type_codes is not None:
            applicable_room_type_codes = self._normalize_applicable_room_type_codes(
                data.applicable_room_type_codes
            )
        category_changed = semantic_category != asset.semantic_category
        room_scope_changed = set(applicable_room_type_codes) != set(
            asset.applicable_room_type_codes_json or []
        )
        if category_changed and not self._classification_editable(asset):
            raise AssetOperationsError(
                "DESIGN_ASSET_CLASSIFICATION_LOCKED",
                "源模型入库并开始派生后，物品类别不可直接修改；请新建 3D 家具后重新派生审核",
                409,
            )
        if room_scope_changed and not self._room_scope_editable(asset):
            raise AssetOperationsError(
                "DESIGN_ASSET_ROOM_SCOPE_LOCKED",
                "已退役或阻断的资产不可修改适用空间",
                409,
            )
        if data.name is not None:
            asset.name = data.name
        asset.semantic_category = semantic_category
        asset.applicable_room_type_codes_json = applicable_room_type_codes
        asset.updated_by = actor_id
        if data.style_template_ids is not None:
            self._replace_style_bindings(
                tenant_id, asset_id, data.style_template_ids, actor_id
            )
        self.db.flush()
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def _replace_style_bindings(
        self,
        tenant_id: str,
        asset_id: str,
        style_template_ids: list[str],
        actor_id: str,
    ) -> None:
        # 全量替换：未绑定任何风格 = 通用资产（所有风格兜底）。
        requested = list(dict.fromkeys(style_template_ids))
        if requested:
            found = set(
                self.db.scalars(
                    select(StyleTemplate.id).where(StyleTemplate.id.in_(requested))
                ).all()
            )
            missing = [sid for sid in requested if sid not in found]
            if missing:
                raise AssetOperationsError(
                    "STYLE_TEMPLATE_NOT_FOUND",
                    f"风格模板不存在：{', '.join(missing)}",
                    422,
                )
        existing = self.db.scalars(
            select(DesignAssetStyleBinding).where(
                DesignAssetStyleBinding.tenant_id == tenant_id,
                DesignAssetStyleBinding.design_asset_id == asset_id,
                DesignAssetStyleBinding.deleted_at.is_(None),
            )
        ).all()
        for row in existing:
            self.db.delete(row)
        self.db.flush()
        for index, template_id in enumerate(requested):
            self.db.add(
                DesignAssetStyleBinding(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    design_asset_id=asset_id,
                    style_template_id=template_id,
                    priority=index,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )

    def _style_template_ids(self, tenant_id: str, asset_id: str) -> list[str]:
        rows = self.db.scalars(
            select(DesignAssetStyleBinding)
            .where(
                DesignAssetStyleBinding.tenant_id == tenant_id,
                DesignAssetStyleBinding.design_asset_id == asset_id,
                DesignAssetStyleBinding.deleted_at.is_(None),
            )
            .order_by(DesignAssetStyleBinding.priority, DesignAssetStyleBinding.created_at)
        ).all()
        return [row.style_template_id for row in rows]

    @staticmethod
    def _normalize_applicable_room_type_codes(values: list[str]) -> list[str]:
        requested = list(
            dict.fromkeys(str(value).strip().lower() for value in values if str(value).strip())
        )
        invalid = [code for code in requested if code not in ROOM_TYPE_BY_CODE]
        if invalid:
            raise AssetOperationsError(
                "DESIGN_ASSET_ROOM_TYPE_INVALID",
                f"不支持的适用空间：{', '.join(invalid)}",
            )
        return requested

    def _classification_editable(self, asset: DesignAsset) -> bool:
        if asset.status != C.ASSET_STATUS_DRAFT:
            return False
        version = self._projected_version(asset)
        if version is None:
            return True
        return not self._source_ready(version) and not self._derivation_jobs(version)

    @staticmethod
    def _room_scope_editable(asset: DesignAsset) -> bool:
        return asset.status in C.ACTIVATABLE_STATUSES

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

    def create_source_upload_intent(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        data: DesignAssetSourceUploadIntentRequest,
        actor_id: str,
    ) -> DesignAssetSourceUploadIntentView:
        if self.storage is None:
            raise AssetOperationsError("OBJECT_STORAGE_UNAVAILABLE", "对象存储未配置", 503)
        version = self._version(tenant_id, asset_id, version_id, for_update=True)
        if version.status != C.ASSET_STATUS_DRAFT:
            raise AssetOperationsError("ASSET_VERSION_NOT_DRAFT", "只有草稿版本可上传源文件", 409)
        try:
            source_format = validate_source_upload_request(
                data.file_name, data.mime_type, data.byte_size
            )
        except SourceIngestionError as error:
            raise AssetOperationsError(error.code, error.message) from error

        normalized_file_name = data.file_name.strip()
        normalized_mime_type = data.mime_type.split(";", 1)[0].strip().lower()
        request_hash = self._canonical_hash(
            {
                "byte_size": data.byte_size,
                "file_name": normalized_file_name,
                "mime_type": normalized_mime_type,
            }
        )
        existing = self.db.scalar(
            select(DesignAssetSourceUploadIntent).where(
                DesignAssetSourceUploadIntent.tenant_id == tenant_id,
                DesignAssetSourceUploadIntent.design_asset_version_id == version_id,
                DesignAssetSourceUploadIntent.idempotency_key == data.idempotency_key,
                DesignAssetSourceUploadIntent.deleted_at.is_(None),
            )
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise AssetOperationsError(
                    "UPLOAD_IDEMPOTENCY_CONFLICT",
                    "相同幂等键对应了不同源文件请求",
                    409,
                )
            return self._source_upload_intent_view(existing)
        if self._source_ready(version):
            raise AssetOperationsError(
                "SOURCE_ALREADY_UPLOADED",
                "当前版本已完成源文件上传，请创建新版本后替换",
                409,
            )

        now = datetime.now(UTC)
        pending = self.db.scalar(
            select(DesignAssetSourceUploadIntent).where(
                DesignAssetSourceUploadIntent.tenant_id == tenant_id,
                DesignAssetSourceUploadIntent.design_asset_version_id == version_id,
                DesignAssetSourceUploadIntent.status == "pending",
                DesignAssetSourceUploadIntent.deleted_at.is_(None),
            )
        )
        if pending is not None:
            if self._as_utc(pending.expires_at) > now:
                if pending.request_hash == request_hash:
                    return self._source_upload_intent_view(pending)
                # A new operator choice supersedes the previous authorization.
                # The old signed URL may remain usable until its short expiry, but
                # its intent can no longer be completed and never becomes a source.
                pending.status = "expired"
                pending.updated_by = actor_id
            else:
                pending.status = "expired"
                pending.updated_by = actor_id

        intent_id = str(uuid4())
        staging_path = (
            f"design-assets/{tenant_id}/{asset_id}/{version_id}/"
            f"source-staging/{intent_id}.{source_format}"
        )
        intent = DesignAssetSourceUploadIntent(
            id=intent_id,
            tenant_id=tenant_id,
            design_asset_id=asset_id,
            design_asset_version_id=version_id,
            idempotency_key=data.idempotency_key,
            request_hash=request_hash,
            status="pending",
            file_name=normalized_file_name,
            source_format=source_format,
            mime_type=normalized_mime_type,
            byte_size=data.byte_size,
            staging_object_path=staging_path,
            expires_at=now + timedelta(seconds=SOURCE_UPLOAD_URL_EXPIRES_SECONDS),
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(intent)
        self.db.flush()
        return self._source_upload_intent_view(intent)

    def complete_source_upload(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        upload_intent_id: str,
        actor_id: str,
    ) -> DesignAssetOperationsDetail:
        if self.storage is None:
            raise AssetOperationsError("OBJECT_STORAGE_UNAVAILABLE", "对象存储未配置", 503)
        version = self._version(tenant_id, asset_id, version_id, for_update=True)
        intent = self.db.scalar(
            select(DesignAssetSourceUploadIntent)
            .where(
                DesignAssetSourceUploadIntent.id == upload_intent_id,
                DesignAssetSourceUploadIntent.tenant_id == tenant_id,
                DesignAssetSourceUploadIntent.design_asset_id == asset_id,
                DesignAssetSourceUploadIntent.design_asset_version_id == version_id,
                DesignAssetSourceUploadIntent.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if intent is None:
            raise AssetOperationsError("UPLOAD_INTENT_NOT_FOUND", "源文件上传意图不存在", 404)
        if intent.status == "completed":
            return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)
        if version.status != C.ASSET_STATUS_DRAFT:
            raise AssetOperationsError("ASSET_VERSION_NOT_DRAFT", "只有草稿版本可完成源上传", 409)
        if intent.status != "pending" or self._as_utc(intent.expires_at) <= datetime.now(UTC):
            intent.status = "expired"
            intent.updated_by = actor_id
            self.db.flush()
            raise AssetOperationsError("UPLOAD_INTENT_EXPIRED", "源文件上传意图已过期", 409)

        try:
            stat = self.storage.stat_object(intent.staging_object_path)
        except StorageObjectNotFoundError as error:
            raise AssetOperationsError(
                "UPLOAD_OBJECT_MISSING", "未找到已上传的源文件对象", 422
            ) from error
        except StorageBackendError as error:
            raise AssetOperationsError(
                "OBJECT_STORAGE_UNAVAILABLE", "对象存储读取失败", 503
            ) from error
        if stat.size_bytes != intent.byte_size:
            raise AssetOperationsError(
                "UPLOAD_OBJECT_MISMATCH", "对象大小与上传意图不一致", 422
            )
        actual_mime = stat.content_type.split(";", 1)[0].strip().lower()
        if actual_mime != intent.mime_type:
            raise AssetOperationsError(
                "UPLOAD_OBJECT_MISMATCH", "对象 MIME 与上传意图不一致", 422
            )
        if stat.metadata.get("upload-intent-id") != intent.id:
            raise AssetOperationsError(
                "UPLOAD_OBJECT_MISMATCH", "对象上传意图元数据不匹配", 422
            )

        try:
            opened = self.storage.open_object(intent.staging_object_path)
            source_hash = inspect_source_object(
                opened.body,
                expected_byte_size=intent.byte_size,
                source_format=intent.source_format,
            )
        except SourceIngestionError as error:
            raise AssetOperationsError(error.code, error.message, 422) from error
        except (StorageObjectNotFoundError, StorageBackendError) as error:
            raise AssetOperationsError(
                "OBJECT_STORAGE_UNAVAILABLE", "对象存储读取失败", 503
            ) from error

        final_path = (
            f"design-assets/{tenant_id}/{asset_id}/{version_id}/"
            f"source/{source_hash}.{intent.source_format}"
        )
        try:
            copied = self.storage.copy_object(
                intent.staging_object_path,
                final_path,
                intent.mime_type,
                metadata={
                    "sha256": source_hash,
                    "upload-intent-id": intent.id,
                },
            )
        except StorageBackendError as error:
            raise AssetOperationsError(
                "OBJECT_STORAGE_UNAVAILABLE", "源文件归档失败", 503
            ) from error
        if copied.size_bytes != intent.byte_size or copied.content_type != intent.mime_type:
            raise AssetOperationsError("UPLOAD_OBJECT_MISMATCH", "归档源文件元数据异常", 422)

        version.source_file_name = intent.file_name
        version.source_format = intent.source_format
        version.source_mime_type = intent.mime_type
        version.source_object_path = final_path
        version.source_content_hash = source_hash
        version.source_byte_size = intent.byte_size
        version.source_uri = f"storage://{final_path}"
        version.source_registry = "managed_object_storage"
        version.quality_status = C.QUALITY_STATUS_PENDING
        version.updated_by = actor_id

        intent.status = "completed"
        intent.final_object_path = final_path
        intent.source_content_hash = source_hash
        intent.completed_at = datetime.now(UTC)
        intent.updated_by = actor_id

        profile_hash = derivation_profile_hash()
        job = self.db.scalar(
            select(DesignAssetDerivationJob).where(
                DesignAssetDerivationJob.tenant_id == tenant_id,
                DesignAssetDerivationJob.design_asset_version_id == version_id,
                DesignAssetDerivationJob.source_content_hash == source_hash,
                DesignAssetDerivationJob.profile_hash == profile_hash,
                DesignAssetDerivationJob.deleted_at.is_(None),
            )
        )
        if job is None:
            job = DesignAssetDerivationJob(
                id=str(uuid4()),
                tenant_id=tenant_id,
                design_asset_id=asset_id,
                design_asset_version_id=version_id,
                status="queued",
                current_stage="queued",
                source_object_path=final_path,
                source_content_hash=source_hash,
                profile_version=DERIVATION_PROFILE_VERSION,
                profile_hash=profile_hash,
                idempotency_key=self._canonical_hash(
                    {
                        "profile_hash": profile_hash,
                        "source_content_hash": source_hash,
                        "version_id": version_id,
                    }
                ),
                created_by=actor_id,
                updated_by=actor_id,
            )
            self.db.add(job)
            self.db.flush()
            self._record_source_validation_report(
                version=version,
                job=job,
                actor_id=actor_id,
            )

        # External object finalization has no cross-system transaction. Commit the
        # durable source/job identity before deleting the exact staging object;
        # a cleanup failure leaves an auditable orphan, never a missing source.
        self.db.commit()
        try:
            self.storage.delete_object(intent.staging_object_path)
        except StorageBackendError:
            logger.warning("failed to remove source staging object %s", intent.staging_object_path)
        if self.derivation_queue is not None and job.status == "queued":
            try:
                self.derivation_queue.enqueue_design_asset_derivation(job.id)
            except Exception:  # noqa: BLE001 - periodic dispatcher recovers durable queued work
                logger.exception("failed to enqueue design asset derivation job %s", job.id)
        return self.get_asset(tenant_id=tenant_id, asset_id=asset_id)

    def list_derivation_jobs(
        self, *, tenant_id: str, asset_id: str, version_id: str
    ) -> list[DesignAssetDerivationJobView]:
        version = self._version(tenant_id, asset_id, version_id)
        return [self._derivation_job_view(job) for job in self._derivation_jobs(version)]

    def retry_derivation_job(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        job_id: str,
        actor_id: str,
    ) -> DesignAssetDerivationJobView:
        version = self._version(tenant_id, asset_id, version_id)
        if version.status != C.ASSET_STATUS_DRAFT:
            raise AssetOperationsError(
                "ASSET_VERSION_NOT_DRAFT", "只有草稿版本可重试模型派生", 409
            )
        job = self.db.scalar(
            select(DesignAssetDerivationJob)
            .where(
                DesignAssetDerivationJob.id == job_id,
                DesignAssetDerivationJob.tenant_id == tenant_id,
                DesignAssetDerivationJob.design_asset_id == asset_id,
                DesignAssetDerivationJob.design_asset_version_id == version_id,
                DesignAssetDerivationJob.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if job is None:
            raise AssetOperationsError("DERIVATION_JOB_NOT_FOUND", "模型派生任务不存在", 404)
        if job.status != "failed":
            raise AssetOperationsError(
                "DERIVATION_JOB_NOT_FAILED", "只有失败的模型派生任务可重试", 409
            )
        if job.attempt_count >= self.derivation_max_attempts:
            raise AssetOperationsError(
                "DERIVATION_ATTEMPTS_EXHAUSTED", "模型派生重试次数已耗尽", 409
            )
        if (
            version.source_object_path != job.source_object_path
            or version.source_content_hash != job.source_content_hash
            or job.profile_version != DERIVATION_PROFILE_VERSION
            or job.profile_hash != derivation_profile_hash()
        ):
            raise AssetOperationsError(
                "DERIVATION_JOB_IDENTITY_CHANGED",
                "源模型或派生配置已变化，请创建新的内容版本",
                409,
            )
        existing_artifact = self.db.scalar(
            select(DesignAssetArtifact.id).where(
                DesignAssetArtifact.tenant_id == tenant_id,
                DesignAssetArtifact.derivation_job_id == job_id,
                DesignAssetArtifact.deleted_at.is_(None),
            )
        )
        if existing_artifact is not None:
            raise AssetOperationsError(
                "DERIVATION_ARTIFACT_CONFLICT", "任务已存在派生产物，不能重新执行", 409
            )

        failure_issue = {
            "code": job.error_code or "DERIVATION_FAILED",
            "message": job.error_message or "模型派生失败",
        }
        report_document = {
            "scope": "job",
            "status": "failed",
            "profile_hash": job.profile_hash,
            "metrics": {"attempt_count": job.attempt_count},
            "issues": [failure_issue],
        }
        self.db.add(
            DesignAssetValidationReport(
                id=str(uuid4()),
                tenant_id=tenant_id,
                design_asset_id=asset_id,
                design_asset_version_id=version_id,
                derivation_job_id=job.id,
                artifact_id=None,
                report_key=f"retry-evidence:{job.attempt_count}",
                scope="job",
                status="failed",
                profile_version=job.profile_version,
                profile_hash=job.profile_hash,
                issues_json=[failure_issue],
                metrics_json={"attempt_count": job.attempt_count},
                report_hash=self._canonical_hash(report_document),
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        job.status = "queued"
        job.current_stage = "queued"
        job.result_manifest_json = None
        job.error_code = None
        job.error_message = None
        job.started_at = None
        job.finished_at = None
        job.updated_by = actor_id
        self.db.commit()
        if self.derivation_queue is not None:
            try:
                self.derivation_queue.enqueue_design_asset_derivation(job.id)
            except Exception:  # noqa: BLE001 - periodic dispatcher recovers durable queued work
                logger.exception("failed to enqueue retried design asset derivation job %s", job.id)
        return self._derivation_job_view(job)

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
        # ASSET-ROOT-001：人审结论只落在 version.quality_status / 后续 asset 状态；
        # artifacts 不可变、派生即 passed，产物层不再叠加人审（原 lods 循环已删除）。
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

    def _generate_semantic_category_code(self, tenant_id: str) -> str:
        # 留空时自动生成 C + 8 位 hex，按租户唯一约束重试兜底。
        for _ in range(C.SEMANTIC_CATEGORY_CODE_GENERATE_MAX_ATTEMPTS):
            code = (
                f"{C.SEMANTIC_CATEGORY_CODE_PREFIX}"
                f"{uuid4().hex[:C.SEMANTIC_CATEGORY_CODE_RANDOM_LENGTH]}"
            ).lower()
            exists = self.db.scalar(
                select(DesignAssetSemanticCategory.id).where(
                    DesignAssetSemanticCategory.tenant_id == tenant_id,
                    DesignAssetSemanticCategory.code == code,
                )
            )
            if exists is None:
                return code
        raise AssetOperationsError(
            "SEMANTIC_CATEGORY_CODE_GENERATE_FAILED",
            "类别编码生成失败，请重试",
        )

    def _generate_asset_code(self, tenant_id: str) -> str:
        # 8 位 hex 在单租户内碰撞概率低，仍按租户唯一约束重试兜底。
        for _ in range(C.ASSET_CODE_GENERATE_MAX_ATTEMPTS):
            code = f"{C.ASSET_CODE_PREFIX}{uuid4().hex[:C.ASSET_CODE_RANDOM_LENGTH].upper()}"
            exists = self.db.scalar(
                select(DesignAsset.id).where(
                    DesignAsset.tenant_id == tenant_id,
                    DesignAsset.code == code,
                )
            )
            if exists is None:
                return code
        raise AssetOperationsError(
            "DESIGN_ASSET_CODE_GENERATE_FAILED",
            "资产编码生成失败，请重试",
        )

    def _version(
        self,
        tenant_id: str,
        asset_id: str,
        version_id: str,
        *,
        for_update: bool = False,
    ) -> DesignAssetVersion:
        stmt = select(DesignAssetVersion).where(
            DesignAssetVersion.id == version_id,
            DesignAssetVersion.tenant_id == tenant_id,
            DesignAssetVersion.design_asset_id == asset_id,
            DesignAssetVersion.deleted_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        version = self.db.scalar(stmt)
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

    def _derivation_jobs(self, version: DesignAssetVersion) -> list[DesignAssetDerivationJob]:
        return list(
            self.db.scalars(
                select(DesignAssetDerivationJob)
                .where(
                    DesignAssetDerivationJob.tenant_id == version.tenant_id,
                    DesignAssetDerivationJob.design_asset_version_id == version.id,
                    DesignAssetDerivationJob.deleted_at.is_(None),
                )
                .order_by(DesignAssetDerivationJob.created_at.desc())
            ).all()
        )

    def _artifacts(self, version: DesignAssetVersion) -> list[DesignAssetArtifact]:
        return list(
            self.db.scalars(
                select(DesignAssetArtifact)
                .where(
                    DesignAssetArtifact.tenant_id == version.tenant_id,
                    DesignAssetArtifact.design_asset_version_id == version.id,
                    DesignAssetArtifact.deleted_at.is_(None),
                )
                .order_by(DesignAssetArtifact.purpose, DesignAssetArtifact.variant)
            ).all()
        )

    def _validation_reports(
        self, version: DesignAssetVersion
    ) -> list[DesignAssetValidationReport]:
        return list(
            self.db.scalars(
                select(DesignAssetValidationReport)
                .where(
                    DesignAssetValidationReport.tenant_id == version.tenant_id,
                    DesignAssetValidationReport.design_asset_version_id == version.id,
                    DesignAssetValidationReport.deleted_at.is_(None),
                )
                .order_by(DesignAssetValidationReport.report_key)
            ).all()
        )

    def _asset_view(self, asset: DesignAsset) -> DesignAssetOperationsView:
        version = self._projected_version(asset)
        version_view = self._version_view(version) if version else None
        readiness = self._readiness(version) if version else self._empty_readiness()
        jobs = self._derivation_jobs(version) if version else []
        return DesignAssetOperationsView(
            id=asset.id,
            code=asset.code,
            name=asset.name,
            semantic_category=asset.semantic_category,
            applicable_room_type_codes=list(asset.applicable_room_type_codes_json or []),
            classification_editable=(
                asset.status == C.ASSET_STATUS_DRAFT
                and not readiness["source_ready"]
                and not jobs
            ),
            room_scope_editable=self._room_scope_editable(asset),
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
            source_ready=readiness["source_ready"],
            catalog_ready=readiness["catalog_ready"],
            mobile_ready=readiness["mobile_ready"],
            ai_ready=readiness["ai_ready"],
            derivation_status=(jobs[0].status if jobs else "not_started"),
            missing_purposes=(
                version_view.missing_purposes if version_view else list(C.ARTIFACT_PURPOSES)
            ),
            activation_issue=(version_view.activation_issue if version_view else None),
            style_template_ids=self._style_template_ids(asset.tenant_id, asset.id),
            updated_at=asset.updated_at,
        )

    def _version_view(self, version: DesignAssetVersion | None) -> DesignAssetVersionView | None:
        if version is None:
            return None
        jobs = self._derivation_jobs(version)
        artifacts = self._artifacts(version)
        reports = self._validation_reports(version)
        default_artifacts = [a for a in artifacts if a.variant == "default"]
        missing = [
            purpose
            for purpose in sorted(C.ARTIFACT_PURPOSES)
            if not any(
                a.purpose == purpose and a.quality_status == C.QUALITY_STATUS_PASSED
                for a in default_artifacts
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
            source=(
                DesignAssetSourceView(
                    file_name=version.source_file_name or "",
                    format=cast(Literal["fbx", "obj", "zip"], version.source_format),
                    mime_type=version.source_mime_type or "application/octet-stream",
                    object_path=version.source_object_path or "",
                    content_hash=version.source_content_hash or "",
                    byte_size=version.source_byte_size or 0,
                )
                if self._source_ready(version)
                else None
            ),
            canonical_frame_version=version.canonical_frame_version,
            canonical_bounds_json=version.canonical_bounds_json,
            canonical_forward_axis=version.canonical_forward_axis,
            derivation_jobs=[self._derivation_job_view(job) for job in jobs],
            artifacts=[self._artifact_view(artifact) for artifact in artifacts],
            validation_reports=[self._validation_report_view(report) for report in reports],
            missing_purposes=missing,
            activation_issue=self._activation_issue(version),
            created_at=version.created_at,
            updated_at=version.updated_at,
        )

    def _activation_issue(self, version: DesignAssetVersion) -> dict[str, str] | None:
        if version.quality_status != C.QUALITY_STATUS_PASSED:
            return {"code": "quality_not_passed", "message": "整体质量审核必须通过"}
        if self._source_ready(version):
            readiness = self._readiness(version)
            if not readiness["catalog_ready"]:
                return {
                    "code": "catalog_artifacts_incomplete",
                    "message": "标准化主模型尚未完成自动派生与检查",
                }
            if not readiness["mobile_ready"]:
                return {
                    "code": "mobile_artifacts_incomplete",
                    "message": "小程序双 LOD 预览尚未完成自动派生与检查",
                }
            return None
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
        arts = {
            a.purpose: a for a in self._artifacts(version) if a.variant == "default"
        }
        # 激活必需集合：preview_lod2 初期为可选下发（见 C 端交付计划），不计入激活闸，
        # 避免存量已激活/待激活资产因缺 preview_lod2 被 lod_missing 挡住。
        activation_purposes = sorted(C.ARTIFACT_PURPOSES - {C.ARTIFACT_PURPOSE_PREVIEW_LOD2})
        for purpose in activation_purposes:
            art = arts.get(purpose)
            if art is None or art.quality_status != C.QUALITY_STATUS_PASSED:
                return {"code": "lod_missing", "message": f"{purpose} 文件需先完成质量审核"}
            if not art.object_path or not art.content_hash or not art.byte_size:
                return {"code": "lod_invalid", "message": f"{purpose} 文件元数据不完整"}
        return None

    def _source_upload_intent_view(
        self, intent: DesignAssetSourceUploadIntent
    ) -> DesignAssetSourceUploadIntentView:
        if self.storage is None:
            raise AssetOperationsError("OBJECT_STORAGE_UNAVAILABLE", "对象存储未配置", 503)
        now = datetime.now(UTC)
        if intent.status == "pending" and self._as_utc(intent.expires_at) <= now:
            intent.status = "expired"
        upload_url = None
        required_headers: dict[str, str] = {}
        if intent.status == "pending":
            required_headers = {
                "Content-Type": intent.mime_type,
                "x-amz-meta-upload-intent-id": intent.id,
            }
            upload_url = self.storage.presigned_put_url(
                intent.staging_object_path,
                intent.mime_type,
                SOURCE_UPLOAD_URL_EXPIRES_SECONDS,
                metadata={"upload-intent-id": intent.id},
            )
        return DesignAssetSourceUploadIntentView(
            id=intent.id,
            status=intent.status,
            upload_url=upload_url,
            object_path=intent.staging_object_path,
            required_headers=required_headers,
            expires_at=intent.expires_at,
        )

    def _derivation_job_view(
        self, job: DesignAssetDerivationJob
    ) -> DesignAssetDerivationJobView:
        return DesignAssetDerivationJobView(
            id=job.id,
            status=job.status,
            current_stage=job.current_stage,
            source_content_hash=job.source_content_hash,
            profile_version=job.profile_version,
            profile_hash=job.profile_hash,
            attempt_count=job.attempt_count,
            max_attempts=self.derivation_max_attempts,
            retryable=(
                job.status == "failed" and job.attempt_count < self.derivation_max_attempts
            ),
            error_code=job.error_code,
            error_message=job.error_message,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _artifact_view(self, artifact: DesignAssetArtifact) -> DesignAssetArtifactView:
        return DesignAssetArtifactView(
            id=artifact.id,
            derivation_job_id=artifact.derivation_job_id,
            purpose=artifact.purpose,
            variant=artifact.variant,
            format=artifact.format,
            mime_type=artifact.mime_type,
            object_path=artifact.object_path,
            preview_url=(
                self.storage.signed_url(artifact.object_path, 600)
                if self.storage
                else None
            ),
            content_hash=artifact.content_hash,
            byte_size=artifact.byte_size,
            triangle_count=artifact.triangle_count,
            vertex_count=artifact.vertex_count,
            material_count=artifact.material_count,
            draw_call_count=artifact.draw_call_count,
            max_texture_edge_px=artifact.max_texture_edge_px,
            max_image_edge_px=artifact.max_image_edge_px,
            profile_version=artifact.profile_version,
            profile_hash=artifact.profile_hash,
            quality_status=artifact.quality_status,
            created_at=artifact.created_at,
        )

    @staticmethod
    def _validation_report_view(
        report: DesignAssetValidationReport,
    ) -> DesignAssetValidationReportView:
        return DesignAssetValidationReportView(
            id=report.id,
            derivation_job_id=report.derivation_job_id,
            artifact_id=report.artifact_id,
            report_key=report.report_key,
            scope=report.scope,
            status=report.status,
            profile_version=report.profile_version,
            profile_hash=report.profile_hash,
            issues=list(report.issues_json),
            metrics=dict(report.metrics_json),
            report_hash=report.report_hash,
            created_at=report.created_at,
        )

    def _record_source_validation_report(
        self,
        *,
        version: DesignAssetVersion,
        job: DesignAssetDerivationJob,
        actor_id: str,
    ) -> None:
        metrics = {
            "byte_size": version.source_byte_size,
            "source_format": version.source_format,
        }
        report_document = {
            "issues": [],
            "metrics": metrics,
            "profile_hash": job.profile_hash,
            "profile_version": job.profile_version,
            "scope": "source",
            "status": "passed",
        }
        self.db.add(
            DesignAssetValidationReport(
                id=str(uuid4()),
                tenant_id=version.tenant_id,
                design_asset_id=version.design_asset_id,
                design_asset_version_id=version.id,
                derivation_job_id=job.id,
                artifact_id=None,
                report_key="source-ingestion-v1",
                scope="source",
                status="passed",
                profile_version=job.profile_version,
                profile_hash=job.profile_hash,
                issues_json=[],
                metrics_json=metrics,
                report_hash=self._canonical_hash(report_document),
                created_by=actor_id,
                updated_by=actor_id,
            )
        )

    def _readiness(self, version: DesignAssetVersion) -> dict[str, bool]:
        artifacts = [
            artifact
            for artifact in self._artifacts(version)
            if artifact.quality_status == C.QUALITY_STATUS_PASSED
            and artifact.profile_hash == derivation_profile_hash()
        ]
        purposes = {artifact.purpose for artifact in artifacts}
        source_ready = self._source_ready(version)
        return {
            "source_ready": source_ready,
            "catalog_ready": (
                source_ready
                and "canonical" in purposes
                and self._canonical_metadata_ready(version)
            ),
            "mobile_ready": {"preview_lod1", "preview_lod2"}.issubset(purposes),
            "ai_ready": "ai_control" in purposes and "appearance_ref" in purposes,
        }

    @staticmethod
    def _empty_readiness() -> dict[str, bool]:
        return {
            "source_ready": False,
            "catalog_ready": False,
            "mobile_ready": False,
            "ai_ready": False,
        }

    @staticmethod
    def _source_ready(version: DesignAssetVersion) -> bool:
        return bool(
            version.source_file_name
            and version.source_format in {"fbx", "obj", "zip"}
            and version.source_mime_type
            and version.source_object_path
            and C.is_sha256_hex(version.source_content_hash)
            and version.source_byte_size
            and version.source_byte_size > 0
        )

    @classmethod
    def _canonical_metadata_ready(cls, version: DesignAssetVersion) -> bool:
        matrix = version.source_to_canonical_matrix_json
        bounds = version.canonical_bounds_json
        return bool(
            all(
                cls._positive(value)
                for value in (version.width_mm, version.depth_mm, version.height_mm)
            )
            and version.canonical_frame_version is not None
            and version.canonical_forward_axis in {"+X", "-X", "+Z", "-Z"}
            and isinstance(matrix, list)
            and len(matrix) == 16
            and all(
                isinstance(value, int | float) and math.isfinite(float(value))
                for value in matrix
            )
            and isinstance(bounds, dict)
            and {"min_m", "max_m"}.issubset(bounds)
        )

    @staticmethod
    def _canonical_hash(document: dict[str, object]) -> str:
        encoded = json.dumps(
            document,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    @staticmethod
    def _positive(value: float | None) -> bool:
        return value is not None and math.isfinite(value) and value > 0
