"""从派生产物（artifacts）解析某资产「当前生效版本」的生效 LOD 集合。

ASSET-ROOT-001 单表根治：编译器 / 完整性闸 / resolver 统一改读
`design_asset_artifacts`，不再经 `design_asset_lods` 投影。本模块是唯一的
读取与消歧入口，供 `scene_compiler.catalog` 与 `design_assets.integrity` 共用，
避免两处各写一份消歧逻辑再分裂。

消歧规则（与实施计划 §4 P1 写死一致）——「激活闸严格、下发路径宽容」：
  1. 取该资产生效版本下「成功任务」（status ∈ {awaiting_review, completed}）的
     artifacts；其中若存在「当前派生配置 profile」的任务，只在该集合内挑，
     否则回退到全部成功任务（宽容兜底，保证 profile 升级不黑屏）；
  2. 候选集合内按任务 finished_at 取最新；
  3. 仍并列时按 artifact id 排序取首（保证确定性）。
正常时间线（profile 只前进）下与「最新优先」行为一致；分歧只在 profile 回滚
场景，此时「当前 profile 优先」正确（避免继续下发被回滚掉的产物）。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.artifact_profiles import derivation_profile_hash
from app.domains.design_assets.models import DesignAssetArtifact, DesignAssetDerivationJob

# 成功任务状态（与 derivation_service.DERIVATION_TERMINAL_STATUSES 同源）
_SUCCESS_STATUSES = frozenset({"awaiting_review", "completed"})

# C 端生效所需的新 purpose 词汇（替代旧 preview/render 投影）
PURPOSE_CANONICAL = "canonical"
PURPOSE_PREVIEW_LOD1 = "preview_lod1"
PURPOSE_PREVIEW_LOD2 = "preview_lod2"
PURPOSE_PLAN_2D = "plan_2d"
# appearance_ref 为多角度外观图集，variant ∈ {front,right,back,iso,...}；
# M4-4 定案冻结只钉主视图 front 一张。
PURPOSE_APPEARANCE_REF = "appearance_ref"
APPEARANCE_REF_DEFAULT_VARIANT = "front"


def _active_version_id(db_session: Session, asset) -> str | None:
    """资产当前生效版本 id。优先 active_version_id；否则取最新版本。"""

    active = getattr(asset, "active_version_id", None)
    if active:
        return active
    from app.domains.design_assets.models import DesignAssetVersion

    row = db_session.scalars(
        select(DesignAssetVersion.id)
        .where(
            DesignAssetVersion.tenant_id == asset.tenant_id,
            DesignAssetVersion.design_asset_id == asset.id,
            DesignAssetVersion.deleted_at.is_(None),
        )
        .order_by(DesignAssetVersion.created_at.desc())
        .limit(1)
    ).first()
    return row


def _successful_jobs(
    db_session: Session, *, tenant_id: str, version_id: str
) -> list[DesignAssetDerivationJob]:
    return list(
        db_session.scalars(
            select(DesignAssetDerivationJob).where(
                DesignAssetDerivationJob.tenant_id == tenant_id,
                DesignAssetDerivationJob.design_asset_version_id == version_id,
                DesignAssetDerivationJob.deleted_at.is_(None),
                DesignAssetDerivationJob.status.in_(sorted(_SUCCESS_STATUSES)),
            )
        ).all()
    )


def _pick_job(jobs: list[DesignAssetDerivationJob]) -> DesignAssetDerivationJob | None:
    """按消歧规则挑出生效任务：当前 profile 优先（无则全部成功任务）→ finished_at 最新 → id。"""

    if not jobs:
        return None
    current = derivation_profile_hash()
    current_profile = [j for j in jobs if j.profile_hash == current]
    candidates = current_profile or jobs

    def _key(job: DesignAssetDerivationJob):
        # finished_at 可能为 None（历史数据），退到 created_at，再退空串保证可比
        finished = job.finished_at or job.created_at
        return (finished, job.id)

    candidates.sort(key=_key, reverse=True)
    return candidates[0]


def resolve_active_artifacts(
    db_session: Session, asset
) -> dict[str, DesignAssetArtifact]:
    """返回该资产生效版本下、生效任务的 artifacts（按 purpose 索引，仅取 default variant）。

    无生效版本或无成功任务时返回空 dict。
    """

    version_id = _active_version_id(db_session, asset)
    if version_id is None:
        return {}
    jobs = _successful_jobs(db_session, tenant_id=asset.tenant_id, version_id=version_id)
    job = _pick_job(jobs)
    if job is None:
        return {}
    artifacts = db_session.scalars(
        select(DesignAssetArtifact).where(
            DesignAssetArtifact.tenant_id == asset.tenant_id,
            DesignAssetArtifact.derivation_job_id == job.id,
            DesignAssetArtifact.deleted_at.is_(None),
            DesignAssetArtifact.quality_status == C.QUALITY_STATUS_PASSED,
        )
    )
    result: dict[str, DesignAssetArtifact] = {}
    for artifact in artifacts:
        if (
            getattr(asset, "semantic_category", None) == "dining_set"
            and artifact.purpose == PURPOSE_APPEARANCE_REF
            and artifact.variant == "top"
        ):
            # 复用已派生的真实俯视外观图；保留产物自身 purpose/身份供校验。
            result[PURPOSE_PLAN_2D] = artifact
            continue
        # appearance_ref 为多角度外观图集（front/right/back/iso 等 variant），
        # 非单产物 default；M4-4 定案冻结只钉主视图 front 一张进 bundle。
        # 其余 purpose（canonical/preview_lod*/plan_2d/ai_control）仍取 default。
        if artifact.purpose == PURPOSE_APPEARANCE_REF:
            if artifact.variant != APPEARANCE_REF_DEFAULT_VARIANT:
                continue
        elif artifact.variant != "default":
            continue
        # 同一 job 内 purpose+variant 唯一（表唯一约束），无需再消歧
        result[artifact.purpose] = artifact
    return result


# binding token 纳入摘要的产物集合（purpose, variant）：缺失也必须以 null 进摘要，
# 使「预览时无 ai_control、后来派生成功」令旧 token 失效而非静默改变渲染方式。
BINDING_TOKEN_PURPOSES: tuple[tuple[str, str], ...] = (
    ("plan_2d", "default"),
    ("preview_lod1", "default"),
    ("preview_lod2", "default"),
    ("canonical", "default"),
    ("ai_control", "default"),
    (PURPOSE_APPEARANCE_REF, APPEARANCE_REF_DEFAULT_VARIANT),
    (PURPOSE_APPEARANCE_REF, "top"),
)


@dataclass(frozen=True)
class AssetBindingSnapshot:
    """单 slot 资产绑定的完整不可变快照（layout/preview/freeze 共用唯一事实源）。

    同一次解析确定 version + derivation job + profile + 完整 artifact 集，供
    binding_token 签发/校验与冻结落 SceneSpec——避免 layout/preview/freeze 三套
    选 job 逻辑各自漂移。artifact 按 (purpose, variant) 索引，含缺失标记。
    """

    resolved: bool
    asset_id: str | None
    design_asset_version_id: str | None
    derivation_job_id: str | None
    profile_hash: str | None
    # (purpose, variant) -> artifact（只含 BINDING_TOKEN_PURPOSES 中实际存在的）
    artifacts: dict[tuple[str, str], DesignAssetArtifact]
    reason_code: str | None = None
    content_version: str | None = None

    def artifact_hashes(self) -> dict[tuple[str, str], str | None]:
        """按 BINDING_TOKEN_PURPOSES 顺序返回 content_hash（缺失为 None）。"""
        return {
            key: (self.artifacts[key].content_hash if key in self.artifacts else None)
            for key in BINDING_TOKEN_PURPOSES
        }


def _load_job_artifacts(
    db_session: Session, *, tenant_id: str, job_id: str
) -> dict[tuple[str, str], DesignAssetArtifact]:
    rows = db_session.scalars(
        select(DesignAssetArtifact)
        .where(
            DesignAssetArtifact.tenant_id == tenant_id,
            DesignAssetArtifact.derivation_job_id == job_id,
            DesignAssetArtifact.deleted_at.is_(None),
            DesignAssetArtifact.quality_status == C.QUALITY_STATUS_PASSED,
        )
        .order_by(
            DesignAssetArtifact.purpose,
            DesignAssetArtifact.variant,
            DesignAssetArtifact.id,
        )
    )
    wanted = set(BINDING_TOKEN_PURPOSES)
    artifacts: dict[tuple[str, str], DesignAssetArtifact] = {}
    for artifact in rows:
        key = (artifact.purpose, artifact.variant)
        if key in wanted:
            artifacts[key] = artifact
    return artifacts


def _snapshot_for_job(
    asset, *, version_id: str, job: DesignAssetDerivationJob, artifacts
) -> AssetBindingSnapshot:
    return AssetBindingSnapshot(
        resolved=True,
        asset_id=asset.id,
        design_asset_version_id=version_id,
        derivation_job_id=job.id,
        profile_hash=job.profile_hash,
        artifacts=artifacts,
        content_version=getattr(asset, "content_version", None),
    )


def resolve_asset_binding_snapshot(
    db_session: Session, asset
) -> AssetBindingSnapshot:
    """解析资产的完整绑定快照（version+job+profile+artifact 集，同一次查询确定）。

    与 resolve_active_artifacts 同一消歧口径（_active_version_id/_successful_jobs/
    _pick_job），但额外返回 version/job/profile 与按 (purpose,variant) 索引的完整
    artifact 集（含 BINDING_TOKEN_PURPOSES 的全部 6 项，缺失即不在 dict）。
    """
    version_id = _active_version_id(db_session, asset)
    content_version = getattr(asset, "content_version", None)
    if version_id is None:
        return AssetBindingSnapshot(
            resolved=False,
            asset_id=None,
            design_asset_version_id=None,
            derivation_job_id=None,
            profile_hash=None,
            artifacts={},
            content_version=content_version,
        )
    jobs = _successful_jobs(db_session, tenant_id=asset.tenant_id, version_id=version_id)
    job = _pick_job(jobs)
    if job is None:
        return AssetBindingSnapshot(
            resolved=False,
            asset_id=None,
            design_asset_version_id=version_id,
            derivation_job_id=None,
            profile_hash=None,
            artifacts={},
            content_version=content_version,
        )
    artifacts = _load_job_artifacts(
        db_session, tenant_id=asset.tenant_id, job_id=job.id
    )
    return _snapshot_for_job(
        asset, version_id=version_id, job=job, artifacts=artifacts
    )


def resolve_snapshot_for_derivation_job(
    db_session: Session, asset, job_id: str
) -> AssetBindingSnapshot:
    """按编译/布局已钉定的 derivation_job_id 装载完整绑定快照。

    不按展示 LOD hash 反查、不回退当前生效任务。job 缺失、跨资产或不含
    生效产物时返回 unresolved，调用方 fail-closed。
    """
    content_version = getattr(asset, "content_version", None)
    job = db_session.get(DesignAssetDerivationJob, job_id)
    if (
        job is None
        or getattr(job, "deleted_at", None) is not None
        or job.design_asset_id != asset.id
        or job.tenant_id != asset.tenant_id
    ):
        return AssetBindingSnapshot(
            resolved=False,
            asset_id=None,
            design_asset_version_id=getattr(asset, "active_version_id", None),
            derivation_job_id=None,
            profile_hash=None,
            artifacts={},
            content_version=content_version,
            reason_code="derivation_job_missing",
        )
    artifacts = _load_job_artifacts(
        db_session, tenant_id=asset.tenant_id, job_id=job.id
    )
    if not artifacts:
        return AssetBindingSnapshot(
            resolved=False,
            asset_id=None,
            design_asset_version_id=job.design_asset_version_id,
            derivation_job_id=job.id,
            profile_hash=job.profile_hash,
            artifacts={},
            content_version=content_version,
            reason_code="derivation_job_artifacts_missing",
        )
    return _snapshot_for_job(
        asset,
        version_id=job.design_asset_version_id,
        job=job,
        artifacts=artifacts,
    )
