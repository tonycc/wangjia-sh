"""异步 shadow 质量评测 worker(阶段 B1 / Task B1.6,设计 §4、§5.4、§10)。

在线接入形态(§4 顺序 1-6):渲染资产完成既有选择流程 → 事务内 outbox 事件
``render_asset.quality_requested`` → 本模块的独立 quality worker 幂等执行
Q0-Q2 → 报告落库 + 资产 provenance 引用 → 绝不反向修改 selected/状态/配额/
通知。分钟级最终一致性,不计入渲染主链 P95;投递语义是**幂等下的
at-least-once 双段兜底**(P1-3 钉死,见 task docstring):直投失败的事件留
pending 由 beat ``dispatch_outbox_events`` 补发;worker 收到消息后崩溃由
acks_late 重投覆盖。ack 后已发出的可见副作用(save_report 提交 + 崩溃)
由唯一键幂等吸收;若未来需要"每个资产必有报告"的更强保证,文档化的
backstop 是周期性 reconciliation(扫描缺报告的资产重发质量事件),
shadow 模式非关键路径,当前不建。质量队列等待时长以
``queue_wait_ms``(outbox 事件提交时刻 ``event_created_at`` 随载荷
传递,beat 重投同基准)单独监控——与"分钟级最终一致性、不计入渲染
主链 P95"同一条纪律,此处不重复展开。

报告装配(唯一出口 ``_merge_reports``):Q0/Q1/Q2 合并为**一份** deterministic
报告——报告表唯一键 ``(render_asset_id, report_type, schema_version,
policy_version, input_hash)`` 决定三族规则必须共用同一行,设计 §5.1 的
report_type 词表(deterministic | semantic)也确认 B1 只有一份确定性报告。
合并规则:issues 拼接(canonical 排序负责顺序)、metrics 拼接(三族指标命名
已在各自模块内正交,重复 name 属装配 bug 由契约层拒绝)、rule_versions 取并集、
decision 取最差(FAIL > UNKNOWN > PASS);input 六分量以 Q0 为主,Q1/Q2 的
asset_content_hash/quality_config_hash 交叉验证——quality_config_hash 等单源
分量在两族报告里出现不同值 = 装配 bug,显式爆炸进 dispatcher 退避,绝不静默
取一侧;asset_content_hash 是唯一的双源分量(Q0 填 DB 留痕声明值,Q1/Q2 填
字节实际 SHA-256),声明 ≠ 实际不是装配 bug 而是质量事实(裁决落点:Q1 的
quality_technical_hash_mismatch issue),合并取实际值、Q1/Q2 算不出时回退
声明值(P1-5:此处曾 ValueError 吞掉最需要留痕的 FAIL 报告)。

回放上下文物化(``_materialize_replay_context``,B1.3 钉死的约定):
- bundle:从冻结 SceneSpec + 冻结 size_contract 经 pipeline 同一批公共构建件
  (``build_control_bundle``/``_layout_from_spec``/``_spec_camera_xy``/
  ``_camera_hash``)重建,家具布局按 ``FurnitureLayout.to_dict()`` 真实路径;
- 实发口径(P2-8 冻结约定):协议不支持多图 → bundle 截首图(与 pipeline
  ``bundle_for_model`` 同裁剪),但 bundle_hash **不置空**——按实发子集以
  pipeline input_hash 同一推导规则(``_derive_bundle_hash``)重算,与
  attempt.input_hash / provenance.control_maps_sent 留痕同口径;裁剪后
  的实发 bundle 同时作为 ``expected_bundle`` 返回,Q0 的报告 input 分量
  (control_bundle_hash)、(a') 对账基准与 (c) 控制图对账共用同一实发
  子集基准(全量 bundle_hash 含未发图,拿它当基准是设计内恒误报);
  相机与 preflight 实跑口径一致(camera_is_derived → None);
- preflight 回放调同一个 ``run_preflight``,协议选择与 pipeline 同规则
  (多图协议用真协议,单图降级用 ``_SINGLE_IMAGE_CHECK_PROTOCOL``);
- 快照缺失/损坏(无 SceneSpec 冻结、无 size_contract 冻结、bundle 重建失败)
  → None:回放项跳过,Q0 以 ``quality_input_provenance_missing`` 如实记录,
  绝不回退运行时重解(§4 原则 #10)。

依赖说明:本模块复用 pipeline/control_bundle 包内私有构建件
(``_layout_from_spec``/``_spec_camera_xy``/``_camera_hash``/
``_SINGLE_IMAGE_CHECK_PROTOCOL``/``ASSET_EXTENSIONS_BY_MIME_TYPE``/
``renderer_config_snapshot_hash``/``_derive_bundle_hash``),
以保证回放与实发逐字节同源——下划线是包内可见性约定(防外部模块依赖),
quality worker 与 pipeline 同属 rendering 域的在线装配面,非跨域依赖;
任一私有口径演进都会先被 hash 对账(Q0)与本模块的端到端测试钉住。

事务边界(§10 + B1.2 评审 minor #1):评测读取/物化一阶段,``save_report``
在**独立事务**中提交——其 IntegrityError 竞态回退会 rollback 会话,绝不与
评测上下文共享事务;provenance 挂接再走第三个事务(条件 UPDATE,资产
content_hash 变化即放弃,过期任务不重试风暴)。

失败隔离(§10):评测任何异常 → 结构化日志 ``quality_system_report_failed``
error_code 重抛,经 outbox dispatcher 退避重试、上限后 failed;场景/job/资产
状态、配额账本与通知字段在本模块全程只读。资产/场景/job 缺失(评测期间被
清理)与归属链断裂(资产不属事件场景,载荷与 DB 留痕不符)→ 死信收敛:
日志 + 返回,不重抛(事件被消化,不产生重试风暴)。
失败分类一句话:transient(评测/存储/DB 异常)= 重抛进退避重试;
permanent(父链缺失、归属链断裂、资产内容已变)= 死信或跳过挂接,不重试;
missing-bytes(对象路径/字节缺失)= 不属失败,Q1 裁决语义。
"""

