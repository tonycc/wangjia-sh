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
        if artifact.variant != "default":
            continue
        # 同一 job 内 purpose+variant 唯一（表唯一约束），无需再消歧
        result[artifact.purpose] = artifact
    return result
