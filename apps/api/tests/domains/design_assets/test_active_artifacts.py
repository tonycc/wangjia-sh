"""resolve_active_artifacts 的 variant 过滤行为（M4-4 appearance_ref 修复）。

appearance_ref 为多角度外观图集（front/right/back/iso 等 variant），非单产物
default。修复前 resolve_active_artifacts 一律只取 variant=default，导致
appearance_ref 被整体过滤、冻结 spec 缺失、渲染时外观参考发不出去。
本测试锁定定案：appearance_ref 取主视图 front，其余 variant 排除；其它
purpose 仍只取 default。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.domains.design_assets import constants as C
from app.domains.design_assets.active_artifacts import resolve_active_artifacts
from app.domains.design_assets.models import DesignAssetArtifact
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


def _appearance_ref(
    *,
    asset_id: str,
    version_id: str,
    job_id: str,
    tenant_id: str,
    variant: str,
) -> DesignAssetArtifact:
    return DesignAssetArtifact(
        id=f"artifact-appearance_ref-{variant}",
        tenant_id=tenant_id,
        design_asset_id=asset_id,
        design_asset_version_id=version_id,
        derivation_job_id=job_id,
        purpose="appearance_ref",
        variant=variant,
        format="png",
        object_path=f"assets/appearance_ref/{variant}.png",
        mime_type="image/png",
        content_hash="d" * 64,
        byte_size=100_000,
        profile_version="v1",
        profile_hash="",
        quality_status=C.QUALITY_STATUS_PASSED,
    )


def test_appearance_ref_picks_front_variant_only(db_session) -> None:
    asset = seed_ready_asset(db_session, tenant_id="system_default")
    version_id = asset.active_version_id
    job_id = f"job-{asset.id}"
    for variant in ("front", "right", "back", "iso"):
        db_session.add(
            _appearance_ref(
                asset_id=asset.id,
                version_id=version_id,
                job_id=job_id,
                tenant_id="system_default",
                variant=variant,
            )
        )
    db_session.commit()

    artifacts = resolve_active_artifacts(db_session, asset)

    appearance = artifacts.get("appearance_ref")
    assert appearance is not None, "appearance_ref(front) 应被解析出来"
    assert appearance.variant == "front"
    # 其余 purpose 不受影响，仍取 default
    assert artifacts["canonical"].variant == "default"
    assert artifacts["preview_lod1"].variant == "default"


@pytest.mark.parametrize("category", ["dining_set", "sofa"])
def test_only_complete_dining_set_exposes_top_as_plan(db_session, category):
    asset = seed_ready_asset(db_session, tenant_id="system_default")
    asset.semantic_category = category
    top = _appearance_ref(
        asset_id=asset.id, version_id=asset.active_version_id,
        job_id=f"job-{asset.id}", tenant_id="system_default", variant="top",
    )
    db_session.add(top)
    db_session.commit()
    artifacts = resolve_active_artifacts(db_session, asset)
    assert (artifacts.get("plan_2d") is top) == (category == "dining_set")
    assert "appearance_ref" not in artifacts


def test_appearance_ref_absent_when_no_front_variant(db_session) -> None:
    asset = seed_ready_asset(db_session, tenant_id="system_default")
    version_id = asset.active_version_id
    job_id = f"job-{asset.id}"
    for variant in ("right", "back", "iso"):  # 无 front
        db_session.add(
            _appearance_ref(
                asset_id=asset.id,
                version_id=version_id,
                job_id=job_id,
                tenant_id="system_default",
                variant=variant,
            )
        )
    db_session.commit()

    artifacts = resolve_active_artifacts(db_session, asset)

    assert "appearance_ref" not in artifacts


def test_binding_snapshot_artifacts_stable_regardless_of_insert_order(
    db_session: Session,
) -> None:
    """反序插入同一组产物，snapshot 迭代顺序仍按 purpose/variant 稳定。"""
    from app.domains.design_assets.active_artifacts import (
        resolve_asset_binding_snapshot,
    )

    asset = seed_ready_asset(db_session, tenant_id="system_default")
    version_id = asset.active_version_id
    job_id = f"job-{asset.id}"
    tenant_id = "system_default"
    # seed 已插入 canonical / preview_lod1；再追加按字母序应排在前面的 purpose，
    # 使插入顺序与 (purpose, variant) 排序相反。
    db_session.add(
        DesignAssetArtifact(
            id="artifact-ai_control",
            tenant_id=tenant_id,
            design_asset_id=asset.id,
            design_asset_version_id=version_id,
            derivation_job_id=job_id,
            purpose="ai_control",
            variant="default",
            format="glb",
            object_path="assets/ai_control.glb",
            mime_type="model/gltf-binary",
            content_hash="e" * 64,
            byte_size=100_000,
            profile_version="v1",
            profile_hash="",
            quality_status=C.QUALITY_STATUS_PASSED,
        )
    )
    db_session.add(
        _appearance_ref(
            asset_id=asset.id,
            version_id=version_id,
            job_id=job_id,
            tenant_id=tenant_id,
            variant="front",
        )
    )
    db_session.commit()

    snapshot = resolve_asset_binding_snapshot(db_session, asset)
    keys = list(snapshot.artifacts.keys())
    assert keys == sorted(keys)
    purposes = [artifact.purpose for artifact in snapshot.artifacts.values()]
    assert purposes == sorted(purposes)
    payload = [(key, art.content_hash) for key, art in snapshot.artifacts.items()]

    rows = list(
        db_session.scalars(
            select(DesignAssetArtifact).where(
                DesignAssetArtifact.design_asset_id == asset.id,
                DesignAssetArtifact.deleted_at.is_(None),
            )
        )
    )
    copied = [
        {
            "purpose": row.purpose,
            "variant": row.variant,
            "format": row.format,
            "object_path": row.object_path,
            "mime_type": row.mime_type,
            "content_hash": row.content_hash,
            "byte_size": row.byte_size,
            "profile_version": row.profile_version,
            "profile_hash": row.profile_hash,
        }
        for row in rows
    ]
    for row in rows:
        db_session.delete(row)
    db_session.flush()
    for index, item in enumerate(reversed(copied)):
        db_session.add(
            DesignAssetArtifact(
                id=f"artifact-rev-{index}",
                tenant_id=tenant_id,
                design_asset_id=asset.id,
                design_asset_version_id=version_id,
                derivation_job_id=job_id,
                quality_status=C.QUALITY_STATUS_PASSED,
                **item,
            )
        )
    db_session.commit()
    reversed_snapshot = resolve_asset_binding_snapshot(db_session, asset)
    reversed_payload = [
        (key, art.content_hash) for key, art in reversed_snapshot.artifacts.items()
    ]
    assert reversed_payload == payload


def test_snapshot_for_job_id_keeps_hidden_artifacts_when_display_hashes_match(
    db_session: Session,
) -> None:
    """展示 LOD 字节相同不能改签当前任务：ai_control 仍必须来自钉定 job。"""
    from datetime import UTC, datetime

    from app.domains.design_assets.active_artifacts import (
        resolve_asset_binding_snapshot,
        resolve_snapshot_for_derivation_job,
    )
    from app.domains.design_assets.artifact_profiles import (
        DERIVATION_PROFILE_VERSION,
        derivation_profile_hash,
    )
    from app.domains.design_assets.models import (
        DesignAssetArtifact,
        DesignAssetDerivationJob,
    )

    asset = seed_ready_asset(db_session, tenant_id="system_default")
    first = resolve_asset_binding_snapshot(db_session, asset)
    job_a_id = first.derivation_job_id
    assert job_a_id is not None
    display_hash = first.artifacts[("preview_lod1", "default")].content_hash
    canonical_hash = first.artifacts[("canonical", "default")].content_hash
    db_session.add(
        DesignAssetArtifact(
            id="artifact-a-ai_control",
            tenant_id="system_default",
            design_asset_id=asset.id,
            design_asset_version_id=asset.active_version_id,
            derivation_job_id=job_a_id,
            purpose="ai_control",
            variant="default",
            format="glb",
            object_path="assets/a/ai_control.glb",
            mime_type="model/gltf-binary",
            content_hash="1" * 64,
            byte_size=1000,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=first.profile_hash or "",
            quality_status=C.QUALITY_STATUS_PASSED,
        )
    )
    job_a = db_session.get(DesignAssetDerivationJob, job_a_id)
    assert job_a is not None
    job_a.finished_at = datetime(2026, 1, 1, tzinfo=UTC)

    job_b_id = f"job-{asset.id}-b"
    profile_hash = derivation_profile_hash()
    db_session.add(
        DesignAssetDerivationJob(
            id=job_b_id,
            tenant_id="system_default",
            design_asset_id=asset.id,
            design_asset_version_id=asset.active_version_id,
            status="completed",
            current_stage="completed",
            source_object_path="sources/sofa-b.fbx",
            source_content_hash="e" * 64,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=profile_hash,
            idempotency_key=f"idem-{asset.id}-b",
            attempt_count=1,
            finished_at=datetime(2026, 8, 1, tzinfo=UTC),
        )
    )
    for purpose, content_hash, object_path in (
        ("canonical", canonical_hash, "assets/b/canonical.glb"),
        ("preview_lod1", display_hash, "assets/b/preview_lod1.glb"),
        ("ai_control", "2" * 64, "assets/b/ai_control.glb"),
    ):
        db_session.add(
            DesignAssetArtifact(
                id=f"artifact-b-{purpose}",
                tenant_id="system_default",
                design_asset_id=asset.id,
                design_asset_version_id=asset.active_version_id,
                derivation_job_id=job_b_id,
                purpose=purpose,
                variant="default",
                format="glb",
                object_path=object_path,
                mime_type="model/gltf-binary",
                content_hash=content_hash,
                byte_size=1000,
                profile_version=DERIVATION_PROFILE_VERSION,
                profile_hash=profile_hash,
                quality_status=C.QUALITY_STATUS_PASSED,
            )
        )
    db_session.commit()

    current = resolve_asset_binding_snapshot(db_session, asset)
    assert current.derivation_job_id == job_b_id
    assert current.artifact_hashes()[("preview_lod1", "default")] == display_hash
    assert current.artifact_hashes()[("ai_control", "default")] == "2" * 64

    pinned = resolve_snapshot_for_derivation_job(db_session, asset, job_a_id)
    assert pinned.derivation_job_id == job_a_id
    assert pinned.artifact_hashes()[("preview_lod1", "default")] == display_hash
    assert pinned.artifact_hashes()[("ai_control", "default")] == "1" * 64