import platform
from dataclasses import replace
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.storage import Storage, build_storage
from app.db import models as db_models
from app.db.session import SessionLocal
from app.domains.outbox import dispatcher as outbox_dispatcher
from app.domains.rendering import error_codes
from app.domains.rendering import pipeline as pipeline_module
from app.domains.rendering.control_bundle import _derive_bundle_hash, build_control_bundle
from app.domains.rendering.control_maps import (
    SpatialModelBuilder,
    select_target_room,
)
from app.domains.rendering.furniture_layout import layout_structure_hash
from app.domains.rendering.perspective import camera_for_room
from app.domains.rendering.preflight import check_camera
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    DECISION_UNKNOWN,
    INPUT_HASH_FIELDS,
    INPUT_HASH_UNKNOWN_PLACEHOLDER,
    QualityReportV1,
    derive_quality_input_hash,
)
from app.domains.rendering.quality_rules.q0_input import (
    Q0PreflightReplayContext,
    evaluate_q0_input_consistency,
)
from app.domains.rendering.quality_rules.q1_technical import evaluate_q1_technical
from app.domains.rendering.quality_rules.q2_artifacts import evaluate_q2_artifacts
from app.domains.rendering.quality_service import QualityReportService
from app.domains.rendering.size_contract import SizeContract
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.ai_render.capabilities import get_capabilities
from app.workers.celery_app import celery_app

QUALITY_WORKER_VERSION = "b1.6-shadow-v1"

# decision 最差聚合序(§5.3:UNKNOWN 是证据不足而非失败,介于 FAIL 与 PASS)。
_DECISION_RANK = {DECISION_PASS: 0, DECISION_UNKNOWN: 1, DECISION_FAIL: 2}


