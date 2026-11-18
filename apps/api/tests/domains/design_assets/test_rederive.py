"""已上架资产按派生器 v6 原地重新派生：状态判定、重排任务与完成后生效。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.domains.design_assets import constants as C
from app.domains.design_assets.active_artifacts import resolve_asset_binding_snapshot
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetValidationReport,
    DesignAssetVersion,
)
from app.domains.design_assets.rederive import (
    RederiveError,
    list_rederive_items,
    requeue_rederive,
)
from tests.domains.design_assets._ready_asset import seed_ready_asset

TENANT = "tenant-1"
JOB = "job-asset-sofa"


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _report(job_id: str, key: str, scope: str, artifact_id: str | None = None):
    return DesignAssetValidationReport(
        id=f"report-{key}", tenant_id=TENANT, design_asset_id="asset-sofa",
        design_asset_version_id="version-asset-sofa", derivation_job_id=job_id,
        artifact_id=artifact_id, report_key=key, scope=scope, status="passed",
        profile_version=DERIVATION_PROFILE_VERSION, profile_hash=derivation_profile_hash(),
        issues_json=[], metrics_json={}, report_hash="0" * 64,
    )


def _seed(db: Session) -> None:
    seed_ready_asset(
        db, tenant_id=TENANT, asset_id="asset-sofa", code="DA-SOFA", with_optional=True,
    )
    version = db.get(DesignAssetVersion, "version-asset-sofa")
    version.source_object_path = "sources/sofa.fbx"
    version.source_content_hash = "c" * 64
    db.add(_report(JOB, "source-ingestion-v1", "source"))
    db.add(_report(JOB, "artifact:canonical:default", "artifact", "artifact-asset-sofa-canonical"))
    db.commit()


def _item(db: Session):
    (item,) = list_rederive_items(db, tenant_id=TENANT)
    return item


def _finish(db: Session, converter: str) -> None:
    """模拟派生 Worker 成功提交新产物与结果清单。"""
    job = db.get(DesignAssetDerivationJob, JOB)
    job.status = "awaiting_review"
    job.current_stage = "awaiting_review"
    job.result_manifest_json = {"toolchain": {"converter_version": converter}}
    for purpose in ("canonical", "preview_lod1", "preview_lod2", "ai_control"):
        db.add(DesignAssetArtifact(
            id=f"new-{purpose}", tenant_id=TENANT, design_asset_id="asset-sofa",
            design_asset_version_id="version-asset-sofa", derivation_job_id=JOB,
            purpose=purpose, variant="default", format="glb",
            object_path=f"assets/new/{purpose}.glb", mime_type="model/gltf-binary",
            content_hash="f" * 64, byte_size=1000,
            profile_version=DERIVATION_PROFILE_VERSION, profile_hash=derivation_profile_hash(),
            quality_status=C.QUALITY_STATUS_PASSED,
        ))
    db.commit()


def test_states(db: Session) -> None:
    _seed(db)
    assert _item(db).state == "needed"
    db.get(DesignAssetDerivationJob, JOB).result_manifest_json = {
        "toolchain": {"converter_version": "fbx-obj-derivation-v6"}
    }
    db.commit()
    assert _item(db).state == "needed"  # 已修三角朝向但未修拐角法线
    db.get(DesignAssetDerivationJob, JOB).result_manifest_json = {
        "toolchain": {"converter_version": "fbx-obj-derivation-v7"}
    }
    db.commit()
    assert _item(db).state == "needed"  # 已修拐角法线但会丢 FBX 根节点变换
    db.get(DesignAssetDerivationJob, JOB).result_manifest_json = {
        "toolchain": {"converter_version": "fbx-obj-derivation-v8"}
    }
    db.commit()
    assert _item(db).state == "up_to_date"


def test_requeue_clears_old_artifacts_and_queues_same_job(db: Session) -> None:
    _seed(db)
    requeue_rederive(db, _item(db))

    job = db.get(DesignAssetDerivationJob, JOB)
    assert (job.status, job.attempt_count, job.result_manifest_json) == ("queued", 0, None)
    assert db.scalars(
        select(DesignAssetArtifact).where(DesignAssetArtifact.derivation_job_id == JOB)
    ).all() == []
    keys = db.scalars(select(DesignAssetValidationReport.report_key)).all()
    assert keys == ["source-ingestion-v1"]
    # 资产仍是同一版本，重跑期间状态为派生中，不能重复重排
    assert db.get(DesignAsset, "asset-sofa").active_version_id == "version-asset-sofa"
    item = _item(db)
    assert item.state == "deriving"
    with pytest.raises(RederiveError):
        requeue_rederive(db, item)


def test_finished_rederive_is_used_by_asset(db: Session) -> None:
    _seed(db)
    requeue_rederive(db, _item(db))
    _finish(db, "fbx-obj-derivation-v8")

    assert _item(db).state == "up_to_date"
    snapshot = resolve_asset_binding_snapshot(db, db.get(DesignAsset, "asset-sofa"))
    assert snapshot.artifacts[("ai_control", "default")].object_path == "assets/new/ai_control.glb"


def test_requeue_refuses_when_source_changed(db: Session) -> None:
    _seed(db)
    db.get(DesignAssetVersion, "version-asset-sofa").source_content_hash = "d" * 64
    db.commit()
    with pytest.raises(RederiveError):
        requeue_rederive(db, _item(db))
    assert db.get(DesignAssetDerivationJob, JOB).status == "awaiting_review"
