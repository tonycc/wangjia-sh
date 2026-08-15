"""Seed manifest and idempotent import tests (no network)."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.domains.design_assets import constants as C
from app.domains.design_assets.models import DesignAsset, DesignAssetLod
from app.domains.design_assets.seed import (
    SEED_FURNITURE_MODELS,
    seed_furniture_manifest,
    seed_miniapp_furniture_design_assets,
)
from app.domains.identity.base import _AuditedBase


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")

    def _fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    event.listen(engine, "connect", _fk)
    _AuditedBase.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def test_manifest_covers_exactly_eleven_miniapp_models() -> None:
    manifest = seed_furniture_manifest()
    assert len(manifest) == 11
    assert len(SEED_FURNITURE_MODELS) == 11
    codes = [row["code"] for row in manifest]
    assert codes == [m.file for m in SEED_FURNITURE_MODELS]
    assert set(codes) == {
        "closet_m34223",
        "coffee_table_marina",
        "designer_vessel_on_wooden_vanity_unit",
        "dlx_-_wooden_sideboard",
        "dining_set",
        "double_bed_3",
        "lamp",
        "low_poly_bedside_table",
        "sofa",
        "toilet",
        "tv_stand_merlin",
    }
    categories_by_code = {
        row["code"]: row["semantic_category"] for row in manifest
    }
    assert categories_by_code["closet_m34223"] == "wardrobe"
    assert categories_by_code["coffee_table_marina"] == "coffee_table"
    assert categories_by_code["toilet"] == "toilet"
    for row in manifest:
        assert row["status"] == C.ASSET_STATUS_DRAFT
        assert row["license_status"] == C.LICENSE_STATUS_UNVERIFIED
        assert row["quality_status"] == C.QUALITY_STATUS_PENDING
        assert row["source_uri"].startswith(C.FURNITURE_MODEL_BASE_URL)
        assert row["source_uri"].endswith(".glb")
        assert row["preview_lod"]["purpose"] == C.LOD_PURPOSE_PREVIEW
        assert row["preview_lod"].get("content_hash") is None


def test_seed_is_idempotent_and_preserves_manual_fields(db_session: Session) -> None:
    first = seed_miniapp_furniture_design_assets(db_session)
    assert first["assets"] == 11
    assert first["lods"] == 11
    asset_count = db_session.scalar(select(func.count()).select_from(DesignAsset))
    lod_count = db_session.scalar(select(func.count()).select_from(DesignAssetLod))
    assert asset_count == 11
    assert lod_count == 11

    sofa = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert sofa is not None
    sofa.license_status = C.LICENSE_STATUS_VERIFIED
    sofa.license_name = "manual-review"
    sofa.width_mm = 2200
    sofa.depth_mm = 900
    sofa.height_mm = 800
    sofa.quality_status = C.QUALITY_STATUS_PASSED
    db_session.commit()

    second = seed_miniapp_furniture_design_assets(db_session)
    assert second["assets"] == 0
    assert second["lods"] == 0
    assert db_session.scalar(select(func.count()).select_from(DesignAsset)) == 11

    reloaded = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert reloaded is not None
    assert reloaded.license_name == "manual-review"
    assert reloaded.width_mm == 2200
    assert reloaded.quality_status == C.QUALITY_STATUS_PASSED


def test_seed_does_not_perform_network_io(db_session: Session) -> None:
    with patch("urllib.request.urlopen") as urlopen:
        seed_miniapp_furniture_design_assets(db_session)
        urlopen.assert_not_called()
    with patch("httpx.Client") as client_cls:
        seed_miniapp_furniture_design_assets(db_session)
        client_cls.assert_not_called()


def test_seed_ids_are_tenant_scoped(db_session: Session) -> None:
    from app.domains.design_assets.seed import seed_design_asset_id

    a = seed_miniapp_furniture_design_assets(db_session, tenant_id="tenant-a")
    b = seed_miniapp_furniture_design_assets(db_session, tenant_id="tenant-b")
    assert a["assets"] == 11
    assert b["assets"] == 11
    assert (
        db_session.scalar(select(func.count()).select_from(DesignAsset)) == 22
    )
    sofa_a = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == "tenant-a", DesignAsset.code == "sofa"
        )
    )
    sofa_b = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == "tenant-b", DesignAsset.code == "sofa"
        )
    )
    assert sofa_a is not None and sofa_b is not None
    assert sofa_a.id != sofa_b.id
    assert sofa_a.id == seed_design_asset_id("tenant-a", "sofa")
    assert sofa_b.id == seed_design_asset_id("tenant-b", "sofa")


def test_seed_revives_soft_deleted_original_seed_state(db_session: Session) -> None:
    from app.domains.identity.base import now_utc

    seed_miniapp_furniture_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    sofa = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert sofa is not None
    # 仍保持 draft/unverified/pending
    assert sofa.status == C.ASSET_STATUS_DRAFT
    sofa.deleted_at = now_utc()
    lod = db_session.scalar(
        select(DesignAssetLod).where(DesignAssetLod.design_asset_id == sofa.id)
    )
    assert lod is not None
    lod.deleted_at = now_utc()
    db_session.commit()

    result = seed_miniapp_furniture_design_assets(
        db_session, tenant_id=DEFAULT_TENANT_ID
    )
    assert result["revived_assets"] == 1
    assert result["revived_lods"] == 1
    assert result["assets"] == 0
    assert result["skipped_soft_deleted"] == []

    reloaded = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert reloaded is not None
    assert reloaded.deleted_at is None
    lod_reloaded = db_session.scalar(
        select(DesignAssetLod).where(DesignAssetLod.design_asset_id == sofa.id)
    )
    assert lod_reloaded is not None
    assert lod_reloaded.deleted_at is None


def test_seed_skips_soft_deleted_manual_assets(db_session: Session) -> None:
    """手工创建的同 code 软删除行不得被 seed 恢复。"""
    from uuid import uuid4

    from app.domains.identity.base import now_utc

    db_session.add(
        DesignAsset(
            id=str(uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            code="sofa",
            name="手工沙发",
            semantic_category="sofa",
            asset_kind=C.ASSET_KIND_FURNITURE,
            content_version=C.SEED_CONTENT_VERSION,
            status=C.ASSET_STATUS_DRAFT,
            license_status=C.LICENSE_STATUS_UNVERIFIED,
            quality_status=C.QUALITY_STATUS_PENDING,
            source_uri="https://example.com/manual-sofa.glb",
            source_registry="manual",
            default_orientation_deg=0.0,
            deleted_at=now_utc(),
        )
    )
    db_session.commit()

    result = seed_miniapp_furniture_design_assets(
        db_session, tenant_id=DEFAULT_TENANT_ID
    )
    assert "sofa" in result["skipped_non_seed"]
    assert result["revived_assets"] == 0
    # 其余 10 个仍可新建
    assert result["assets"] == 10

    sofa = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert sofa is not None
    assert sofa.deleted_at is not None
    assert sofa.source_registry == "manual"
    assert db_session.scalar(
        select(func.count()).select_from(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == sofa.id
        )
    ) == 0


def test_seed_skips_live_manual_same_code_without_attaching_lod(
    db_session: Session,
) -> None:
    from uuid import uuid4

    db_session.add(
        DesignAsset(
            id=str(uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            code="sofa",
            name="手工沙发",
            semantic_category="sofa",
            asset_kind=C.ASSET_KIND_FURNITURE,
            content_version=C.SEED_CONTENT_VERSION,
            status=C.ASSET_STATUS_DRAFT,
            license_status=C.LICENSE_STATUS_UNVERIFIED,
            quality_status=C.QUALITY_STATUS_PENDING,
            source_uri="https://example.com/manual-sofa.glb",
            source_registry="manual",
            default_orientation_deg=0.0,
        )
    )
    db_session.commit()

    result = seed_miniapp_furniture_design_assets(
        db_session, tenant_id=DEFAULT_TENANT_ID
    )
    assert "sofa" in result["skipped_non_seed"]
    assert result["assets"] == 10
    assert result["lods"] == 10
    sofa = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert sofa is not None
    assert sofa.source_registry == "manual"
    assert db_session.scalar(
        select(func.count()).select_from(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == sofa.id
        )
    ) == 0


def test_seed_does_not_revive_soft_deleted_lod_on_active_seed_asset(
    db_session: Session,
) -> None:
    from app.domains.design_assets.constants import (
        LOD_PURPOSE_PREVIEW,
        LOD_PURPOSE_RENDER,
        QUALITY_STATUS_PASSED,
    )
    from app.domains.identity.base import now_utc

    seed_miniapp_furniture_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    sofa = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert sofa is not None
    sofa.status = C.ASSET_STATUS_ACTIVE
    sofa.license_status = C.LICENSE_STATUS_VERIFIED
    sofa.license_name = "reviewed"
    sofa.quality_status = C.QUALITY_STATUS_PASSED
    sofa.width_mm = 2200
    sofa.depth_mm = 900
    sofa.height_mm = 800

    preview = db_session.scalar(
        select(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == sofa.id,
            DesignAssetLod.purpose == LOD_PURPOSE_PREVIEW,
        )
    )
    assert preview is not None
    preview.content_hash = "a" * 64
    preview.quality_status = QUALITY_STATUS_PASSED
    preview.deleted_at = now_utc()

    # 补齐 render LOD 使激活态完整；软删 preview 后 resolver 应隐藏
    db_session.add(
        DesignAssetLod(
            id=f"{sofa.id}-render",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=sofa.id,
            purpose=LOD_PURPOSE_RENDER,
            format=C.LOD_FORMAT_GLB,
            content_version=C.SEED_CONTENT_VERSION,
            uri=sofa.source_uri or "https://example.com/sofa-render.glb",
            content_hash="b" * 64,
            quality_status=QUALITY_STATUS_PASSED,
        )
    )
    db_session.commit()

    from app.domains.design_assets.service import (
        DesignAssetCatalogService,
        DesignAssetNotFoundError,
    )

    svc = DesignAssetCatalogService(db_session)
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=DEFAULT_TENANT_ID, asset_id=sofa.id)

    result = seed_miniapp_furniture_design_assets(
        db_session, tenant_id=DEFAULT_TENANT_ID
    )
    assert result["revived_lods"] == 0
    assert result["assets"] == 0

    db_session.refresh(preview)
    assert preview.deleted_at is not None
    with pytest.raises(DesignAssetNotFoundError):
        svc.get_design_asset(tenant_id=DEFAULT_TENANT_ID, asset_id=sofa.id)


def test_seed_skips_soft_deleted_active_assets(db_session: Session) -> None:
    from app.domains.identity.base import now_utc

    seed_miniapp_furniture_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    sofa = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert sofa is not None
    sofa.status = C.ASSET_STATUS_ACTIVE
    sofa.license_status = C.LICENSE_STATUS_VERIFIED
    sofa.license_name = "reviewed"
    sofa.quality_status = C.QUALITY_STATUS_PASSED
    sofa.width_mm = 2200
    sofa.depth_mm = 900
    sofa.height_mm = 800
    sofa.deleted_at = now_utc()
    db_session.commit()

    result = seed_miniapp_furniture_design_assets(
        db_session, tenant_id=DEFAULT_TENANT_ID
    )
    assert result["revived_assets"] == 0
    assert result["assets"] == 0
    assert result["skipped_soft_deleted"] == ["sofa"]

    reloaded = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.tenant_id == DEFAULT_TENANT_ID,
            DesignAsset.code == "sofa",
        )
    )
    assert reloaded is not None
    assert reloaded.deleted_at is not None
    assert reloaded.status == C.ASSET_STATUS_ACTIVE