@celery_app.task(queue="quality", acks_late=True)
def process_quality_evaluation(payload: dict) -> None:
    """quality queue 入口:每条 ``render_asset.quality_requested`` 事件一次评测。

    可靠性语义(实际行为,勿再过度声称):任务幂等(报告唯一键 +
    save_report 竞态回退),崩溃/重复执行安全。投递分两段——

    - ``.delay()`` 失败/未执行:outbox 事件留 pending,由 beat
      ``dispatch_outbox_events`` 补发(分钟级最终一致性);
    - **worker 收到消息后崩溃**:acks_late=True 时 Celery 重投消息兜底。
      与 render worker(process_render_job)刻意保持 acks_late 关闭不同——
      那侧有 scene lease + watchdog + claim token fencing 的域内恢复机制,
      消息重投会与 lease 恢复叠加制造双跑窗口;quality 任务无域内 lease/
      watchdog(评测纯读 + 独立落库事务,无可 fencing 的主链写),幂等性
      使重投无害,acks_late 是更简单的正确答案。注意 acks_late 只覆盖
      worker 进程崩溃;broker 重启前的 unack 消息丢失不在其范围。
    """
    with trace_context(f"quality-{payload.get('render_asset_id', 'unknown')}"):
        db_session = SessionLocal()
        try:
            run_quality_evaluation(payload, db_session=db_session)
        finally:
            db_session.close()


def dispatch_quality_evaluation(payload: dict) -> None:
    """outbox handler 与 pipeline 直投共用的派发面(独立函数,便于替换/断言)。"""
    process_quality_evaluation.delay(dict(payload))


def run_quality_evaluation(
    payload: dict,
    *,
    db_session: Session,
    storage: Storage | None = None,
) -> db_models.RenderQualityReport | None:
    """执行一次 Q0-Q2 合并评测(事件消费的事实源;测试与 task 共用)。

    返回落库报告行;死信(父链缺失)/无报告路径返回 None。``storage`` 缺省
    按 settings 构建;日志只落 hash/id/时延,绝不落签名 URL 与字节内容。
    """
    started = perf_counter()
    tenant_id = str(payload["tenant_id"])
    scene_id = str(payload["render_scene_id"])
    asset_id = str(payload["render_asset_id"])
    queue_wait_ms = _queue_wait_ms(payload)

    asset = db_session.get(db_models.RenderAsset, asset_id)
    scene = db_session.get(db_models.RenderScene, scene_id)
    if asset is None or scene is None:
        log_event(
            "quality.report.dead_letter",
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            error_code=error_codes.QUALITY_SYSTEM_REPORT_FAILED,
            reason="asset_or_scene_missing",
        )
        return None
    job = db_session.get(db_models.RenderJob, scene.render_job_id)
    if job is None or job.tenant_id != tenant_id:
        log_event(
            "quality.report.dead_letter",
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            error_code=error_codes.QUALITY_SYSTEM_REPORT_FAILED,
            reason="job_missing_or_tenant_mismatch",
        )
        return None
    if asset.render_scene_id != scene.id:
        # 归属链断裂(P1-4):资产挂在别的场景下,事件载荷与 DB 留痕不符——
        # 与父链缺失同为 permanent(重放同载荷永不自愈),死信收敛不重试;
        # save_report 的 _verify_ownership_chain 是第二道闸。
        log_event(
            "quality.report.dead_letter",
            render_scene_id=scene_id,
            render_asset_id=asset_id,
            error_code=error_codes.QUALITY_SYSTEM_REPORT_FAILED,
            reason="asset_scene_mismatch",
        )
        return None

    # 评测起点指纹:报告与 provenance 都以"评测开始时的资产"为准(§10:
    # 资产 content hash 改变时旧任务不得写 provenance)。
    expected_content_hash = asset.content_hash
    effective_storage = storage if storage is not None else build_storage(get_settings())

    # --- 读取/物化阶段(只读;不写任何主链状态) --------------------------
    image_bytes = _fetch_asset_bytes(asset, effective_storage)
    replay_context, expected_bundle, spec_snapshot_row, frozen_spec = (
        _materialize_replay_context(
            db_session, job=job, scene=scene, tenant_id=tenant_id
        )
    )
    generation_attempt = _resolve_generation_attempt(
        db_session, scene=scene, asset=asset
    )
    quality_snapshot = _quality_snapshot(job)

    q0_report = evaluate_q0_input_consistency(
        scene=scene,
        asset=asset,
        generation_attempt=generation_attempt,
        render_job=job,
        scene_spec_snapshot=spec_snapshot_row,
        expected_bundle=expected_bundle,
        expected_renderer_config_hash=(
            pipeline_module.renderer_config_snapshot_hash(
                job.renderer_config_snapshot_json
            )
        ),
        preflight_replay=replay_context,
    )
    q1_report = evaluate_q1_technical(
        image_bytes=image_bytes,
        declared_mime=asset.mime_type,
        declared_extension=_extension_of(asset),
        expected_content_hash=expected_content_hash,
        object_path=asset.object_path,
        access_url=None,  # 签名 URL 只作访问验证;在线路径有对象字节,不发明 URL
        size_contract=_size_contract_for(job),
        quality_config=quality_snapshot,
    )
    q2_report = evaluate_q2_artifacts(
        image_bytes=image_bytes,
        quality_config=quality_snapshot,
    )
    merged = _merge_reports(
        q0_report=q0_report, q1_report=q1_report, q2_report=q2_report
    )

    # --- 落库阶段:save_report 独立事务(竞态回退的 rollback 不殃及上下文) ---
    service = QualityReportService(db_session)
    row = service.save_report(
        merged,
        tenant_id=tenant_id,
        render_scene_id=scene.id,
        render_asset_id=asset.id,
        input_hash=derive_quality_input_hash(merged),
        input_hash_fields=dict(merged.input_hashes),
        runtime_version_json=_runtime_version(),
    )
    db_session.commit()

    # --- provenance 挂接:第三个事务,资产内容变化即放弃(不重试) ------------
    attached = service.attach_report_to_asset_provenance(
        asset_id=asset.id,
        expected_content_hash=expected_content_hash,
        report_ref={
            "id": row.id,
            "type": row.report_type,
            "schema_version": row.schema_version,
            "policy_version": row.policy_version,
            "report_hash": row.report_hash,
            "decision": row.decision,
        },
    )
    if attached:
        db_session.commit()
    else:
        db_session.rollback()
        log_event(
            "quality.report.provenance_skipped",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            quality_report_id=row.id,
            error_code=error_codes.QUALITY_SYSTEM_REPORT_STALE_ASSET,
        )
    log_event(
        "quality.report.completed",
        render_scene_id=scene.id,
        render_asset_id=asset.id,
        quality_report_id=row.id,
        report_hash=row.report_hash,
        decision=row.decision,
        provenance_attached=attached,
        duration_ms=int((perf_counter() - started) * 1000),
        queue_wait_ms=queue_wait_ms,
    )
    return row


