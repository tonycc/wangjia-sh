"""Design asset catalog service (ASSET-001).

内部服务：租户隔离读取、激活闸、SKU→PBR 解析。不暴露管理 API。
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.integrity import (
    design_asset_integrity_issue,
    pbr_material_integrity_issue,
)
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetLod,
    MaterialAssetBinding,
    PbrMaterialAsset,
)
from app.domains.design_assets.schemas import (
    DesignAssetCreate,
    DesignAssetLodCreate,
    MaterialAssetBindingCreate,
    PbrMaterialAssetCreate,
)
from app.domains.material.models import MaterialSku


class DesignAssetNotFoundError(Exception):
    def __init__(self, asset_id: str) -> None:
        self.asset_id = asset_id
        super().__init__(f"design asset not found: {asset_id}")


class PbrMaterialAssetNotFoundError(Exception):
    def __init__(self, asset_id: str) -> None:
        self.asset_id = asset_id
        super().__init__(f"pbr material asset not found: {asset_id}")


class DesignAssetActivationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class MaterialBindingError(Exception):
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

    def list_active_design_assets(self, *, tenant_id: str) -> list[DesignAsset]:
        rows = self.db_session.scalars(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
                DesignAsset.status == C.ASSET_STATUS_ACTIVE,
            )
        ).all()
        return [row for row in rows if self._is_resolver_ready_design(row)]

    def get_pbr_material_asset(
        self,
        *,
        tenant_id: str,
        asset_id: str,
        include_non_active: bool = False,
    ) -> PbrMaterialAsset:
        asset = self.db_session.scalar(
            select(PbrMaterialAsset).where(
                PbrMaterialAsset.id == asset_id,
                PbrMaterialAsset.tenant_id == tenant_id,
                PbrMaterialAsset.deleted_at.is_(None),
            )
        )
        if asset is None:
            raise PbrMaterialAssetNotFoundError(asset_id)
        if not include_non_active and not self._is_resolver_ready_pbr(asset):
            raise PbrMaterialAssetNotFoundError(asset_id)
        return asset

    def resolve_pbr_for_sku(
        self, *, tenant_id: str, material_sku_id: str
    ) -> PbrMaterialAsset | None:
        binding = self.db_session.scalar(
            select(MaterialAssetBinding).where(
                MaterialAssetBinding.tenant_id == tenant_id,
                MaterialAssetBinding.material_sku_id == material_sku_id,
                MaterialAssetBinding.status == C.BINDING_STATUS_ACTIVE,
                MaterialAssetBinding.is_primary.is_(True),
                MaterialAssetBinding.deleted_at.is_(None),
            )
        )
        if binding is None:
            return None
        try:
            return self.get_pbr_material_asset(
                tenant_id=tenant_id,
                asset_id=binding.pbr_material_asset_id,
                include_non_active=False,
            )
        except PbrMaterialAssetNotFoundError:
            return None

    # ---------------------------------------------------------------- writes
    def create_design_asset(
        self, *, tenant_id: str, data: DesignAssetCreate, actor_id: str | None = None
    ) -> DesignAsset:
        self._validate_status_fields(
            status=C.ASSET_STATUS_DRAFT,
            license_status=data.license_status,
            quality_status=data.quality_status,
        )
        asset = DesignAsset(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            semantic_category=data.semantic_category,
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

    def add_design_asset_lod(
        self,
        *,
        tenant_id: str,
        design_asset_id: str,
        data: DesignAssetLodCreate,
        actor_id: str | None = None,
    ) -> DesignAssetLod:
        asset = self.get_design_asset(
            tenant_id=tenant_id,
            asset_id=design_asset_id,
            include_non_active=True,
        )
        if data.purpose not in C.LOD_PURPOSES:
            raise DesignAssetActivationError(
                "invalid_lod_purpose", f"unsupported purpose {data.purpose!r}"
            )
        if data.format not in C.LOD_FORMATS:
            raise DesignAssetActivationError(
                "invalid_lod_format", f"unsupported format {data.format!r}"
            )
        lod = DesignAssetLod(
            id=str(uuid4()),
            tenant_id=tenant_id,
            design_asset_id=asset.id,
            purpose=data.purpose,
            format=data.format,
            content_version=data.content_version,
            uri=data.uri,
            content_hash=data.content_hash,
            byte_size=data.byte_size,
            triangle_count=data.triangle_count,
            vertex_count=data.vertex_count,
            quality_status=data.quality_status,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db_session.add(lod)
        self.db_session.flush()
        return lod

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

    def create_pbr_material_asset(
        self,
        *,
        tenant_id: str,
        data: PbrMaterialAssetCreate,
        actor_id: str | None = None,
    ) -> PbrMaterialAsset:
        self._validate_status_fields(
            status=C.ASSET_STATUS_DRAFT,
            license_status=data.license_status,
            quality_status=data.quality_status,
        )
        # 风格 tags 与 semantic_category 分离；resolver 以独立类别列硬过滤
        tags = [str(tag) for tag in data.semantic_tags if tag]
        asset = PbrMaterialAsset(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=data.code,
            name=data.name,
            semantic_category=data.semantic_category,
            content_version=data.content_version,
            status=C.ASSET_STATUS_DRAFT,
            license_status=data.license_status,
            license_name=data.license_name,
            license_source_url=data.license_source_url,
            source_uri=data.source_uri,
            source_registry=data.source_registry,
            quality_status=data.quality_status,
            base_color_uri=data.base_color_uri,
            normal_uri=data.normal_uri,
            roughness_uri=data.roughness_uri,
            metallic_uri=data.metallic_uri,
            ao_uri=data.ao_uri,
            texture_set_hash=data.texture_set_hash,
            physical_width_mm=data.physical_width_mm,
            physical_height_mm=data.physical_height_mm,
            render_params_json=data.render_params_json,
            semantic_tags_json=tags or None,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db_session.add(asset)
        self.db_session.flush()
        return asset

    def activate_pbr_material_asset(
        self, *, tenant_id: str, asset_id: str, actor_id: str | None = None
    ) -> PbrMaterialAsset:
        asset = self.get_pbr_material_asset(
            tenant_id=tenant_id, asset_id=asset_id, include_non_active=True
        )
        self._assert_status_allows_activation(asset.status)
        self._assert_pbr_activatable(asset)
        asset.status = C.ASSET_STATUS_ACTIVE
        asset.updated_by = actor_id
        self.db_session.flush()
        return asset

    def bind_sku_to_pbr(
        self,
        *,
        tenant_id: str,
        data: MaterialAssetBindingCreate,
        actor_id: str | None = None,
    ) -> MaterialAssetBinding:
        sku = self.db_session.scalar(
            select(MaterialSku).where(
                MaterialSku.id == data.material_sku_id,
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.deleted_at.is_(None),
            )
        )
        if sku is None:
            raise MaterialBindingError(
                "sku_not_found",
                f"material sku {data.material_sku_id!r} not in tenant",
            )
        pbr = self.get_pbr_material_asset(
            tenant_id=tenant_id,
            asset_id=data.pbr_material_asset_id,
            include_non_active=True,
        )
        if data.status not in C.BINDING_STATUSES:
            raise MaterialBindingError(
                "invalid_binding_status", f"unsupported status {data.status!r}"
            )
        if data.is_primary and data.status == C.BINDING_STATUS_ACTIVE:
            existing = self.db_session.scalar(
                select(MaterialAssetBinding).where(
                    MaterialAssetBinding.tenant_id == tenant_id,
                    MaterialAssetBinding.material_sku_id == data.material_sku_id,
                    MaterialAssetBinding.is_primary.is_(True),
                    MaterialAssetBinding.status == C.BINDING_STATUS_ACTIVE,
                    MaterialAssetBinding.deleted_at.is_(None),
                )
            )
            if existing is not None:
                raise MaterialBindingError(
                    "primary_binding_exists",
                    f"sku {data.material_sku_id} already has active primary binding",
                )
        binding = MaterialAssetBinding(
            id=str(uuid4()),
            tenant_id=tenant_id,
            material_sku_id=sku.id,
            pbr_material_asset_id=pbr.id,
            status=data.status,
            is_primary=data.is_primary,
            notes=data.notes,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db_session.add(binding)
        self.db_session.flush()
        return binding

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

    def _assert_pbr_activatable(self, asset: PbrMaterialAsset) -> None:
        issue = pbr_material_integrity_issue(asset)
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

    @staticmethod
    def _is_resolver_ready_pbr(asset: PbrMaterialAsset) -> bool:
        return (
            asset.status == C.ASSET_STATUS_ACTIVE
            and pbr_material_integrity_issue(asset) is None
        )
