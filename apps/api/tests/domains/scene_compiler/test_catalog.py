"""catalog.load_ready_design_assets 三产物（plan_2d/preview_lod1/preview_lod2）挑取测试。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.domains.scene_compiler.catalog import load_ready_design_assets
from tests.domains.design_assets._ready_asset import seed_ready_asset


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def test_ready_asset_picks_plan_2d_and_preview_lod2(db_session: Session) -> None:
    seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, with_optional=True)
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    assert len(ready) == 1
    asset = ready[0]
    assert asset.plan_2d is not None
    assert asset.plan_2d.purpose == "plan_2d"
    assert asset.plan_2d.format == "webp"
    assert asset.preview_lod2 is not None
    assert asset.preview_lod2.purpose == "preview_lod2"
    assert asset.preview_lod2.byte_size == 800_000
    # preview_lod / render_lod 均指向 preview_lod1，不把 canonical 下发给 C 端
    assert asset.preview_lod.purpose == "preview_lod1"
    assert asset.render_lod.purpose == "preview_lod1"
    assert asset.render_lod.id == asset.preview_lod.id
    assert asset.render_lod.uri == asset.preview_lod.uri
    assert "canonical" not in asset.render_lod.uri


def test_ready_asset_without_optional_lods_still_ready(db_session: Session) -> None:
    """存量资产无 plan_2d/preview_lod2 仍 ready（可选下发，不降级）。"""
    seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, with_optional=False)
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    assert len(ready) == 1
    assert ready[0].plan_2d is None
    assert ready[0].preview_lod2 is None
    assert ready[0].preview_lod is not None
    assert ready[0].render_lod is not None
    assert ready[0].render_lod.id == ready[0].preview_lod.id
    assert ready[0].render_lod.uri == ready[0].preview_lod.uri


def test_ready_asset_disambiguates_multiple_profiles(db_session: Session) -> None:
    """同 version 存在多套不同 profile 的成功任务时，编译器挑当前 profile 最新任务。"""
    from datetime import UTC, datetime

    from app.domains.design_assets.artifact_profiles import (
        DERIVATION_PROFILE_VERSION,
    )
    from app.domains.design_assets.models import (
        DesignAssetArtifact,
        DesignAssetDerivationJob,
    )

    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, with_optional=False)
    # 旧 profile 任务（finished_at 更旧）
    old_job_id = "job-asset-1-old"
    db_session.add(
        DesignAssetDerivationJob(
            id=old_job_id,
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=f"version-{asset.id}",
            status="awaiting_review",
            current_stage="awaiting_review",
            source_object_path="sources/sofa-old.fbx",
            source_content_hash="d" * 64,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash="old-profile-hash",
            idempotency_key="idem-old",
            attempt_count=1,
            finished_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    db_session.add(
        DesignAssetArtifact(
            id="artifact-old-preview",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=f"version-{asset.id}",
            derivation_job_id=old_job_id,
            purpose="preview_lod1",
            variant="default",
            format="glb",
            object_path="assets/old-preview.glb",
            mime_type="model/gltf-binary",
            content_hash="e" * 64,
            byte_size=999_999,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash="old-profile-hash",
            quality_status="passed",
        )
    )
    db_session.commit()

    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    assert len(ready) == 1
    # 当前 profile 的任务应优先（seed_ready_asset 用的是 derivation_profile_hash()）
    assert ready[0].preview_lod.byte_size == 2_000_000
    assert ready[0].preview_lod.id == "artifact-asset-1-preview_lod1"
    assert ready[0].derivation_job_id == f"job-{asset.id}"