def _queue_wait_ms(payload: dict) -> int | None:
    """质量队列等待时长(事件入队 → worker 开始评测),供完成日志埋点。

    基准是 outbox 事件提交时刻(直投路径于 ``_commit_succeeded_asset``
    把 ``event_created_at`` 写进载荷;beat ``dispatch_outbox_events`` 重投
    复用同一载荷不改写,两端同基准)。缺/坏字段(手工回放、旧载荷)
    → None,埋点缺失绝不阻断评测。该指标衡量分钟级最终一致性(§10),
    明确**不计入渲染主链 P95**;worker 时钟回拨等异常夹到 0 不报错。
    """
    raw = payload.get("event_created_at")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        created_at = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return max(int((datetime.now(UTC) - created_at).total_seconds() * 1000), 0)


# ---------------------------------------------------------------------------
# generation attempt 解析(主路径 + P1-2 时序窗兜底)
# ---------------------------------------------------------------------------

# fallback 只取终态 generation attempt:INTERRUPTED 半成品行永不产出资产,
# RUNNING 行意味着终态提交尚未发生(其 input_hash 等留痕要等终态才补齐)
# ——两者都不是"产出被评测资产的那次渲染"的证据。
_ATTEMPT_FALLBACK_TERMINAL_STATUSES = ("SUCCEEDED", "FAILED", "QUALITY_REJECTED")


