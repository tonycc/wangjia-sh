"""Design asset catalog service (ASSET-001).

内部服务：租户隔离读取与家具资产激活闸。不暴露管理 API。
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.category_registry import ROOM_TYPE_BY_CODE
from app.domains.design_assets.integrity import (
    design_asset_integrity_issue,
)
from app.domains.design_assets.models import (
    DesignAsset,
)
from app.domains.design_assets.schemas import (
    DesignAssetCreate,
)
from app.domains.design_assets.semantic_categories import normalize_semantic_category


class DesignAssetNotFoundError(Exception):
    def __init__(self, asset_id: str) -> None:
        self.asset_id = asset_id
        super().__init__(f"design asset not found: {asset_id}")


class DesignAssetActivationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class DesignAssetCatalogService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    # ------------------------------------------------------------------ reads
    def get_design_asset(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        include_non_active: bool = False,
    ) -> DesignAsset:
        asset = self.db_session.scalar(
            select(DesignAsset).where(
                DesignAsset.id == asset_id,
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
            )
        )
        if asset is None:
            raise DesignAssetNotFoundError(asset_id)
        if not include_non_active and not self._is_resolver_ready_design(asset):
            raise DesignAssetNotFoundError(asset_id)
        return asset

    def get_design_asset_by_code(
        self,
        *,
        tenant_id: str,
        code: str,
        include_non_active: bool = False,
    ) -> DesignAsset | None:
        asset = self.db_session.scalar(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.code == code,
                DesignAsset.deleted_at.is_(None),
            )
        )
        if asset is None:
            return None
        if not include_non_active and not self._is_resolver_ready_design(asset):
            return None
        return asset

    def list_active_design_assets(
        self, *, tenant_id: str, asset_ids: set[str] | None = None,
    ) -> list[DesignAsset]:
        if asset_ids is not None and not asset_ids:
            return []
        query = select(DesignAsset).where(
            DesignAsset.tenant_id == tenant_id,
            DesignAsset.deleted_at.is_(None),
            DesignAsset.status == C.ASSET_STATUS_ACTIVE,
        )
        if asset_ids is not None:
            query = query.where(DesignAsset.id.in_(sorted(asset_ids)))
        rows = self.db_session.scalars(query).all()
        return [row for row in rows if self._is_resolver_ready_design(row)]

    # ---------------------------------------------------------------- writes
    def create_design_asset(
        self, *, tenant_id: str, data: DesignAssetCreate, actor_id: str | None = None
    ) -> DesignAsset:
        self._validate_status_fields(
            status=C.ASSET_STATUS_DRAFT,
            license_status=data.license_status,
            quality_status=data.quality_status,
        )
        try:
            semantic_category = normalize_semantic_category(
                self.db, tenant_id, data.semantic_category
            )
        except ValueError as error:
            raise DesignAssetActivationError(
                "invalid_semantic_category", "unsupported semantic category"
            ) from error
        applicable_room_type_codes = list(
            dict.fromkeys(
                str(value).strip().lower()
                for value in data.applicable_room_type_codes
                if str(value).strip()
            )
        )
        if any(code not in ROOM_TYPE_BY_CODE for code in applicable_room_type_codes):
            raise DesignAssetActivationError(
                "invalid_room_type", "unsupported applicable room type"
            )
        asset = DesignAsset(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            semantic_category=semantic_category,
            applicable_room_type_codes_json=applicable_room_type_codes,
            asset_kind=data.asset_kind,
            content_version=data.content_version,
            status=C.ASSET_STATUS_DRAFT,
            license_status=data.license_status,
            license_name=data.license_name,
            license_source_url=data.license_source_url,
            source_uri=data.source_uri,
            source_registry=data.source_registry,
            quality_status=data.quality_status,
            width_mm=data.width_mm,
            depth_mm=data.depth_mm,
            height_mm=data.height_mm,
            default_orientation_deg=data.default_orientation_deg,
            anchor_json=data.anchor_json,
            bounding_box_json=data.bounding_box_json,
            thumbnail_url=data.thumbnail_url,
            canonical_frame_version=data.canonical_frame_version,
            source_to_canonical_matrix_json=data.source_to_canonical_matrix_json,
            canonical_bounds_json=data.canonical_bounds_json,
            canonical_forward_axis=data.canonical_forward_axis,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db_session.add(asset)
        self.db_session.flush()
        return asset

    def activate_design_asset(
        self, *, tenant_id: str, asset_id: str, actor_id: str | None = None
    ) -> DesignAsset:
        asset = self.get_design_asset(
            tenant_id=tenant_id, asset_id=asset_id, include_non_active=True
        )
        self._assert_status_allows_activation(asset.status)
        self._assert_design_asset_activatable(asset)
        asset.status = C.ASSET_STATUS_ACTIVE
        asset.updated_by = actor_id
        self.db_session.flush()
        return asset

    # ----------------------------------------------------------- activation
    @staticmethod
    def _assert_status_allows_activation(status: str) -> None:
        if status not in C.ACTIVATABLE_STATUSES:
            raise DesignAssetActivationError(
                "status_not_activatable",
                f"cannot activate from status {status!r}; "
                f"allowed={sorted(C.ACTIVATABLE_STATUSES)}",
            )

    def _assert_design_asset_activatable(self, asset: DesignAsset) -> None:
        issue = design_asset_integrity_issue(self.db_session, asset)
        if issue is not None:
            raise DesignAssetActivationError(issue.code, issue.message)

    @staticmethod
    def _validate_status_fields(
        *, status: str, license_status: str, quality_status: str
    ) -> None:
        if status not in C.ASSET_STATUSES:
            raise DesignAssetActivationError(
                "invalid_status", f"unsupported status {status!r}"
            )
        if license_status not in C.LICENSE_STATUSES:
            raise DesignAssetActivationError(
                "invalid_license_status",
                f"unsupported license_status {license_status!r}",
            )
        if quality_status not in C.QUALITY_STATUSES:
            raise DesignAssetActivationError(
                "invalid_quality_status",
                f"unsupported quality_status {quality_status!r}",
            )

    def _is_resolver_ready_design(self, asset: DesignAsset) -> bool:
        return (
            asset.status == C.ASSET_STATUS_ACTIVE
            and design_asset_integrity_issue(self.db_session, asset) is None
        )
