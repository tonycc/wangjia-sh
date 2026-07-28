"""阶段 C C5：plan_only 恢复编排（设计 §5.3、§8）。

在阶段 B 质量报告（Q0-Q2 deterministic + Q3 semantic shadow）落库后，读取
冻结的恢复策略，用 ``plan_recovery`` 生成 ``RecoveryDecisionV1`` 并经
``RecoveryDecisionService`` 幂等持久化。

plan_only 铁律（§5.3，逐条冻结）：
- 不创建 generation/repair attempt，不调用任何恢复模型/供应商；
- 不改变已选资产、场景状态或配额；
- 只生成并保存恢复决策、预计成本、调用次数与目标 bbox，供观测动作分布、
  成本预测与误触发；
- 重复 outbox、重复 worker、乱序报告对同一决策输入幂等命中。

模式门禁：仅当 job 冻结的 ``recovery.mode == "plan_only"`` 时才产出决策；
``off`` 直接跳过；``execute`` 由 C6 candidate-first 编排处理（本模块不覆盖）。

决策输入事实全部来自已落库报告（稳定 issue code、对象定位、Q3 状态），
绝不解析自由文本（设计 §2 原则 #2）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.db import models as db_models
from app.domains.rendering.recovery_contracts import (
    RECOVERY_MODE_PLAN_ONLY,
    RecoveryPolicyV1,
)
from app.domains.rendering.recovery_planner import (
    RecoveryPlanningInputV1,
    plan_recovery,
)
from app.domains.rendering.recovery_service import RecoveryDecisionService

#: 当前仅消费 deterministic（Q0-Q2）与 semantic（Q3）两类报告。
_DETERMINISTIC = "deterministic"
_SEMANTIC = "semantic"


def run_plan_only_recovery(
    *,
    tenant_id: str,
    render_scene_id: str,
    render_asset_id: str,
    db_session: Session,
) -> db_models.RenderRecoveryDecision | None:
    """对一份已完成质量评测的资产生成 plan_only 恢复决策（幂等）。

    返回落库的决策行；``off``/``execute``/上下文缺失时返回 None。
    绝不调用供应商、绝不修改 selected 或场景状态。
    """
    scene = db_session.get(db_models.RenderScene, render_scene_id)
    asset = db_session.get(db_models.RenderAsset, render_asset_id)
    if scene is None or asset is None or asset.render_scene_id != scene.id:
        return None
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    if job is None or job.tenant_id != tenant_id:
        return None

    policy = _frozen_recovery_policy(job)
    if policy is None or policy.mode != RECOVERY_MODE_PLAN_ONLY:
        # off：保持阶段 B 行为；execute：C6 编排负责，本模块不产出 plan_only 决策。
        return None

    reports = _load_reports(
        db_session, tenant_id=tenant_id, scene_id=scene.id, asset_id=asset.id
    )
    if not reports:
        # 质量报告尚未就绪（乱序/缺失）：plan_only 不臆造证据，留待重试。
        return None

    planning = _build_planning_input(asset=asset, reports=reports)
    decision = plan_recovery(policy, planning)
    row = RecoveryDecisionService(db_session).save(
        decision,
        policy_hash=_policy_hash(job),
        tenant_id=tenant_id,
        render_scene_id=scene.id,
        source_asset_id=asset.id,
        report_ids=[report.id for report in reports],
        provenance_json=_decision_provenance(job=job, scene=scene, asset=asset, reports=reports),
    )
    db_session.commit()
    log_event(
        "render.recovery.decision_created",
        render_scene_id=scene.id,
        render_asset_id=asset.id,
        render_recovery_decision_id=row.id,
        mode=row.mode,
        action=row.action,
        reason_code=row.reason_code,
        decision_hash=row.decision_hash,
        projected_cost_fen=decision.projected_cost_fen,
        target_object_ids=list(decision.target_object_ids),
    )
    return row


def _frozen_recovery_policy(job: db_models.RenderJob) -> RecoveryPolicyV1 | None:
    snapshot = job.renderer_config_snapshot_json
    if not isinstance(snapshot, dict):
        return None
    raw = snapshot.get("recovery")
    if not isinstance(raw, dict):
        return None
    document = {key: value for key, value in raw.items() if key != "policy_hash"}
    try:
        return RecoveryPolicyV1.model_validate(document)
    except Exception:  # noqa: BLE001 — 快照损坏不翻转 plan_only，记缺失
        return None


def _policy_hash(job: db_models.RenderJob) -> str:
    snapshot = job.renderer_config_snapshot_json
    if isinstance(snapshot, dict) and isinstance(snapshot.get("recovery"), dict):
        value = snapshot["recovery"].get("policy_hash")
        if isinstance(value, str) and value:
            return value
    return ""


def _load_reports(
    db_session: Session, *, tenant_id: str, scene_id: str, asset_id: str
) -> list[db_models.RenderQualityReport]:
    return list(
        db_session.scalars(
            select(db_models.RenderQualityReport).where(
                db_models.RenderQualityReport.tenant_id == tenant_id,
                db_models.RenderQualityReport.render_scene_id == scene_id,
                db_models.RenderQualityReport.render_asset_id == asset_id,
                db_models.RenderQualityReport.report_type.in_((_DETERMINISTIC, _SEMANTIC)),
            )
        )
    )


def _build_planning_input(
    *, asset: db_models.RenderAsset, reports: list[db_models.RenderQualityReport]
) -> RecoveryPlanningInputV1:
    issue_codes: list[str] = []
    target_object_ids: list[str] = []
    report_hashes: list[str] = []
    observed_bbox: tuple[float, float, float, float] | None = None
    has_semantic_report = False
    q3_unknown_reason: str | None = None
    q3_error_code: str | None = None

    for report in reports:
        report_hashes.append(report.report_hash)
        for issue in report.issues_json or []:
            if issue.get("severity") != "error":
                continue
            code = issue.get("code")
            if isinstance(code, str) and code:
                issue_codes.append(code)
            object_id = issue.get("object_id")
            if isinstance(object_id, str) and object_id:
                target_object_ids.append(object_id)
            # Q3 对象级 issue 的 observed bbox（归一化），供局部修复区域构造。
            bbox = issue.get("bbox")
            if (
                observed_bbox is None
                and report.report_type == _SEMANTIC
                and isinstance(bbox, list)
                and len(bbox) == 4
            ):
                observed_bbox = tuple(float(v) for v in bbox)
        if report.report_type == _SEMANTIC:
            has_semantic_report = True
            metrics = report.metrics_json or {}
            unknown = metrics.get("unknown_reason")
            if isinstance(unknown, dict):
                value = unknown.get("value")
                if isinstance(value, str):
                    q3_unknown_reason = value
            runtime = report.runtime_version_json or {}
            vlm_error = runtime.get("quality_vlm_error_code")
            if isinstance(vlm_error, str):
                q3_error_code = vlm_error

    # Q3 语义证据缺失（VLM 未 ready、输入不可用或报告未生成）不等于 PASS：
    # 未知不等于通过，按 UNKNOWN 处理，plan_only 落 DEFER 而非误产 ACCEPT_PRIMARY。
    q3_state = (
        _semantic_decision(reports) if has_semantic_report else "UNKNOWN"
    )
    if not has_semantic_report and q3_unknown_reason is None:
        q3_unknown_reason = "provider_unavailable"

    # 局部修复区域：仅当存在可绑定 expected object 与实例 bbox 的局部 issue 时构造。
    repair_region = _build_repair_region(
        asset=asset,
        target_object_ids=tuple(target_object_ids),
        observed_bbox=observed_bbox,
    )

    return RecoveryPlanningInputV1(
        source_asset_content_hash=asset.content_hash or "",
        source_report_hashes=tuple(report_hashes),
        issue_codes=tuple(issue_codes),
        target_object_ids=tuple(target_object_ids),
        repair_region=repair_region,
        q3_state=q3_state,  # type: ignore[arg-type]
        q3_unknown_reason=q3_unknown_reason,  # type: ignore[arg-type]
        q3_error_code=q3_error_code,
    )


def _semantic_decision(reports: list[db_models.RenderQualityReport]) -> str:
    for report in reports:
        if report.report_type == _SEMANTIC:
            return report.decision
    return "UNKNOWN"


def _build_repair_region(
    *,
    asset: db_models.RenderAsset,
    target_object_ids: tuple[str, ...],
    observed_bbox: tuple[float, float, float, float] | None,
):
    """构造单对象 RepairRegionV1；无可绑定对象/实例 bbox 时返回 None。

    plan_only 需要真实 LOCAL_BBOX_REPAIR 决策以观测局部动作分布与成本预测。
    源 bbox 来自资产 provenance 留痕的实例图对象定位；observed bbox（Q3）按
    设计取 expected ∪ observed 并集。任一不可判定 → None（planner 升级为
    全局重生成或 DEFER，绝不臆造修复区域）。
    """
    if not target_object_ids:
        return None
    instance_bboxes = (asset.provenance_manifest_json or {}).get("instance_bboxes")
    if not isinstance(instance_bboxes, dict):
        return None
    from app.domains.rendering.instance_map import InstanceRecord
    from app.domains.rendering.repair import RepairRegionError, build_repair_region

    # 首个可绑定实例 bbox 的对象（plan_only 单对象首版）。
    for object_id in target_object_ids:
        entry = instance_bboxes.get(object_id)
        if not isinstance(entry, dict):
            continue
        bbox = entry.get("bbox")
        if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
            continue
        width = entry.get("canvas_width") or asset.width
        height = entry.get("canvas_height") or asset.height
        if not width or not height:
            continue
        record = InstanceRecord(
            slot_id=object_id,
            name=str(entry.get("name") or object_id),
            role=str(entry.get("role") or "furniture"),
            color=(0, 0, 1),
            bbox=tuple(int(v) for v in bbox),
            visible_pixels=int(entry.get("visible_pixels") or 1),
            ideal_visible_pixels=int(entry.get("visible_pixels") or 1),
            occlusion_ratio=float(entry.get("occlusion_ratio") or 0.0),
        )
        try:
            return build_repair_region(
                record,
                source_asset_content_hash=asset.content_hash or "",
                source_width=int(width),
                source_height=int(height),
                instance_canvas_width=int(entry.get("canvas_width") or width),
                instance_canvas_height=int(entry.get("canvas_height") or height),
                observed_normalized_bbox=observed_bbox,
            )
        except (RepairRegionError, ValueError):
            continue
    return None


def _decision_provenance(
    *,
    job: db_models.RenderJob,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
    reports: list[db_models.RenderQualityReport],
) -> dict[str, Any]:
    return {
        "render_job_id": job.id,
        "render_scene_id": scene.id,
        "source_asset_id": asset.id,
        "source_asset_content_hash": asset.content_hash,
        "quality_report_refs": [
            {
                "id": report.id,
                "type": report.report_type,
                "policy_version": report.policy_version,
                "report_hash": report.report_hash,
                "decision": report.decision,
            }
            for report in reports
        ],
        "paid_calls_made": 0,
        "plan_only": True,
    }