def _resolve_generation_attempt(
    db_session: Session,
    *,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
) -> db_models.RenderAttempt | None:
    """解析产出被评测资产的 generation attempt(P1-2)。

    主路径按 ``attempt.asset_id == asset.id`` 精确回链(``_finalize_attempt``
    提交后可见)。查不到但资产存在时,是 pipeline 提交序留下的时序窗——
    ``_commit_succeeded_asset``(资产行 + outbox 事件 + 直投 ``.delay()``)
    先于 ``_finalize_attempt``(回链 asset_id)提交,快速 worker 会在回链
    可见前消费事件——此时按 (render_scene_id, attempt_type='generation',
    终态) 取最新 attempt 兜底:

    - 正确性锚点:质量事件只随 **selected 资产**在
      ``_commit_succeeded_asset`` 提交,同场景此前所有 generation attempt
      都已终态(FAILED 才会再来下一次),最新终态 generation attempt 正是
      产出该资产的那次;base candidate 资产的回链是同步的(``_maybe_refine``
      先 finalize 再 commit 资产事件),主路径必中,不会落进 fallback;
    - 绝不选半成品行:终态过滤排除 INTERRUPTED 行与终态提交前的
      RUNNING 行——worker 比终态提交更早到达时,宁可记真缺失
      (provenance_missing 如实)也不拿半成品留痕当真证据;
    - 真缺失(B1.6 前 legacy 资产无 attempt)仍返回 None,Q0 如实报
      provenance_missing;fallback 只在确实解析到时记一条
      ``quality_system_attempt_fallback`` 观察日志(区分主/兜底路径,便于
      审计时序窗发生频率),不翻转任何裁决。
    """
    attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.asset_id == asset.id,
            db_models.RenderAttempt.attempt_type == "generation",
        )
    )
    if attempt is not None:
        return attempt
    fallback = db_session.scalar(
        select(db_models.RenderAttempt)
        .where(
            db_models.RenderAttempt.render_scene_id == scene.id,
            db_models.RenderAttempt.attempt_type == "generation",
            db_models.RenderAttempt.status.in_(_ATTEMPT_FALLBACK_TERMINAL_STATUSES),
        )
        .order_by(db_models.RenderAttempt.attempt_no.desc())
        .limit(1)
    )
    if fallback is not None:
        log_event(
            "quality.attempt.fallback_resolved",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            render_attempt_id=fallback.id,
            error_code=error_codes.QUALITY_SYSTEM_ATTEMPT_FALLBACK,
        )
    return fallback


# ---------------------------------------------------------------------------
# 报告合并(唯一出口)
# ---------------------------------------------------------------------------


