"""已上架资产按新版派生器原地重新派生（2026-10-11，派生器 v6 修正三角朝向）。

做法最简：不建新版本，把资产生效版本的派生任务删掉旧产物记录后重新排队，Worker 用同一份源模型
重跑；完成后资产自动使用新产物。重跑期间该资产没有可用产物，出图会退回地面足迹。
旧产物文件留在对象存储里（路径按内容哈希，不会被引用）。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.active_artifacts import resolve_asset_binding_snapshot
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.converter_version import (
    ORIENTATION_FIX_GENERATION,
    converter_generation,
)
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetValidationReport,
    DesignAssetVersion,
)

REDERIVE_ACTOR = "script:rederive-fbx6"
_SUCCESS = frozenset({"awaiting_review", "completed"})


class RederiveError(Exception):
    pass


@dataclass(frozen=True)
class RederiveItem:
    asset: DesignAsset
    job: DesignAssetDerivationJob | None

    @property
    def generation(self) -> int | None:
        return converter_generation(self.job)

    @property
    def state(self) -> str:
        """up_to_date / needed / deriving / failed / no_job。"""
        if self.job is None:
            return "no_job"
        if self.job.status in {"queued", "processing"}:
            return "deriving"
        if self.job.status not in _SUCCESS:
            return "failed"
        if (self.generation or 0) >= ORIENTATION_FIX_GENERATION:
            return "up_to_date"
        return "needed"


def _version_job(db: Session, asset: DesignAsset) -> DesignAssetDerivationJob | None:
    """生效版本上、当前派生配置的任务（成功的优先由快照选出；重跑中的按版本查）。"""
    snapshot = resolve_asset_binding_snapshot(db, asset)
    if snapshot.derivation_job_id:
        return db.get(DesignAssetDerivationJob, snapshot.derivation_job_id)
    version_id = snapshot.design_asset_version_id
    if version_id is None:
        return None
    return db.scalars(
        select(DesignAssetDerivationJob)
        .where(
            DesignAssetDerivationJob.tenant_id == asset.tenant_id,
            DesignAssetDerivationJob.design_asset_version_id == version_id,
            DesignAssetDerivationJob.profile_hash == derivation_profile_hash(),
            DesignAssetDerivationJob.deleted_at.is_(None),
        )
        .order_by(DesignAssetDerivationJob.created_at.desc())
        .limit(1)
    ).first()


def list_rederive_items(
    db: Session, *, tenant_id: str, selectors: list[str] | None = None
) -> list[RederiveItem]:
    """已上架资产及其派生状态；selectors 为资产 code 或 id。"""
    wanted = set(selectors or [])
    items = []
    for asset in db.scalars(
        select(DesignAsset)
        .where(
            DesignAsset.tenant_id == tenant_id,
            DesignAsset.deleted_at.is_(None),
            DesignAsset.status == C.ASSET_STATUS_ACTIVE,
        )
        .order_by(DesignAsset.semantic_category, DesignAsset.code)
    ):
        if wanted and asset.code not in wanted and asset.id not in wanted:
            continue
        items.append(RederiveItem(asset=asset, job=_version_job(db, asset)))
    return items


def requeue_rederive(db: Session, item: RederiveItem, *, actor_id: str = REDERIVE_ACTOR) -> None:
    """删除该任务的旧产物记录并重新排队；调用方负责投递队列（或等待定时派发）。"""
    job = item.job
    if job is None or item.state not in {"needed", "failed", "up_to_date"}:
        raise RederiveError(f"{item.asset.code}: 当前状态 {item.state}，不能重新派生")
    version = db.get(DesignAssetVersion, job.design_asset_version_id)
    if (
        version is None
        or version.source_object_path != job.source_object_path
        or version.source_content_hash != job.source_content_hash
        or job.profile_version != DERIVATION_PROFILE_VERSION
        or job.profile_hash != derivation_profile_hash()
    ):
        raise RederiveError(f"{item.asset.code}: 源模型或派生配置已变化，不能原地重跑")
    artifact_ids = select(DesignAssetArtifact.id).where(
        DesignAssetArtifact.derivation_job_id == job.id
    )
    db.execute(
        delete(DesignAssetValidationReport).where(
            DesignAssetValidationReport.derivation_job_id == job.id,
            or_(
                DesignAssetValidationReport.scope == "artifact",
                DesignAssetValidationReport.artifact_id.in_(artifact_ids),
            ),
        )
    )
    db.execute(
        delete(DesignAssetArtifact).where(DesignAssetArtifact.derivation_job_id == job.id)
    )
    job.status = "queued"
    job.current_stage = "queued"
    job.attempt_count = 0
    job.result_manifest_json = None
    job.error_code = None
    job.error_message = None
    job.started_at = None
    job.finished_at = None
    job.updated_by = actor_id
    db.commit()


__all__ = [
    "REDERIVE_ACTOR",
    "RederiveError",
    "RederiveItem",
    "list_rederive_items",
    "requeue_rederive",
]
