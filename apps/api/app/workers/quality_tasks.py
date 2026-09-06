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
  (多图协议用真协议);
- 快照缺失/损坏(无 SceneSpec 冻结、无 size_contract 冻结、bundle 重建失败)
  → None:回放项跳过,Q0 以 ``quality_input_provenance_missing`` 如实记录,
  绝不回退运行时重解(§4 原则 #10)。

依赖说明:本模块复用 pipeline/control_bundle 包内私有构建件
(``_layout_from_spec``/``_spec_camera_xy``/``_camera_hash``/
``ASSET_EXTENSIONS_BY_MIME_TYPE``/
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
from datetime import UTC, datetime
from hashlib import sha256
from time import perf_counter
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.storage import (
    Storage,
    StorageBackendError,
    build_design_model_storage,
    build_storage,
)
from app.db import models as db_models
from app.db.session import SessionLocal
from app.domains.outbox import dispatcher as outbox_dispatcher
from app.domains.rendering import error_codes
from app.domains.rendering import pipeline as pipeline_module
from app.domains.rendering.config_freeze import (
    Q3_SEMANTIC_POLICY_VERSION,
    QUALITY_VLM_READY,
    QualityVlmConfigError,
    quality_vlm_capabilities_from_params,
    quality_vlm_response_invalid_retry_budget,
    resolve_frozen_quality_vlm_model,
)
from app.domains.rendering.control_bundle import (
    build_control_bundle,
    bundle_for_delivery,
    load_style_reference_input,
)
from app.domains.rendering.control_maps import select_target_room
from app.domains.rendering.furniture_layout import layout_structure_hash
from app.domains.rendering.instance_map import render_instance_map
from app.domains.rendering.preflight import check_camera
from app.domains.rendering.quality_gate import (
    QUALITY_MODE_OFF,
    quality_gate_modes_from_renderer_snapshot,
)
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    DECISION_UNKNOWN,
    INPUT_HASH_FIELDS,
    INPUT_HASH_UNKNOWN_PLACEHOLDER,
    QualityReportV1,
    canonical_json_sha256,
    derive_quality_input_hash,
)
from app.domains.rendering.quality_rules.q0_input import (
    Q0PreflightReplayContext,
    evaluate_q0_input_consistency,
)
from app.domains.rendering.quality_rules.q1_technical import evaluate_q1_technical
from app.domains.rendering.quality_rules.q2_artifacts import evaluate_q2_artifacts
from app.domains.rendering.quality_service import QualityReportService
from app.domains.rendering.semantic_expectation import (
    SemanticExpectationBuildError,
    build_semantic_expectation,
    compute_semantic_expectation_hash,
)
from app.domains.rendering.semantic_map import control_camera_for_room
from app.domains.rendering.semantic_quality import (
    SemanticQualityReportV1,
    normalize_semantic_quality_report,
)
from app.domains.rendering.size_contract import SizeContract
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.quality_vlm.base import (
    Q3_PROMPT_TEMPLATE_VERSION,
    QualityVlmError,
    QualityVlmImage,
    QualityVlmRequest,
    QualityVlmResponseInvalidError,
    resize_quality_vlm_image,
)
from app.integrations.quality_vlm.factory import build_quality_vlm_adapter
from app.workers.celery_app import celery_app

QUALITY_WORKER_VERSION = "b2.5-shadow-v1"
QUALITY_VLM_ATTEMPT_TYPE = "quality_vlm"
QUALITY_VLM_INTERRUPTED = error_codes.QUALITY_VLM_INTERRUPTED

#: Q3 wireframe_or_placeholder 降级开关（评审后降级，2026-07-27）：Q3 线框判定
#: 在 2048² 写实图上把护墙板分缝/木地板纹理/条纹织物误判为线框占位（误杀率高）。
#: 未经人工标注校准前，wireframe_or_placeholder_detected 字段与对应 issue 不驱动
#: FAIL——规范化报告中的字段置 False、issue 过滤，供应商原始字段和 issue 是否
#: 出现保留在 runtime_version_json.q3_policy_normalization.raw_observation。
#: 校准后改回 True。
Q3_WIREFRAME_DRIVES_FAIL = False

# decision 最差聚合序(§5.3:UNKNOWN 是证据不足而非失败,介于 FAIL 与 PASS)。
_DECISION_RANK = {DECISION_PASS: 0, DECISION_UNKNOWN: 1, DECISION_FAIL: 2}


class QualityVlmAttemptInProgressError(RuntimeError):
    """同一冻结输入已有未过期 Q3 调用，重投任务应稍后重试。"""


@celery_app.task(
    bind=True,
    queue="quality",
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=10,
)
def process_quality_evaluation(self, payload: dict) -> None:
    """quality queue 入口:每条 ``render_asset.quality_requested`` 事件一次评测。

    可靠性语义(实际行为,勿再过度声称):任务幂等(报告唯一键 +
    save_report 竞态回退),崩溃/重复执行安全。投递分两段——

    - ``.delay()`` 失败/未执行:outbox 事件留 pending,由 beat
      ``dispatch_outbox_events`` 补发(分钟级最终一致性);
    - **worker 收到消息后崩溃**:``acks_late + reject_on_worker_lost`` 令
      broker 重新投递消息；
    - **评测抛出异常**:按指数退避显式 ``retry``，最多 10 次；永久父链
      缺失由 ``run_quality_evaluation`` 正常返回死信，不进入重试。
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
        except Exception as error:  # noqa: BLE001 — 仅 transient 异常会走这里
            retry_count = int(self.request.retries or 0)
            countdown = min(60 * (2**retry_count), 3600)
            raise self.retry(exc=error, countdown=countdown) from error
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
    design_model_storage: Storage | None = None,
) -> db_models.RenderQualityReport | None:
    """按冻结门禁执行 Q0/Q1、可选 Q2/Q3 评测。

    返回落库报告行;死信(父链缺失)/无报告路径返回 None。``storage`` 与
    ``design_model_storage`` 缺省按 settings 构建；未配置独立模型桶时二者
    复用。日志只落 hash/id/时延,绝不落签名 URL 与字节内容。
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
    quality_gate = quality_gate_modes_from_renderer_snapshot(
        job.renderer_config_snapshot_json
    )

    # 评测起点指纹:报告与 provenance 都以"评测开始时的资产"为准(§10:
    # 资产 content hash 改变时旧任务不得写 provenance)。
    expected_content_hash = asset.content_hash
    if storage is None:
        settings = get_settings()
        effective_storage = build_storage(settings)
    else:
        settings = None
        effective_storage = storage
    effective_design_model_storage = design_model_storage
    if effective_design_model_storage is None:
        effective_design_model_storage = (
            build_design_model_storage(settings)
            if settings is not None and settings.design_model_storage_bucket
            else effective_storage
        )

    # --- 读取/物化阶段(只读;不写任何主链状态) --------------------------
    image_bytes = _fetch_asset_bytes(asset, effective_storage)
    replay_context, expected_bundle, spec_snapshot_row, frozen_spec = (
        _materialize_replay_context(
            db_session,
            job=job,
            scene=scene,
            tenant_id=tenant_id,
            storage=effective_storage,
            design_model_storage=effective_design_model_storage,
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
    q2_report = (
        evaluate_q2_artifacts(
            image_bytes=image_bytes,
            quality_config=quality_snapshot,
        )
        if quality_gate.q2 != QUALITY_MODE_OFF
        else None
    )
    if q2_report is None:
        log_event(
            "quality.q2.skipped",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            reason="quality_gate_off",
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
    if quality_gate.q3 != QUALITY_MODE_OFF:
        _run_q3_shadow(
            db_session=db_session,
            storage=effective_storage,
            tenant_id=tenant_id,
            job=job,
            scene=scene,
            asset=asset,
            image_bytes=image_bytes,
            replay_context=replay_context,
            expected_content_hash=expected_content_hash,
        )
    else:
        log_event(
            "quality.q3.skipped",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            reason="quality_gate_off",
        )
    _run_plan_only_recovery_safe(
        db_session=db_session,
        tenant_id=tenant_id,
        scene=scene,
        asset=asset,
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


def evaluate_candidate_quality(
    *,
    tenant_id: str,
    render_scene_id: str,
    render_asset_id: str,
    db_session: Session,
    storage: Storage | None = None,
    design_model_storage: Storage | None = None,
) -> db_models.RenderQualityReport | None:
    """评测指定候选资产；不选择资产、不修改场景状态或配额。"""

    return run_quality_evaluation(
        {
            "tenant_id": tenant_id,
            "render_scene_id": render_scene_id,
            "render_asset_id": render_asset_id,
        },
        db_session=db_session,
        storage=storage,
        design_model_storage=design_model_storage,
    )


def _run_q3_shadow(
    *,
    db_session: Session,
    storage: Storage,
    tenant_id: str,
    job: db_models.RenderJob,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
    image_bytes: bytes | None,
    replay_context: Q0PreflightReplayContext | None,
    expected_content_hash: str | None,
) -> None:
    """Run Q3 after B1 has committed; never mutate the render delivery state."""

    snapshot = _quality_vlm_snapshot(job)
    if snapshot.get("status") != QUALITY_VLM_READY:
        log_event(
            "quality.q3.skipped",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            error_code=snapshot.get("error_code"),
            reason="quality_vlm_not_ready",
        )
        return
    if image_bytes is None or replay_context is None or replay_context.furniture_layout is None:
        log_event(
            "quality.q3.skipped",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            error_code=error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            reason="q3_input_unavailable",
        )
        return

    try:
        capabilities = quality_vlm_capabilities_from_params(
            {"quality_vlm": snapshot.get("capabilities")}
        )
        instance_map = render_instance_map(
            replay_context.spatial_model,
            scene.room_type,
            replay_context.furniture_layout,
            *replay_context.bundle.output_size,
            room_id=scene.structure_room_id,
            camera_xy=replay_context.camera_xy,
            camera_eye_height_m=replay_context.camera_eye_height_m,
            camera_target_height_m=replay_context.camera_target_height_m,
            camera_fov_horizontal_deg=replay_context.camera_fov_horizontal_deg,
        )
        if instance_map is None:
            raise SemanticExpectationBuildError("instance map cannot be materialized")
        room = select_target_room(
            replay_context.spatial_model.rooms, scene.structure_room_id, scene.room_type,
        )
        if room is None:
            raise SemanticExpectationBuildError("target room is unavailable")
        camera = control_camera_for_room(
            room,
            *replay_context.bundle.output_size,
            camera_xy=replay_context.camera_xy,
            eye_height_m=replay_context.camera_eye_height_m,
            target_height_m=replay_context.camera_target_height_m,
            fov_horizontal_deg=replay_context.camera_fov_horizontal_deg,
        )
        expectation = build_semantic_expectation(
            spatial_model=replay_context.spatial_model,
            room_type=scene.room_type,
            room_id=scene.structure_room_id,
            furniture_layout=replay_context.furniture_layout,
            control_bundle=replay_context.bundle,
            instance_map=instance_map,
            camera_xy=replay_context.camera_xy,
            camera=camera,
        )
        request = _quality_vlm_request(
            asset=asset,
            effect_bytes=image_bytes,
            replay_context=replay_context,
            instance_png=instance_map.png_bytes,
            expectation=expectation,
            max_pixels_per_image=capabilities.max_pixels_per_image,
            prompt_template_version=_q3_prompt_template_version(snapshot),
        )
    except (SemanticExpectationBuildError, QualityVlmError, ValueError) as error:
        log_event(
            "quality.q3.skipped",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            error_code=error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            reason=error.__class__.__name__,
        )
        return

    input_hash = _quality_vlm_input_hash(request, snapshot)
    input_hashes = {
        **expectation.input_hashes,
        "asset_content_hash": expected_content_hash or "",
        "quality_vlm_config_hash": canonical_json_sha256(snapshot),
    }
    # 同一 scene 上串行化「查找或创建」窗口，避免并发重复投递都看不到 attempt
    # 而各自发起一次供应商调用。事务在 start/settle 的 commit 处释放。
    db_session.execute(
        select(db_models.RenderScene.id)
        .where(db_models.RenderScene.id == scene.id)
        .with_for_update()
    ).scalar_one()
    existing_attempt = _find_quality_vlm_attempt(
        db_session, scene_id=scene.id, input_hash=input_hash
    )
    if existing_attempt is not None:
        if _can_retry_invalid_response(
            db_session=db_session,
            scene_id=scene.id,
            input_hash=input_hash,
            attempt=existing_attempt,
            snapshot=snapshot,
        ):
            attempt = _start_quality_vlm_attempt(
                db_session=db_session,
                scene=scene,
                snapshot=snapshot,
                input_hash=input_hash,
                control_image_hash=request.whitebox_image.content_hash,
                expectation_hash=compute_semantic_expectation_hash(expectation),
                prompt_template_version=request.prompt_template_version,
            )
        else:
            _settle_existing_quality_vlm_attempt(
                db_session=db_session,
                tenant_id=tenant_id,
                scene=scene,
                asset=asset,
                expected_content_hash=expected_content_hash,
                attempt=existing_attempt,
                input_hashes=input_hashes,
                policy_version=str(snapshot.get("policy_version") or Q3_SEMANTIC_POLICY_VERSION),
                snapshot=snapshot,
            )
            return
    else:
        attempt = _start_quality_vlm_attempt(
            db_session=db_session,
            scene=scene,
            snapshot=snapshot,
            input_hash=input_hash,
            control_image_hash=request.whitebox_image.content_hash,
            expectation_hash=compute_semantic_expectation_hash(expectation),
            prompt_template_version=request.prompt_template_version,
        )
    policy_version = str(snapshot.get("policy_version") or Q3_SEMANTIC_POLICY_VERSION)
    while True:
        try:
            entity = resolve_frozen_quality_vlm_model(db_session, tenant_id, snapshot)
            adapter = build_quality_vlm_adapter(entity=entity, frozen_snapshot=snapshot)
            result = adapter.evaluate(request)
            _record_quality_vlm_receipt(
                db_session,
                attempt,
                provider_request_id=result.provider_request_id,
                usage_json=result.usage_json,
            )
            normalized_report, policy_normalization = normalize_semantic_quality_report(
                result.report,
                wireframe_drives_fail=Q3_WIREFRAME_DRIVES_FAIL,
            )
            row = QualityReportService(db_session).save_semantic_report(
                normalized_report,
                tenant_id=tenant_id,
                render_scene_id=scene.id,
                render_asset_id=asset.id,
                input_hash=input_hash,
                input_hashes=input_hashes,
                policy_version=policy_version,
                source_attempt_id=attempt.id,
                runtime_version_json={
                    **_runtime_version(),
                    **(
                        {"q3_normalization": result.normalization}
                        if result.normalization
                        else {}
                    ),
                    "q3_policy_normalization": policy_normalization,
                },
            )
            db_session.commit()
            _attach_q3_report(
                db_session=db_session,
                asset=asset,
                expected_content_hash=expected_content_hash,
                row=row,
            )
            _finalize_quality_vlm_attempt(
                db_session, attempt, status="SUCCEEDED", usage_json=result.usage_json
            )
            log_event(
                "quality.q3.completed",
                render_scene_id=scene.id,
                render_asset_id=asset.id,
                quality_report_id=row.id,
                render_attempt_id=attempt.id,
                decision=row.decision,
            )
            return
        except QualityVlmResponseInvalidError as error:
            _record_quality_vlm_receipt(
                db_session,
                attempt,
                provider_request_id=error.provider_request_id,
                usage_json=error.usage_json,
                response_hash=error.response_hash,
            )
            _finalize_quality_vlm_attempt(
                db_session, attempt, status="FAILED", error_code=error.error_code
            )
            if _can_retry_invalid_response(
                db_session=db_session,
                scene_id=scene.id,
                input_hash=input_hash,
                attempt=attempt,
                snapshot=snapshot,
            ):
                log_event(
                    "quality.q3.response_invalid_retry",
                    render_scene_id=scene.id,
                    render_asset_id=asset.id,
                    render_attempt_id=attempt.id,
                )
                attempt = _start_quality_vlm_attempt(
                    db_session=db_session,
                    scene=scene,
                    snapshot=snapshot,
                    input_hash=input_hash,
                    control_image_hash=request.whitebox_image.content_hash,
                    expectation_hash=compute_semantic_expectation_hash(expectation),
                    prompt_template_version=request.prompt_template_version,
                )
                continue
            _save_q3_unknown(
                db_session=db_session,
                tenant_id=tenant_id,
                scene=scene,
                asset=asset,
                expected_content_hash=expected_content_hash,
                input_hash=input_hash,
                input_hashes=input_hashes,
                policy_version=policy_version,
                attempt=attempt,
                error_code=error.error_code,
            )
            return
        except (QualityVlmConfigError, QualityVlmError) as error:
            _finalize_quality_vlm_attempt(
                db_session, attempt, status="FAILED", error_code=error.error_code
            )
            _save_q3_unknown(
                db_session=db_session,
                tenant_id=tenant_id,
                scene=scene,
                asset=asset,
                expected_content_hash=expected_content_hash,
                input_hash=input_hash,
                input_hashes=input_hashes,
                policy_version=policy_version,
                attempt=attempt,
                error_code=error.error_code,
            )
            return
        except Exception as error:  # noqa: BLE001 - Q3 must not break B1 or delivery
            _finalize_quality_vlm_attempt(
                db_session,
                attempt,
                status="FAILED",
                error_code=error_codes.QUALITY_VLM_PROVIDER_ERROR,
            )
            _save_q3_unknown(
                db_session=db_session,
                tenant_id=tenant_id,
                scene=scene,
                asset=asset,
                expected_content_hash=expected_content_hash,
                input_hash=input_hash,
                input_hashes=input_hashes,
                policy_version=policy_version,
                attempt=attempt,
                error_code=error_codes.QUALITY_VLM_PROVIDER_ERROR,
            )
            log_event(
                "quality.q3.failed",
                render_scene_id=scene.id,
                render_asset_id=asset.id,
                render_attempt_id=attempt.id,
                error_code=error.__class__.__name__,
            )
            return


def _quality_vlm_snapshot(job: db_models.RenderJob) -> dict[str, Any]:
    snapshot = (job.renderer_config_snapshot_json or {}).get("quality_vlm")
    return dict(snapshot) if isinstance(snapshot, dict) else {}


def _run_plan_only_recovery_safe(
    *,
    db_session: Session,
    tenant_id: str,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
) -> None:
    """在质量报告就绪后触发 plan_only 恢复编排（C5）；绝不破坏质量链或交付态。

    与 Q3 shadow 同一条失败隔离纪律：编排任何异常都只记日志、绝不向上传播，
    不改变 selected、场景状态、配额或通知。plan_only 本身不创建付费 attempt、
    不调用供应商；仅当 job 冻结 ``recovery.mode == "plan_only"`` 时产出决策。
    """
    try:
        from app.domains.rendering.recovery_orchestrator import run_plan_only_recovery

        run_plan_only_recovery(
            tenant_id=tenant_id,
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            db_session=db_session,
        )
    except Exception as error:  # noqa: BLE001 — 编排失败不阻断 B1/Q3 与交付
        log_event(
            "render.recovery.plan_only_failed",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            error_code=error_codes.SYSTEM_RECOVERY_DECISION_INVALID,
            detail=error.__class__.__name__,
        )


def _quality_vlm_request(
    *,
    asset: db_models.RenderAsset,
    effect_bytes: bytes,
    replay_context: Q0PreflightReplayContext,
    instance_png: bytes,
    expectation: Any,
    max_pixels_per_image: int,
    prompt_template_version: str = Q3_PROMPT_TEMPLATE_VERSION,
) -> QualityVlmRequest:
    maps = {item.role: item for item in replay_context.bundle.control_maps}
    whitebox = maps.get("whitebox")
    semantic = maps.get("semantic")
    if whitebox is None or semantic is None:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "Q3 requires whitebox and semantic control maps",
        )
    width, height = replay_context.bundle.output_size
    effect_width = asset.width or width
    effect_height = asset.height or height
    request = QualityVlmRequest(
        effect_image=QualityVlmImage(
            role="effect",
            content=effect_bytes,
            mime_type=asset.mime_type or "image/png",
            width=effect_width,
            height=effect_height,
            content_hash=sha256(effect_bytes).hexdigest(),
        ),
        whitebox_image=QualityVlmImage(
            role="whitebox",
            content=whitebox.png_bytes,
            mime_type="image/png",
            width=whitebox.width,
            height=whitebox.height,
            content_hash=whitebox.content_hash,
        ),
        semantic_image=QualityVlmImage(
            role="semantic",
            content=semantic.png_bytes,
            mime_type="image/png",
            width=semantic.width,
            height=semantic.height,
            content_hash=semantic.content_hash,
        ),
        instance_image=QualityVlmImage(
            role="instance",
            content=instance_png,
            mime_type="image/png",
            width=width,
            height=height,
            content_hash=sha256(instance_png).hexdigest(),
        ),
        expectation=expectation,
        prompt_template_version=prompt_template_version,
    )
    resized = {
        image.role: resize_quality_vlm_image(
            image, max_pixels=max_pixels_per_image
        )
        for image in request.images
    }
    return QualityVlmRequest(
        effect_image=resized["effect"],
        whitebox_image=resized["whitebox"],
        semantic_image=resized["semantic"],
        instance_image=resized["instance"],
        expectation=expectation,
        prompt_template_version=prompt_template_version,
    )


def _q3_prompt_template_version(snapshot: dict[str, Any]) -> str:
    """当前 Q3 policy 只允许当前提示词合同。"""

    if snapshot.get("policy_version") == Q3_SEMANTIC_POLICY_VERSION:
        return Q3_PROMPT_TEMPLATE_VERSION
    raise QualityVlmError(
        error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
        "unsupported Q3 semantic policy version",
    )


def _quality_vlm_input_hash(request: QualityVlmRequest, snapshot: dict[str, Any]) -> str:
    return canonical_json_sha256(
        {
            "prompt_template_version": request.prompt_template_version,
            "expectation_hash": compute_semantic_expectation_hash(request.expectation),
            "images": {image.role: image.content_hash for image in request.images},
            "quality_vlm_config_hash": canonical_json_sha256(snapshot),
        }
    )


def _find_quality_vlm_attempt(
    db_session: Session, *, scene_id: str, input_hash: str
) -> db_models.RenderAttempt | None:
    return db_session.scalar(
        select(db_models.RenderAttempt)
        .where(
            db_models.RenderAttempt.render_scene_id == scene_id,
            db_models.RenderAttempt.attempt_type == QUALITY_VLM_ATTEMPT_TYPE,
            db_models.RenderAttempt.input_hash == input_hash,
        )
        .order_by(db_models.RenderAttempt.attempt_no.desc())
        .limit(1)
    )


def _start_quality_vlm_attempt(
    *,
    db_session: Session,
    scene: db_models.RenderScene,
    snapshot: dict[str, Any],
    input_hash: str,
    control_image_hash: str,
    expectation_hash: str,
    prompt_template_version: str = Q3_PROMPT_TEMPLATE_VERSION,
) -> db_models.RenderAttempt:
    model = snapshot.get("model") if isinstance(snapshot.get("model"), dict) else {}
    next_attempt = db_session.scalar(
        select(func.max(db_models.RenderAttempt.attempt_no)).where(
            db_models.RenderAttempt.render_scene_id == scene.id,
            db_models.RenderAttempt.attempt_type == QUALITY_VLM_ATTEMPT_TYPE,
        )
    )
    attempt = db_models.RenderAttempt(
        id=str(uuid4()),
        render_scene_id=scene.id,
        attempt_type=QUALITY_VLM_ATTEMPT_TYPE,
        attempt_no=(next_attempt or 0) + 1,
        status="RUNNING",
        model_protocol=model.get("protocol"),
        model_name=model.get("model"),
        model_params_json=model.get("params"),
        prompt=f"{prompt_template_version}:{expectation_hash}",
        control_image_hash=control_image_hash,
        input_hash=input_hash,
        renderer_config_hash=canonical_json_sha256(snapshot),
        unit_price_snapshot_json=model.get("unit_price"),
        started_at=datetime.now(UTC),
    )
    db_session.add(attempt)
    # 外部 Quality VLM 调用必须发生在 attempt 独立提交之后。
    db_session.commit()
    return attempt


def _record_quality_vlm_receipt(
    db_session: Session,
    attempt: db_models.RenderAttempt,
    *,
    provider_request_id: str | None,
    usage_json: dict[str, Any] | None,
    response_hash: str | None = None,
) -> None:
    db_session.execute(
        update(db_models.RenderAttempt)
        .where(
            db_models.RenderAttempt.id == attempt.id,
            db_models.RenderAttempt.status == "RUNNING",
        )
        .values(
            provider_request_id=provider_request_id,
            usage_json=usage_json,
            output_manifest_hash=response_hash,
        )
    )
    db_session.commit()


def _can_retry_invalid_response(
    *,
    db_session: Session,
    scene_id: str,
    input_hash: str,
    attempt: db_models.RenderAttempt,
    snapshot: dict[str, Any],
) -> bool:
    if attempt.status != "FAILED" or attempt.error_code != error_codes.QUALITY_VLM_RESPONSE_INVALID:
        return False
    retry_budget = quality_vlm_response_invalid_retry_budget(snapshot)
    if retry_budget <= 0:
        return False
    attempt_count = db_session.scalar(
        select(func.count()).where(
            db_models.RenderAttempt.render_scene_id == scene_id,
            db_models.RenderAttempt.attempt_type == QUALITY_VLM_ATTEMPT_TYPE,
            db_models.RenderAttempt.input_hash == input_hash,
        )
    )
    return int(attempt_count or 0) <= retry_budget


def _finalize_quality_vlm_attempt(
    db_session: Session,
    attempt: db_models.RenderAttempt,
    *,
    status: str,
    error_code: str | None = None,
    usage_json: dict[str, Any] | None = None,
) -> None:
    now = datetime.now(UTC)
    started = attempt.started_at or now
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    values: dict[str, Any] = {
        "status": status,
        "finished_at": now,
        "duration_ms": max(int((now - started).total_seconds() * 1000), 0),
        "error_code": error_code,
    }
    if usage_json is not None:
        values["usage_json"] = usage_json
    db_session.execute(
        update(db_models.RenderAttempt)
        .where(
            db_models.RenderAttempt.id == attempt.id,
            db_models.RenderAttempt.status == "RUNNING",
        )
        .values(**values)
    )
    db_session.commit()


def _settle_existing_quality_vlm_attempt(
    *,
    db_session: Session,
    tenant_id: str,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
    expected_content_hash: str | None,
    attempt: db_models.RenderAttempt,
    input_hashes: dict[str, str],
    policy_version: str,
    snapshot: dict[str, Any],
) -> None:
    existing_report = db_session.scalar(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.source_attempt_id == attempt.id
        )
    )
    if existing_report is not None:
        if attempt.status == "RUNNING":
            _finalize_quality_vlm_attempt(db_session, attempt, status="SUCCEEDED")
        return
    if attempt.status == "RUNNING":
        now = datetime.now(UTC)
        started_at = attempt.started_at
        if started_at is not None and started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=UTC)
        stale_after_seconds = _quality_vlm_stale_after_seconds(snapshot)
        if (
            started_at is not None
            and (now - started_at).total_seconds() < stale_after_seconds
        ):
            log_event(
                "quality.q3.attempt_in_progress",
                render_scene_id=scene.id,
                render_asset_id=asset.id,
                render_attempt_id=attempt.id,
                stale_after_seconds=stale_after_seconds,
            )
            raise QualityVlmAttemptInProgressError(
                f"Q3 attempt {attempt.id} 仍在租约窗口内"
            )
        _finalize_quality_vlm_attempt(
            db_session,
            attempt,
            status="FAILED",
            error_code=QUALITY_VLM_INTERRUPTED,
        )
        error_code = QUALITY_VLM_INTERRUPTED
    else:
        error_code = attempt.error_code or error_codes.QUALITY_VLM_RESPONSE_INVALID
    _save_q3_unknown(
        db_session=db_session,
        tenant_id=tenant_id,
        scene=scene,
        asset=asset,
        expected_content_hash=expected_content_hash,
        input_hash=attempt.input_hash or "",
        input_hashes=input_hashes,
        policy_version=policy_version,
        attempt=attempt,
        error_code=error_code,
    )


def _quality_vlm_stale_after_seconds(snapshot: dict[str, Any]) -> int:
    """供应商超时之外留出收据与事务提交余量，再判定 attempt 已中断。"""
    model = snapshot.get("model") if isinstance(snapshot.get("model"), dict) else {}
    params = model.get("params") if isinstance(model.get("params"), dict) else {}
    raw_timeout = params.get("timeout_seconds", 60)
    if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
        timeout_seconds = 60.0
    else:
        timeout_seconds = max(float(raw_timeout), 1.0)
    return max(int(timeout_seconds * 2 + 60), 180)


def _downgrade_q3_wireframe(
    report: SemanticQualityReportV1,
) -> SemanticQualityReportV1:
    """兼容调用面：按当前服务端策略归一 Q3 线框及最终裁决。"""
    normalized, _diagnostics = normalize_semantic_quality_report(
        report,
        wireframe_drives_fail=Q3_WIREFRAME_DRIVES_FAIL,
    )
    return normalized


def _save_q3_unknown(
    *,
    db_session: Session,
    tenant_id: str,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
    expected_content_hash: str | None,
    input_hash: str,
    input_hashes: dict[str, str],
    policy_version: str,
    attempt: db_models.RenderAttempt,
    error_code: str,
) -> None:
    reason = (
        "response_invalid"
        if error_code == error_codes.QUALITY_VLM_RESPONSE_INVALID
        else "provider_unavailable"
    )
    report = SemanticQualityReportV1(
        room_type_match=False,
        visible_opening_recall=0.0,
        unexpected_opening_count=0,
        opening_position_match=False,
        core_furniture_recall=0.0,
        furniture_position_match=False,
        camera_composition_match=False,
        wireframe_or_placeholder_detected=False,
        severe_structure_drift=False,
        aesthetic_score=0.0,
        confidence=0.0,
        issues=(),
        decision="UNKNOWN",
        unknown_reason=reason,
    )
    row = QualityReportService(db_session).save_semantic_report(
        report,
        tenant_id=tenant_id,
        render_scene_id=scene.id,
        render_asset_id=asset.id,
        input_hash=input_hash,
        input_hashes=input_hashes,
        policy_version=policy_version,
        source_attempt_id=attempt.id,
        runtime_version_json={**_runtime_version(), "quality_vlm_error_code": error_code},
    )
    db_session.commit()
    _attach_q3_report(
        db_session=db_session,
        asset=asset,
        expected_content_hash=expected_content_hash,
        row=row,
    )


def _attach_q3_report(
    *,
    db_session: Session,
    asset: db_models.RenderAsset,
    expected_content_hash: str | None,
    row: db_models.RenderQualityReport,
) -> None:
    attached = QualityReportService(db_session).attach_report_to_asset_provenance(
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


def _resolve_generation_attempt(
    db_session: Session,
    *,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
) -> db_models.RenderAttempt | None:
    """按资产的显式 provenance 锚点解析 source generation attempt。

    selected 资产、attempt 终态和质量事件由 pipeline 同一事务提交。普通
    资产可由 ``attempt.asset_id`` 精确回链；精修资产的 generation attempt
    指向 A candidate，因此使用 ``provenance.generation_attempt_id``。不再按
    场景最近终态猜测，避免把上一轮失败 attempt 错挂到当前资产。
    """
    provenance = asset.provenance_manifest_json or {}
    source_id = provenance.get("generation_attempt_id")
    if isinstance(source_id, str) and source_id:
        source = db_session.get(db_models.RenderAttempt, source_id)
        if (
            source is not None
            and source.attempt_type == "generation"
            and source.render_scene_id == scene.id
        ):
            return source
        return None
    attempt = db_session.scalar(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.asset_id == asset.id,
            db_models.RenderAttempt.attempt_type == "generation",
        )
    )
    return attempt


# ---------------------------------------------------------------------------
# 报告合并(唯一出口)
# ---------------------------------------------------------------------------


def _merge_reports(
    *,
    q0_report: QualityReportV1,
    q1_report: QualityReportV1,
    q2_report: QualityReportV1 | None,
) -> QualityReportV1:
    """Q0+Q1+(可选 Q2) → 一份 deterministic 报告。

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
    evaluated_reports = [("q1", q1_report)]
    if q2_report is not None:
        evaluated_reports.append(("q2", q2_report))
    for label, report in evaluated_reports:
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
    if q2_report is not None:
        rule_versions.update(q2_report.rule_versions)
    rule_versions.update(q1_report.rule_versions)
    rule_versions.update(q0_report.rule_versions)

    decisions = [q0_report.decision, q1_report.decision]
    if q2_report is not None:
        decisions.append(q2_report.decision)
    decision = max(decisions, key=lambda item: _DECISION_RANK[item])
    q2_metrics = q2_report.metrics if q2_report is not None else ()
    q2_issues = q2_report.issues if q2_report is not None else ()
    return QualityReportV1(
        decision=decision,
        rule_versions=rule_versions,
        input_hashes=merged_inputs,
        metrics=q0_report.metrics + q1_report.metrics + q2_metrics,
        issues=q0_report.issues + q1_report.issues + q2_issues,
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
    storage: Storage,
    design_model_storage: Storage,
):
    """物化 Q0 回放上下文;快照缺失/损坏 → 四项皆 None(Q0 记缺失,不回退)。

    分两段守卫:无 SceneSpec 冻结 = 无冻结输入可回放,直接全 None;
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
        spatial_model = pipeline_module._spatial_model_from_v2(frozen_spec)
        layout = pipeline_module._layout_from_spec(frozen_spec)
        camera_xy = pipeline_module._spec_camera_xy(frozen_spec)
        if not check_camera(
            camera_xy,
            select_target_room(
                spatial_model.rooms, scene.structure_room_id, scene.room_type
            ),
        ).ok:
            raise ValueError("frozen camera rejected by check_camera")
        scene_spec_hash = spec_row.content_hash or ""
        (
            camera_eye_height_m,
            camera_target_height_m,
            camera_fov_horizontal_deg,
        ) = pipeline_module._spec_camera_render_parameters(frozen_spec)
        # M4-5：回放重建必须与生产同口径——补装载 ai_control 网格、appearance_ref
        # 主推/sheet、semantic 真几何/footprint 来源清单，否则 bundle_hash 与生产实发
        # 口径漂移，误报 quality_input_bundle_mismatch（production 与 replay 共用
        # pipeline_module 的模块级装载函数保证同规则）。
        furniture_meshes = pipeline_module._load_furniture_meshes_from_storage(
            design_model_storage, frozen_spec
        )
        appearance_primary, appearance_sheet = (
            pipeline_module._load_appearance_refs_from_storage(
                design_model_storage, frozen_spec, layout
            )
        )
        real_geo_slots, footprint_slots = pipeline_module._geometry_source_slots(
            layout, furniture_meshes
        )
        geometry_maps = pipeline_module._rasterize_geometry_maps_for_bundle(
            control_renderer_version=(
                frozen_spec.metadata.input_contract.control_renderer_version
            ),
            spatial_model=spatial_model,
            room_type=scene.room_type,
            size_contract=size_contract,
            room_id=scene.structure_room_id,
            camera_xy=camera_xy,
            furniture_layout=layout,
            camera_eye_height_m=camera_eye_height_m,
            camera_target_height_m=camera_target_height_m,
            camera_fov_horizontal_deg=camera_fov_horizontal_deg,
            furniture_meshes=furniture_meshes,
        )
        full_bundle = build_control_bundle(
            spatial_model,
            scene.room_type,
            size_contract,
            room_id=scene.structure_room_id,
            camera_xy=camera_xy,
            furniture_layout=layout,
            furniture_style=(
                frozen_spec.metadata.input_contract.furniture_control_style
            ),
            scene_spec_hash=scene_spec_hash,
            camera_hash=pipeline_module._camera_hash_for_spec(
                frozen_spec,
                camera_xy,
            ),
            layout_hash=(
                layout_structure_hash(layout.to_dict()) if layout is not None else ""
            ),
            schema_version=frozen_spec.metadata.input_contract.control_bundle_schema_version,
            style_reference=load_style_reference_input(
                frozen_spec.design.style_reference,
                storage,
            ),
            semantic_palette_version=frozen_spec.metadata.input_contract.semantic_palette_version,
            control_renderer_version=frozen_spec.metadata.input_contract.control_renderer_version,
            camera_eye_height_m=camera_eye_height_m,
            camera_target_height_m=camera_target_height_m,
            camera_fov_horizontal_deg=camera_fov_horizontal_deg,
            furniture_meshes=furniture_meshes,
            appearance_primary=tuple(appearance_primary),
            appearance_sheet_refs=tuple(appearance_sheet),
            real_geometry_slot_ids=real_geo_slots,
            footprint_slot_ids=footprint_slots,
            geometry_maps=geometry_maps,
            geometry_control_recipe_version=(
                frozen_spec.metadata.input_contract.geometry_control_recipe_version
            ),
        )
        bundle = bundle_for_delivery(full_bundle)
    except StorageBackendError:
        # 存储 5xx/超时（瞬时）：不能吞成「重建缺失 → Q0 FAIL」，上抛交 worker 退避重试，
        # 与本模块 transient 存储异常契约一致。
        raise
    except Exception as error:  # noqa: BLE001 — 物化失败 = 记缺失,不翻转评测
        log_event(
            "quality.context.materialize_failed",
            render_scene_id=scene.id,
            render_asset_id=None,
            error_code=error_codes.QUALITY_SYSTEM_CONTEXT_INVALID,
            detail=error.__class__.__name__,
        )
        return (None, None, spec_row, None)

    # 实发口径(阶段 D:新链只走多图协议,bundle 完整发送,与 pipeline
    # attempt.input_hash / control_maps_sent 同一实发口径);相机按 preflight
    # 实跑口径(推导相机 → None)。
    model_snapshot = (job.renderer_config_snapshot_json or {}).get("model") or {}
    protocol = str(model_snapshot.get("protocol") or "")
    render_mode = frozen_spec.metadata.input_contract.render_mode
    replay_context = Q0PreflightReplayContext(
        spatial_model=spatial_model,
        room_id=scene.structure_room_id,
        room_type=scene.room_type,
        camera_xy=camera_xy,
        bundle=bundle,
        size_contract=size_contract,
        protocol=protocol,
        render_mode=render_mode,
        furniture_layout=layout,
        camera_hash=pipeline_module._camera_hash_for_spec(
            frozen_spec,
            camera_xy,
        ),
        camera_eye_height_m=(
            camera_eye_height_m
        ),
        camera_target_height_m=(
            camera_target_height_m
        ),
        camera_fov_horizontal_deg=(
            camera_fov_horizontal_deg
        ),
    )
    # expected_bundle = 完整 bundle(与 pipeline attempt.input_hash / control_maps_sent
    # 留痕同一实发口径)。
    return replay_context, bundle, spec_row, frozen_spec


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
    """声明扩展名优先读取对象路径，缺失时才回退 MIME 映射。"""
    path = asset.object_path or ""
    if "." in path:
        return "." + path.rsplit(".", 1)[-1].lower()
    by_mime = pipeline_module.ASSET_EXTENSIONS_BY_MIME_TYPE.get(
        (asset.mime_type or "").lower()
    )
    if by_mime:
        return f".{by_mime}"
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