def _merge_reports(
    *,
    q0_report: QualityReportV1,
    q1_report: QualityReportV1,
    q2_report: QualityReportV1,
) -> QualityReportV1:
    """Q0+Q1+Q2 → 一份 deterministic 报告(装配规则见模块 docstring)。

    input 分量:Q0 的六分量为主;Q1/Q2 只填 asset_content_hash 与
    quality_config_hash。asset_content_hash 是唯一的双源分量(P1-5):
    Q0 填 DB 留痕的**声明** hash(q0_input 取 asset.content_hash),
    Q1/Q2 填评测字节的**实际** SHA-256——两者不一致不是装配 bug,而是
    质量事实,裁决落点已在 Q1 的 quality_technical_hash_mismatch issue;
    合并取**实际值**(Q1/Q2 一致的非占位值),Q1/Q2 均算不出实际值
    (字节缺,空串占位)时回退 Q0 声明值——合并器曾在此处 ValueError
    吞掉整份 FAIL 报告,恰恰是最需要留痕的场景没有报告。
    同源冲突仍是装配 bug、显式 ValueError 进 dispatcher 退避,绝不静默
    取一侧:Q1 vs Q2 的实际值互相矛盾(同一份字节算出两个 hash),或
    quality_config_hash 分歧(同一份冻结快照算出两个 hash)。
    其余分歧以 Q0 值为准(缺失分量空串占位,语义由 Q0 的 missing issue 表达)。
    """
    merged_inputs = {field: INPUT_HASH_UNKNOWN_PLACEHOLDER for field in INPUT_HASH_FIELDS}
    merged_inputs.update(q0_report.input_hashes)
    actual_asset_hash: str | None = None
    for label, report in (("q1", q1_report), ("q2", q2_report)):
        for field, value in report.input_hashes.items():
            if field == "asset_content_hash":
                # 双源分量:Q1/Q2 的实际值优先于已并入的 Q0 声明值;
                # Q1/Q2 之间的分歧是同源(实际 vs 实际)冲突 → bug。
                if value != INPUT_HASH_UNKNOWN_PLACEHOLDER:
                    if actual_asset_hash is not None and value != actual_asset_hash:
                        raise ValueError(
                            f"input hash 分量冲突({label}.{field}): "
                            "同一评测输入算出两个 hash,属装配 bug,拒绝合并"
                        )
                    actual_asset_hash = value
                continue
            existing = merged_inputs.get(field, INPUT_HASH_UNKNOWN_PLACEHOLDER)
            if existing == INPUT_HASH_UNKNOWN_PLACEHOLDER:
                merged_inputs[field] = value
            elif value != INPUT_HASH_UNKNOWN_PLACEHOLDER and value != existing:
                raise ValueError(
                    f"input hash 分量冲突({label}.{field}): "
                    "同一评测输入算出两个 hash,属装配 bug,拒绝合并"
                )
    if actual_asset_hash:
        # 实际值覆盖 Q0 声明值:声明 vs 实际的裁决由 Q1 issue 承担,
        # 报告 input 块如实记录被评测字节的真实身份(§5.3 分量语义
        # 「被评测资产字节内容」)。
        merged_inputs["asset_content_hash"] = actual_asset_hash

    rule_versions: dict[str, str] = {}
    rule_versions.update(q2_report.rule_versions)
    rule_versions.update(q1_report.rule_versions)
    rule_versions.update(q0_report.rule_versions)

    decision = max(
        (q0_report.decision, q1_report.decision, q2_report.decision),
        key=lambda item: _DECISION_RANK[item],
    )
    return QualityReportV1(
        decision=decision,
        rule_versions=rule_versions,
        input_hashes=merged_inputs,
        metrics=q0_report.metrics + q1_report.metrics + q2_report.metrics,
        issues=q0_report.issues + q1_report.issues + q2_report.issues,
    )


# ---------------------------------------------------------------------------
# 上下文物化(B1.3 约定;全部复用 pipeline 公共构建件,不复制算法)
# ---------------------------------------------------------------------------


def _materialize_replay_context(
    db_session: Session,
    *,
    job: db_models.RenderJob,
    scene: db_models.RenderScene,
    tenant_id: str,
):
    """物化 Q0 回放上下文;快照缺失/损坏 → 四项皆 None(Q0 记缺失,不回退)。

    分两段守卫:无 SceneSpec 冻结(旧任务)= 无冻结输入可回放,直接全 None;
    有冻结但物化失败(快照损坏/几何非法)→ 同样全 None,异常进日志——
    评测绝不因上下文损坏而整体失败(Q0 的 provenance_missing 才是正确表达)。
    """
    none_result = (None, None, None, None)
    if scene.scene_spec_snapshot_id is None:
        return none_result
    spec_row = db_session.get(db_models.SceneSpecSnapshot, scene.scene_spec_snapshot_id)
    if spec_row is None:
        return none_result
    size_contract = _size_contract_for(job)
    structure = job.structure_snapshot
    if size_contract is None or structure is None:
        return (None, None, spec_row, None)
    try:
        frozen_spec = SceneSpecSnapshotService(db_session).load_spec(
            tenant_id=tenant_id, snapshot_id=spec_row.id
        )
        spatial_model = SpatialModelBuilder().build(structure_snapshot_source(structure))
        layout = pipeline_module._layout_from_spec(frozen_spec)
        # 相机:与 pipeline 全链路同源——_spec_camera_xy 为 None(推导相机)
        # 时,按渲染画布经 camera_for_room 推导并与 pipeline 同形缩放成世界
        # 毫米;check_camera 判非法 → 视为物化失败(生产会以
        # input_camera_invalid 硬失败,资产根本不该存在,回放无可信基准)。
        camera_xy = pipeline_module._spec_camera_xy(frozen_spec)
        if camera_xy is None:
            target_room = select_target_room(
                spatial_model.rooms, scene.structure_room_id, scene.room_type
            )
            if target_room is not None:
                control_width, control_height = size_contract.provider_input
                derived = camera_for_room(target_room, control_width, control_height)
                candidate = (
                    (derived.eye[0] * 1000, derived.eye[2] * 1000),
                    (derived.target[0] * 1000, derived.target[2] * 1000),
                )
                if not check_camera(candidate, target_room).ok:
                    raise ValueError("derived camera rejected by check_camera")
                camera_xy = candidate
        elif not check_camera(
            camera_xy,
            select_target_room(
                spatial_model.rooms, scene.structure_room_id, scene.room_type
            ),
        ).ok:
            raise ValueError("frozen camera rejected by check_camera")
        scene_spec_hash = spec_row.content_hash or ""
        bundle = build_control_bundle(
            spatial_model,
            scene.room_type,
            size_contract,
            room_id=scene.structure_room_id,
            camera_xy=camera_xy,
            furniture_layout=layout,
            furniture_style=str(
                (job.renderer_config_snapshot_json or {}).get(
                    "furniture_control_style", "none"
                )
            ),
            scene_spec_hash=scene_spec_hash,
            camera_hash=pipeline_module._camera_hash(camera_xy),
            layout_hash=(
                layout_structure_hash(layout.to_dict()) if layout is not None else ""
            ),
        )
    except Exception as error:  # noqa: BLE001 — 物化失败 = 记缺失,不翻转评测
        log_event(
            "quality.context.materialize_failed",
            render_scene_id=scene.id,
            render_asset_id=None,
            error_code=error_codes.QUALITY_SYSTEM_CONTEXT_INVALID,
            detail=error.__class__.__name__,
        )
        return (None, None, spec_row, None)

    # 实发口径(P2-8 冻结约定):协议不支持多图 → 截首图 + 实发子集派生
    # bundle_hash(与 pipeline attempt.input_hash 同一推导规则:_derive_bundle_hash
    # 带 scene_spec/camera/layout/output_size 上下文,按 role 排序规范形);
    # bundle_hash 置空是 P2-8 的 bug 向量——会让 Q0 的对账基准与报告 input
    # 分量退回全量包口径,合法单图资产恒误报 bundle mismatch。
    # 相机按 preflight 实跑口径(推导相机 → None)。
    model_snapshot = (job.renderer_config_snapshot_json or {}).get("model") or {}
    protocol = str(model_snapshot.get("protocol") or "")
    capabilities = get_capabilities(protocol)
    bundle_for_model = bundle
    if capabilities is None or not capabilities.supports_multi_image:
        sent_subset = bundle.control_maps[:1]
        bundle_for_model = replace(
            bundle,
            control_maps=sent_subset,
            bundle_hash=_derive_bundle_hash(
                scene_spec_hash=bundle.scene_spec_hash,
                camera_hash=bundle.camera_hash,
                layout_hash=bundle.layout_hash,
                output_size=bundle.output_size,
                control_maps=sent_subset,
            ),
        )
    replay_context = Q0PreflightReplayContext(
        spatial_model=spatial_model,
        room_id=scene.structure_room_id,
        room_type=scene.room_type,
        camera_xy=camera_xy,
        bundle=bundle_for_model,
        size_contract=size_contract,
        protocol=(
            protocol
            if capabilities is not None and capabilities.supports_multi_image
            else pipeline_module._SINGLE_IMAGE_CHECK_PROTOCOL
        ),
        furniture_layout=layout,
    )
    # expected_bundle = 实发口径的 bundle_for_model(实发子集 hash):Q0 的
    # 报告 input 分量(control_bundle_hash)、(a') 对账基准、(c) 控制图对账
    # 都以它为参照——与 pipeline attempt.input_hash / control_maps_sent
    # 留痕同一实发子集口径(P2-8:全量包口径是设计内恒误报)。
    return replay_context, bundle_for_model, spec_row, frozen_spec


def _size_contract_for(job: db_models.RenderJob) -> SizeContract | None:
    """冻结 size_contract(与 pipeline._size_contract_for_job 同外形,worker 侧
    简化版):快照残缺 → None(Q0/Q1 相应项记 UNKNOWN/缺失,不回退运行时推导
    ——worker 不持有 control_image_size,运行时推导无同源基准)。"""
    snapshot = job.renderer_config_snapshot_json
    if not isinstance(snapshot, dict):
        return None
    raw = snapshot.get("size_contract")
    if not isinstance(raw, dict):
        return None
    try:
        return SizeContract(
            logical_viewport=_size_pair(raw["logical_viewport"]),
            provider_input=_size_pair(raw["provider_input"]),
            requested_output=_size_pair(raw["requested_output"]),
            resize_policy_version=str(raw["resize_policy_version"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _size_pair(value: object) -> tuple[int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"size pair expected, got {value!r}")
    width, height = value
    return int(width), int(height)


def _quality_snapshot(job: db_models.RenderJob) -> dict[str, Any]:
    """冻结质量快照(阈值唯一来源):缺失 → 空 dict。

    空快照下 Q1 的 min_width/blank 阈值 KeyError 会炸进 dispatcher 退避——
    这是故意的:质量快照随 job 冻结,A7 起新任务必有;缺失 = 数据缺口,
    以失败重试暴露,而不是用代码默认悄悄评测出第二口径。Q2 对缺键有
    ``Q2_THRESHOLDS_V1`` 回退(其模块阈值纪律),不受此影响。
    """
    snapshot = job.renderer_config_snapshot_json
    if isinstance(snapshot, dict) and isinstance(snapshot.get("quality"), dict):
        return dict(snapshot["quality"])
    return {}


def _extension_of(asset: db_models.RenderAsset) -> str | None:
    """声明扩展名:优先 mime 映射(留痕列),回退对象路径后缀。"""
    by_mime = pipeline_module.ASSET_EXTENSIONS_BY_MIME_TYPE.get(
        (asset.mime_type or "").lower()
    )
    if by_mime:
        return f".{by_mime}"
    path = asset.object_path or ""
    if "." in path:
        return "." + path.rsplit(".", 1)[-1].lower()
    return None


def _fetch_asset_bytes(asset: db_models.RenderAsset, storage: Storage) -> bytes | None:
    """从对象存储回放资产字节;无路径/读取失败 → None(Q1 按缺失裁决)。

    读取失败(对象被清理/存储故障)不炸任务:Q1 的 object/bytes 缺失
    语义已覆盖该情形;炸进退避会让评测在对象生命周期问题上空转。
    日志不落路径细节之外的任何存储材料(签名 URL 永不产生、永不落日志)。
    """
    if not asset.object_path:
        return None
    try:
        download = storage.open_object(asset.object_path)
    except Exception as error:  # noqa: BLE001 — 缺失语义交给 Q1 裁决
        log_event(
            "quality.asset.bytes_unavailable",
            render_asset_id=asset.id,
            error_code=error_codes.QUALITY_SYSTEM_ASSET_BYTES_UNAVAILABLE,
            detail=error.__class__.__name__,
        )
        return None
    body = download.body
    try:
        return body.read() if hasattr(body, "read") else bytes(body)
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()


def _runtime_version() -> dict[str, Any]:
    """评测运行环境留痕(§2.1;不进入 canonical 文档与 report_hash)。

    Pillow 版本在列(B1.4 评审遗留):report_hash 依赖解码/直方图行为,
    跨 Pillow 版本可能漂移,冻结 manifest(B1.7)的环境稳定性以本字段
    与 pyproject 收窄区间(>=12.2,<13)双重钉住。
    """
    try:
        import PIL

        pillow_version = PIL.__version__
    except Exception:  # noqa: BLE001 — 留痕缺失不阻断评测
        pillow_version = "unknown"
    return {
        "quality_worker": QUALITY_WORKER_VERSION,
        "python": platform.python_version(),
        "pillow": pillow_version,
    }


outbox_dispatcher.register(
    "render_asset.quality_requested",
    dispatch_quality_evaluation,
)
