"""Q0 输入一致性对账规则(阶段 B1 / Task B1.3,设计 §6.1、§2.1、§5.3)。

Q0 的唯一新增职责是**对账**:把生产链路各记录点已留痕的 hash/identity
与当前重建的冻结输入逐字段比对,把「已校验事实」与「跨记录不一致」转成
可审计 issue。它不重新实现任何结构、相机、尺寸或控制包校验器——那一层
判断只有一个事实源:``preflight.run_preflight`` 及其复用的公共件
(§6.1「不得在 Q0 复制规则」)。

对账矩阵(每条对应一类稳定 issue code,error 级 → 报告 FAIL):

a. 跨记录 input hash 三方对账(``QUALITY_INPUT_HASH_MISMATCH``):
   attempt.input_hash vs asset.render_input_hash vs 按记录实发集合重算的
   bundle hash(基准为**实发口径**的重建 bundle,即回放上下文
   ``bundle`` 字段——留痕按实发图集合推导,全量 bundle_hash 含未发图
   时必然不等,用全量包对账是设计内恒误报,B1.6 装配时钉死);同源三
   hash(scene_spec/camera/layout)的冻结值 vs bundle 声明值;资产 ↔
   generation attempt ↔ scene 的 identity 链
   (asset_id/render_scene_id/scene_spec_snapshot_id)。selected_asset_id
   漂移是唯一例外:重渲染中的合法中间态,只记 warning 观察项;
b. renderer config hash 三方对账(``QUALITY_INPUT_CONFIG_MISMATCH``):
   attempt.renderer_config_hash vs asset.renderer_config_hash vs job 冻结
   ``renderer_config_snapshot_json`` 的 canonical SHA-256;worker 声明的
   期望值与快照重算不符同样落此码(装配 bug,显式 FAIL);
c. 控制图对账(``QUALITY_INPUT_CONTROL_MAP_MISMATCH``):provenance
   ``control_maps_sent`` 记录的实发集合 vs **实发口径**重建 bundle 的
   (role, delivery, content_hash)——单图降级协议下以全量包比对会把
   未发的 semantic 图误判 role 漂移(P2-8);
d. 缺失冻结数据(``QUALITY_INPUT_PROVENANCE_MISSING``):无 generation
   attempt、render_input_hash/renderer_config_hash 为 NULL、无 provenance
   实发记录、无 SceneSpec 快照、无重建 bundle——一律记缺失 issue,绝不
   猜测或回退运行时重解(§4 原则 #10 同语义);
e. 留痕 schema/version 漂移(``QUALITY_INPUT_SCHEMA_VERSION_DRIFT``):
   bundle.schema_version ≠ CONTROL_BUNDLE_SCHEMA_VERSION,或冻结质量快照
   config_version ≠ QUALITY_CONFIG_V1。

实发口径 bundle hash 约定(P2-8 冻结):报告的 ``control_bundle_hash``
input 分量 = **实发子集 bundle hash**,与 ``attempt.input_hash`` 同口径——
同一基准 bundle 即 (a')/(c) 对账所用的实发口径重建 bundle(回放上下文
``bundle`` 字段)。该 bundle 必须携带 ``_derive_bundle_hash`` 对实发图
子集派生的真实 hash(带 scene_spec/camera/layout/output_size 上下文,
按 role 排序规范形);置空 bundle_hash 是装配 bug,按
``QUALITY_INPUT_BUNDLE_MISMATCH`` 显式 FAIL,绝不静默回退全量包
hash 第二口径。

layout_hash 对账口径(B1.3 评审修正,冻结于此):pipeline 的留痕值是
``layout_structure_hash(layout.to_dict())``(pipeline.py 构建 bundle 处),
layout 由冻结 SceneSpec 经 ``_layout_from_spec`` 纯数据搬运重建。Q0 因此
在回放上下文接收调用方按**同一代码路径**重建的 ``FurnitureLayout``,
对 ``layout.to_dict()`` 调公共 ``furniture_layout.layout_structure_hash``
与 bundle.layout_hash 比对——不发明第二份 payload(房间几何拼装的
payload 与生产口径永远不等,B1.6 接线后会对每个资产误报 FAIL)。布局
无法重建(无回放上下文 / 上下文未带布局)→ 跳过本项:metrics 记
layout_reconciled=0,issue evidence 记 skipped_reason,不静默放行也不误报。

preflight 回放语义(§6.1 末段,本模块选定并冻结的口径):

- 历史数据没有结构化 preflight 留痕时(pipeline 现状:preflight 结论只在
  失败时以 failure_code 落 scene,成功侧无持久化),Q0 接受调用方物化的
  ``Q0PreflightReplayContext``,调用**同一个** ``run_preflight`` 公共函数
  回放,结论折进 metrics(preflight_replayed/preflight_ok/
  preflight_failure_code_present);
- 回放失败**不翻转** Q0 裁决:preflight 失败场景在生产前置流程根本不会
  产出资产;「资产存在 + 回放失败」意味着漂移或留痕失真,以
  ``QUALITY_INPUT_PREFLIGHT_REPLAY_FAILED``(warning,decision=PASS)留痕,
  报告裁决仍由对账项决定;
- 回放上下文缺失(重建失败等降级路径)→ preflight_replayed=0,不编造结论。

纯函数边界(§2.2):本模块不 import Session、不持有 renderer/storage,只读
传入 ORM 对象的已加载属性;不 add/commit/flush,不修改任何 ORM 属性——
对账发现不一致只产出 issue,绝不"顺手修"留痕。运行审计
(runtime_audit/source_attempt_id)恒空,由 B1.6 worker 负责留痕。

历史数据缺口(已于 B1.6 补齐,保留作审计背景):B1.6 之前 pipeline 不写
RenderAsset.render_input_hash/renderer_config_hash/
provenance_manifest_json.control_maps_sent,也不写 attempt.renderer_config_hash
——B1.6 已在资产/attempt 落库处补齐这些留痕列(值在主链事务内均可得);
在 B1.6 之前落库的旧资产仍会稳定报 QUALITY_INPUT_PROVENANCE_MISSING
(shadow 模式下这正是缺口探测的预期行为)。layout_hash 重建约定钉死为真实
``FurnitureLayout.to_dict()``(经 pipeline ``_layout_from_spec`` 同路径
重建),worker 装配回放上下文按该路径物化,无第二份 payload。
"""

import hashlib
from dataclasses import dataclass
from typing import Any

from app.db import models as db_models
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import QUALITY_CONFIG_V1
from app.domains.rendering.control_bundle import (
    SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS,
    ControlBundle,
)
from app.domains.rendering.control_maps import SpatialModel
from app.domains.rendering.furniture_layout import (
    FurnitureLayout,
    layout_structure_hash,
)
from app.domains.rendering.materialized_input import (
    CONTROL_MAPS_SENT_SCHEMA_V1,
    CONTROL_MAPS_SENT_SCHEMA_V3,
    CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY,
    V3_REQUIRED_FIELDS,
)
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.preflight import run_preflight
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    QualityIssueV1,
    QualityMetricV1,
    QualityReportV1,
    canonical_json_sha256,
)
from app.domains.rendering.size_contract import SizeContract

RULE_VERSION_Q0_RECONCILIATION = "q0-reconciliation-v1"

#: provenance_manifest_json 中实发控制图集合的键(§6.1「实发控制图集合」)。
#: pipeline 尚未写入(见模块 docstring 缺口记录);B1.6 补齐后本键即对账数据源。
PROVENANCE_CONTROL_MAPS_SENT_KEY = "control_maps_sent"

#: 全链唯一 canonical JSON SHA-256 helper(B1.6 装配收敛):模块内别名保留,
#: 语义由 quality_report.canonical_json_sha256 单点冻结(UTF-8 原文)。
_canonical_json_sha256 = canonical_json_sha256


@dataclass(frozen=True)
class Q0PreflightReplayContext:
    """preflight 回放与布局对账的物化输入(与 pipeline 生产口径同形)。

    由调用方(B1.6 worker)按生产口径物化:bundle 为实发口径(单图降级
    协议给裁剪后的子集 bundle,P2-8 起携带实发子集派生 bundle_hash——
    与 pipeline attempt.input_hash 同一推导规则,绝不置空),camera_xy
    为 preflight 实跑口径(camera_is_derived → None),protocol 为
    preflight 判定所用协议;``furniture_layout`` 为经 pipeline
    ``_layout_from_spec`` 同一代码路径从冻结 SceneSpec 重建的布局
    (layout_hash 对账的数据源,见模块 docstring 口径段;无布局/未重建
    → None,layout 对账跳过并留痕)。
    本模块只负责把这些交给同一个 run_preflight / layout_structure_hash——
    回放参数构造若与生产不一致属装配问题,由 hash 对账项兜住。
    """

    spatial_model: SpatialModel
    room_id: str | None
    room_type: str
    camera_xy: CameraXY | None
    bundle: ControlBundle
    size_contract: SizeContract
    protocol: str
    render_mode: str = "edit"
    furniture_layout: FurnitureLayout | None = None
    camera_hash: str | None = None
    camera_eye_height_m: float | None = None
    camera_target_height_m: float | None = None
    camera_fov_horizontal_deg: float | None = None


def evaluate_q0_input_consistency(
    *,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
    generation_attempt: db_models.RenderAttempt | None,
    render_job: db_models.RenderJob,
    scene_spec_snapshot: db_models.SceneSpecSnapshot | None,
    expected_bundle: ControlBundle | None,
    expected_renderer_config_hash: str | None,
    preflight_replay: Q0PreflightReplayContext | None,
) -> QualityReportV1:
    """对账 scene/asset/generation attempt/job 冻结输入,产出 Q0 报告(纯函数)。

    ``expected_bundle`` 为**实发口径**的重建 bundle(单图降级协议 = 裁剪
    子集 + 实发子集派生 bundle_hash;B1.6 worker 直接移交回放上下文里的
    实发 bundle):报告 input 分量、(a) 同源 hash 对账、(c) 控制图对账的
    共同参照。任一 error 级 issue → FAIL;全部一致(或无 error)→ PASS。
    缺失的输入 hash 分量在报告 input 块中以空串占位(未知而非伪造),
    对应的缺失事实同时以 QUALITY_INPUT_PROVENANCE_MISSING issue 显式
    记录——空串本身不是裁决依据,issue 才是。
    """
    issues: list[QualityIssueV1] = []
    metrics: list[QualityMetricV1] = []

    snapshot = render_job.renderer_config_snapshot_json
    quality_snapshot = snapshot.get("quality") if isinstance(snapshot, dict) else None
    job_config_hash = (
        _canonical_json_sha256(snapshot) if isinstance(snapshot, dict) else None
    )
    quality_config_hash = (
        _canonical_json_sha256(quality_snapshot)
        if isinstance(quality_snapshot, dict)
        else None
    )
    sent_entries = _sent_control_map_entries(asset)
    sent_schema_version = _control_maps_sent_schema_version(asset)
    recorded_input_hash = _first_non_empty(
        _clean(generation_attempt.input_hash) if generation_attempt is not None else None,
        _clean(asset.render_input_hash),
    )

    # --- (e) 留痕 schema/version 漂移 -----------------------------------
    _schema_version_reconcile(
        expected_bundle=expected_bundle,
        quality_snapshot=quality_snapshot,
        issues=issues,
    )

    # --- (a) 跨记录 input hash / identity / 冻结输入 hash 对账 ------------
    cross_record_mismatch = _identity_reconcile(
        scene=scene,
        asset=asset,
        generation_attempt=generation_attempt,
        scene_spec_snapshot=scene_spec_snapshot,
        expected_bundle=expected_bundle,
        issues=issues,
    )
    if _frozen_input_reconcile(
        preflight_replay=preflight_replay,
        expected_bundle=expected_bundle,
        issues=issues,
        metrics=metrics,
    ):
        cross_record_mismatch = True
    metrics.append(
        QualityMetricV1(
            name="input_hash_match",
            value=0.0 if cross_record_mismatch else 1.0,
            decision=DECISION_FAIL if cross_record_mismatch else DECISION_PASS,
        )
    )

    # --- (b) renderer config hash 三方对账 -------------------------------
    config_mismatch = _config_reconcile(
        generation_attempt=generation_attempt,
        asset=asset,
        job_config_hash=job_config_hash,
        expected_renderer_config_hash=expected_renderer_config_hash,
        issues=issues,
    )
    metrics.append(
        QualityMetricV1(
            name="renderer_config_match",
            value=0.0 if config_mismatch else 1.0,
            decision=DECISION_FAIL if config_mismatch else DECISION_PASS,
        )
    )

    # --- (c) 控制图 role/delivery/content_hash 对账 -----------------------
    # 基准是实发口径 bundle(provenance control_maps_sent 记的是实发图集合):
    # 单图降级协议下以全量包比对会把"未发的 semantic 图"误判 role 漂移(P2-8)。
    sent_basis_bundle = (
        preflight_replay.bundle if preflight_replay is not None else None
    )
    if sent_entries is not None and sent_basis_bundle is not None:
        _control_maps_reconcile(
            sent_entries=sent_entries,
            bundle=sent_basis_bundle,
            schema_version=sent_schema_version,
            issues=issues,
        )

    # --- (a') 记录实发 vs 当前重建 bundle hash ---------------------------
    # 对账基准是**实发口径**的重建 bundle(replay context 里的裁剪版):
    # 记录留痕(attempt.input_hash / asset.render_input_hash)按实发图集合
    # 推导,全量 bundle_hash 含未发图时必然不等(设计内的恒误报),故取
    # replay.bundle(与生产 bundle_for_model 同规则裁剪 + 实发子集派生 hash)。
    bundle_mismatch = _reconstructed_bundle_reconcile(
        expected_bundle=sent_basis_bundle,
        recorded_input_hash=recorded_input_hash,
        sent_entries=sent_entries,
        issues=issues,
    )
    metrics.append(
        QualityMetricV1(
            name="bundle_hash_match",
            value=0.0 if bundle_mismatch else 1.0,
            decision=DECISION_FAIL if bundle_mismatch else DECISION_PASS,
        )
    )

    # --- (d') 尺寸契约回放一致性(§6.1 对账项:尺寸契约) -------------------
    size_match = _size_contract_reconcile(
        preflight_replay=preflight_replay,
        expected_bundle=expected_bundle,
        issues=issues,
    )
    metrics.append(
        QualityMetricV1(
            name="size_contract_match",
            value=1.0 if size_match else 0.0,
            decision=DECISION_PASS if size_match else DECISION_FAIL,
        )
    )

    # --- preflight 回放(同一个 run_preflight,不复制规则) ------------------
    _preflight_replay(preflight_replay=preflight_replay, issues=issues, metrics=metrics)

    # --- (d) 缺失冻结数据(最后聚合,一条 issue 列全字段) -------------------
    missing_fields = _missing_frozen_fields(
        generation_attempt=generation_attempt,
        asset=asset,
        job_config_hash=job_config_hash,
        scene_spec_snapshot=scene_spec_snapshot,
        expected_bundle=expected_bundle,
        sent_entries=sent_entries,
    )
    if missing_fields:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_PROVENANCE_MISSING,
                evidence={"missing_fields": missing_fields},
                message=f"缺失冻结/留痕数据,相关对账项跳过: {', '.join(missing_fields)}",
            )
        )

    decision = (
        DECISION_FAIL
        if any(issue.severity == SEVERITY_ERROR for issue in issues)
        else DECISION_PASS
    )
    # 报告 input 分量口径(P2-8 冻结约定):control_bundle_hash = **实发子集**
    # bundle hash,与 attempt.input_hash 同口径(同一基准 bundle 即 (a')/(c)
    # 对账所用的实发口径重建 bundle;全量包 hash 含未发图,填进报告会让
    # 报告与留痕在两个口径上,设计内恒误报)。scene_spec/camera/layout 三分量
    # 不受裁剪影响,取重建 bundle 声明值(与冻结记录一致)。
    report_basis = sent_basis_bundle if sent_basis_bundle is not None else expected_bundle
    return QualityReportV1(
        decision=decision,
        rule_versions={"q0_reconciliation": RULE_VERSION_Q0_RECONCILIATION},
        input_hashes={
            "scene_spec_hash": expected_bundle.scene_spec_hash if expected_bundle else "",
            "camera_hash": expected_bundle.camera_hash if expected_bundle else "",
            "layout_hash": expected_bundle.layout_hash if expected_bundle else "",
            "control_bundle_hash": (
                report_basis.bundle_hash if report_basis is not None else ""
            ),
            "asset_content_hash": _clean(asset.content_hash) or "",
            "quality_config_hash": quality_config_hash or "",
        },
        metrics=tuple(metrics),
        issues=tuple(issues),
    )


# ---------------------------------------------------------------------------
# 对账家族(全部纯函数;不导出,口径演进随 RULE_VERSION 升版)
# ---------------------------------------------------------------------------


def _error(code: str, *, evidence: dict[str, Any], message: str) -> QualityIssueV1:
    return QualityIssueV1(
        code=code,
        severity=SEVERITY_ERROR,
        decision=DECISION_FAIL,
        evidence=evidence,
        message=message,
    )


def _warning(code: str, *, evidence: dict[str, Any], message: str) -> QualityIssueV1:
    return QualityIssueV1(
        code=code,
        severity=SEVERITY_WARNING,
        decision=DECISION_PASS,
        evidence=evidence,
        message=message,
    )


def _clean(value: object) -> str | None:
    """留痕 hash 字段归一:非空字符串返回原值,其余(None/空串)视为未留痕。"""
    if isinstance(value, str) and value:
        return value
    return None


def _first_non_empty(*values: str | None) -> str | None:
    for value in values:
        if value is not None:
            return value
    return None


def _camera_hash(camera_xy: CameraXY | None) -> str:
    """与 pipeline._camera_hash 同规则(取整后序列化,sha256 前 16 位)。

    刻意与 pipeline 实现同源复制一行规则而非 import 私有函数:pipeline 的
    `_camera_hash` 是其模块私有件;若该口径演进,本函数与 RULE_VERSION
    同步升版,避免私有契约被跨模块静默依赖。hash 对账(camera_hash 字段)
    会钉住任何未同步的漂移。
    """
    if camera_xy is None:
        canonical = "none"
    else:
        (eye_x, eye_y), (target_x, target_y) = camera_xy
        canonical = repr((round(eye_x), round(eye_y), round(target_x), round(target_y)))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _schema_version_reconcile(
    *,
    expected_bundle: ControlBundle | None,
    quality_snapshot: object,
    issues: list[QualityIssueV1],
) -> None:
    """(e) 留痕 schema/version 漂移:ControlBundle schema 与质量配置版本。"""
    if expected_bundle is not None and (
        expected_bundle.schema_version
        not in SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS
    ):
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_SCHEMA_VERSION_DRIFT,
                evidence={
                    "field": "control_bundle_schema_version",
                    "expected": sorted(SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS),
                    "actual": expected_bundle.schema_version,
                },
                message=(
                    f"ControlBundle schema_version 漂移: "
                    f"{expected_bundle.schema_version!r} != "
                    f"{sorted(SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS)!r}"
                ),
            )
        )
    if isinstance(quality_snapshot, dict):
        quality_version = quality_snapshot.get("config_version")
        if quality_version != QUALITY_CONFIG_V1:
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_SCHEMA_VERSION_DRIFT,
                    evidence={
                        "field": "quality_config_version",
                        "expected": QUALITY_CONFIG_V1,
                        "actual": str(quality_version),
                    },
                    message=(
                        f"质量配置版本漂移: {quality_version!r} != {QUALITY_CONFIG_V1!r}"
                    ),
                )
            )


def _identity_reconcile(
    *,
    scene: db_models.RenderScene,
    asset: db_models.RenderAsset,
    generation_attempt: db_models.RenderAttempt | None,
    scene_spec_snapshot: db_models.SceneSpecSnapshot | None,
    expected_bundle: ControlBundle | None,
    issues: list[QualityIssueV1],
) -> bool:
    """(a) 跨记录 input hash 与 identity 链对账。返回是否有 error 级不一致。"""
    mismatch = False
    if generation_attempt is not None:
        if _clean(generation_attempt.input_hash) and _clean(asset.render_input_hash) and (
            generation_attempt.input_hash != asset.render_input_hash
        ):
            mismatch = True
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_HASH_MISMATCH,
                    evidence={
                        "field": "input_hash",
                        "attempt_input_hash": generation_attempt.input_hash,
                        "asset_render_input_hash": asset.render_input_hash,
                        # 对账基准 = 当前重建的实发 hash(记录值应等于它);
                        # 重建缺失时锚定另一侧记录值。
                        "expected_input_hash": (
                            expected_bundle.bundle_hash
                            if expected_bundle is not None
                            else asset.render_input_hash
                        ),
                    },
                    message="attempt.input_hash 与 asset.render_input_hash 不一致",
                )
            )
        provenance = asset.provenance_manifest_json or {}
        source_attempt_id = provenance.get("generation_attempt_id")
        source_chain_matches = source_attempt_id == generation_attempt.id
        if (
            _clean(generation_attempt.asset_id)
            and generation_attempt.asset_id != asset.id
            and not source_chain_matches
        ):
            mismatch = True
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_HASH_MISMATCH,
                    evidence={
                        "field": "attempt_asset_linkage",
                        "attempt_asset_id": generation_attempt.asset_id,
                        "asset_id": asset.id,
                    },
                    message="generation attempt 未回链被评测资产且无 source provenance",
                )
            )
        if generation_attempt.render_scene_id != scene.id:
            mismatch = True
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_HASH_MISMATCH,
                    evidence={
                        "field": "attempt_scene_id",
                        "attempt_render_scene_id": generation_attempt.render_scene_id,
                        "scene_id": scene.id,
                    },
                    message="generation attempt 不属于被评测场景",
                )
            )
    if _clean(scene.selected_asset_id) and scene.selected_asset_id != asset.id:
        # 重渲染中的合法中间态(新资产已选中、旧资产仍可被评测):观察项,不裁决。
        issues.append(
            _warning(
                error_codes.QUALITY_INPUT_HASH_MISMATCH,
                evidence={
                    "field": "selected_asset_id",
                    "scene_selected_asset_id": scene.selected_asset_id,
                    "asset_id": asset.id,
                },
                message="场景当前选中资产不是被评测资产(重渲染中间态或择优漂移)",
            )
        )
    if (
        scene_spec_snapshot is not None
        and _clean(scene.scene_spec_snapshot_id)
        and scene.scene_spec_snapshot_id != scene_spec_snapshot.id
    ):
        mismatch = True
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_HASH_MISMATCH,
                evidence={
                    "field": "scene_spec_snapshot_linkage",
                    "scene_scene_spec_snapshot_id": scene.scene_spec_snapshot_id,
                    "snapshot_id": scene_spec_snapshot.id,
                },
                message="scene 绑定的 SceneSpec 快照与评测所用快照不一致",
            )
        )
    if scene_spec_snapshot is not None and expected_bundle is not None and (
        scene_spec_snapshot.content_hash != expected_bundle.scene_spec_hash
    ):
        mismatch = True
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_HASH_MISMATCH,
                evidence={
                    "field": "scene_spec_hash",
                    "snapshot_content_hash": scene_spec_snapshot.content_hash,
                    "bundle_scene_spec_hash": expected_bundle.scene_spec_hash,
                },
                message="冻结 SceneSpec content_hash 与 bundle.scene_spec_hash 不一致",
            )
        )
    return mismatch


def _frozen_input_reconcile(
    *,
    preflight_replay: Q0PreflightReplayContext | None,
    expected_bundle: ControlBundle | None,
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
) -> bool:
    """(d) 冻结输入 hash 一致性:回放机位/重建布局 vs bundle 声明值。

    layout_hash 口径(模块 docstring 冻结):重算 ``layout.to_dict()`` 的公共
    ``layout_structure_hash``——与 pipeline ``layout_structure_hash(
    layout.to_dict())`` 留痕同一代码路径。布局缺失 → 跳过并留痕
    (layout_reconciled=0 + skipped_reason evidence),不误报。
    返回是否有 error 级不一致。
    """
    mismatch = False
    if preflight_replay is not None and expected_bundle is not None:
        replay_camera_hash = (
            preflight_replay.camera_hash
            or _camera_hash(preflight_replay.camera_xy)
        )
        if replay_camera_hash != expected_bundle.camera_hash:
            mismatch = True
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_HASH_MISMATCH,
                    evidence={
                        "field": "camera_hash",
                        "replay_camera_hash": replay_camera_hash,
                        "bundle_camera_hash": expected_bundle.camera_hash,
                    },
                    message="回放机位 hash 与 bundle.camera_hash 不一致",
                )
            )
    layout_reconciled = False
    if expected_bundle is not None and _clean(expected_bundle.layout_hash):
        layout = preflight_replay.furniture_layout if preflight_replay else None
        if layout is not None:
            layout_reconciled = True
            recomputed = layout_structure_hash(layout.to_dict())
            if recomputed != expected_bundle.layout_hash:
                mismatch = True
                issues.append(
                    _error(
                        error_codes.QUALITY_INPUT_HASH_MISMATCH,
                        evidence={
                            "field": "layout_hash",
                            "recomputed_layout_hash": recomputed,
                            "bundle_layout_hash": expected_bundle.layout_hash,
                        },
                        message="重建布局 hash 与 bundle.layout_hash 不一致",
                    )
                )
        else:
            # 布局无法重建:跳过比对但留痕,不静默放行(见模块 docstring 口径段)。
            issues.append(
                _warning(
                    error_codes.QUALITY_INPUT_HASH_MISMATCH,
                    evidence={
                        "field": "layout_hash",
                        "skipped_reason": "furniture_layout_unavailable",
                        "bundle_layout_hash": expected_bundle.layout_hash,
                    },
                    message="回放上下文未带重建布局,layout_hash 对账跳过",
                )
            )
    metrics.append(
        QualityMetricV1(name="layout_reconciled", value=1.0 if layout_reconciled else 0.0)
    )
    return mismatch


def _config_reconcile(
    *,
    generation_attempt: db_models.RenderAttempt | None,
    asset: db_models.RenderAsset,
    job_config_hash: str | None,
    expected_renderer_config_hash: str | None,
    issues: list[QualityIssueV1],
) -> bool:
    """(b) renderer config hash 三方对账(含 worker 声明期望值的校验)。"""
    attempt_hash = (
        _clean(generation_attempt.renderer_config_hash)
        if generation_attempt is not None
        else None
    )
    asset_hash = _clean(asset.renderer_config_hash)
    expected_hash = _clean(expected_renderer_config_hash)

    anchor = job_config_hash
    if expected_hash is not None and job_config_hash is not None and (
        expected_hash != job_config_hash
    ):
        # 装配侧声明与冻结快照重算不符 = worker 装配 bug:快照是三方对账的
        # 唯一基准,期望值不可信时只报装配问题一条,不向 attempt/asset 级联。
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONFIG_MISMATCH,
                evidence={
                    "field": "expected_renderer_config_hash",
                    "expected_renderer_config_hash": expected_hash,
                    "job_config_snapshot_hash": job_config_hash,
                },
                message="worker 声明的 renderer config hash 与 job 冻结快照重算不符",
            )
        )
        return True
    mismatch = False
    for field, value in (
        ("attempt_renderer_config_hash", attempt_hash),
        ("asset_renderer_config_hash", asset_hash),
    ):
        if value is not None and anchor is not None and value != anchor:
            mismatch = True
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_CONFIG_MISMATCH,
                    evidence={
                        "field": field,
                        field: value,
                        "job_config_snapshot_hash": job_config_hash,
                    },
                    message=f"{field} 与 job 冻结配置快照 hash 不一致",
                )
            )
    return mismatch


def _control_maps_reconcile(
    *,
    sent_entries: list[dict[str, Any]],
    bundle: ControlBundle,
    schema_version: str | None,
    issues: list[QualityIssueV1],
) -> None:
    """(c) provenance 实发集合 vs 重建 bundle。

    v3：必须显式 ``control_maps_sent_schema_version=control-maps-sent-v3``，
    且每项含 order/map_id/role/delivery/content_hash/object_path；按
    (order, map_id, role, delivery, content_hash) 与 bundle 整体比较。
    v1：仅当 schema_version 明确为 control-maps-sent-v1 时按 role 回退。
    缺失 schema 不得猜测为旧格式。
    """
    if schema_version is None:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={"field": "schema_version", "recorded_schema_version": None},
                message="实发控制图缺少 control_maps_sent_schema_version，不得按字段缺失猜测",
            )
        )
        return
    if schema_version == CONTROL_MAPS_SENT_SCHEMA_V1:
        _control_maps_reconcile_v1(
            sent_entries=sent_entries, bundle=bundle, issues=issues
        )
        return
    if schema_version != CONTROL_MAPS_SENT_SCHEMA_V3:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={
                    "field": "schema_version",
                    "recorded_schema_version": schema_version,
                    "expected_schema_version": CONTROL_MAPS_SENT_SCHEMA_V3,
                },
                message=f"不支持的 control_maps_sent_schema_version: {schema_version}",
            )
        )
        return
    _control_maps_reconcile_v3(
        sent_entries=sent_entries, bundle=bundle, issues=issues
    )


def _is_int_order(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _v3_identity(
    entry: dict[str, Any],
) -> tuple[int, str, str, str, str] | None:
    for field in V3_REQUIRED_FIELDS:
        if field not in entry:
            return None
    if not _is_int_order(entry.get("order")):
        return None
    for field in ("map_id", "role", "delivery", "content_hash", "object_path"):
        value = entry.get(field)
        if not isinstance(value, str) or not value:
            return None
    return (
        int(entry["order"]),
        str(entry["map_id"]),
        str(entry["role"]),
        str(entry["delivery"]),
        str(entry["content_hash"]),
    )


def _control_maps_reconcile_v3(
    *,
    sent_entries: list[dict[str, Any]],
    bundle: ControlBundle,
    issues: list[QualityIssueV1],
) -> None:
    for index, entry in enumerate(sent_entries):
        missing = [field for field in V3_REQUIRED_FIELDS if field not in entry]
        if missing:
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                    evidence={
                        "field": missing[0],
                        "entry_index": index,
                        "missing_fields": missing,
                    },
                    message=f"v3 实发控制图缺少必填字段 {missing[0]}",
                )
            )
            return
        if not _is_int_order(entry.get("order")):
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                    evidence={
                        "field": "order",
                        "entry_index": index,
                        "recorded_order": entry.get("order"),
                    },
                    message="v3 实发控制图 order 必须是整数",
                )
            )
            return
        for field in ("map_id", "role", "delivery", "content_hash", "object_path"):
            value = entry.get(field)
            if not isinstance(value, str) or not value:
                issues.append(
                    _error(
                        error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                        evidence={
                            "field": field,
                            "entry_index": index,
                            "recorded": value,
                        },
                        message=f"v3 实发控制图 {field} 必须是非空字符串",
                    )
                )
                return

    recorded_identities = [_v3_identity(entry) for entry in sent_entries]
    expected_identities = [
        (index, asset.map_id, asset.role, asset.delivery, asset.content_hash)
        for index, asset in enumerate(bundle.control_maps)
    ]
    recorded_keys = sorted(str(entry["map_id"]) for entry in sent_entries)
    bundle_keys = sorted(asset.map_id for asset in bundle.control_maps)
    if recorded_keys != bundle_keys:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={
                    "field": "map_id",
                    "recorded_keys": recorded_keys,
                    "bundle_keys": bundle_keys,
                },
                message="实发控制图 map_id 集合与重建 bundle 不一致",
            )
        )
        return
    expected_orders = list(range(len(bundle.control_maps)))
    recorded_orders = [int(entry["order"]) for entry in sent_entries]
    if sorted(recorded_orders) != expected_orders or len(set(recorded_orders)) != len(
        recorded_orders
    ):
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={
                    "field": "order",
                    "recorded_orders": recorded_orders,
                    "expected_orders": expected_orders,
                },
                message="实发控制图 order 重复、缺失或不连续",
            )
        )
        return
    recorded_seq = sorted(
        (int(entry["order"]), str(entry["map_id"])) for entry in sent_entries
    )
    bundle_seq = [(index, asset.map_id) for index, asset in enumerate(bundle.control_maps)]
    if recorded_seq != bundle_seq:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={
                    "field": "order",
                    "recorded_seq": recorded_seq,
                    "bundle_seq": bundle_seq,
                },
                message="实发控制图 (order, map_id) 与 model-input bundle 顺序不一致",
            )
        )
        return
    by_map_id = {asset.map_id: asset for asset in bundle.control_maps}
    for entry in sent_entries:
        bundle_asset = by_map_id[str(entry["map_id"])]
        for field, recorded, expected in (
            ("role", str(entry["role"]), bundle_asset.role),
            ("delivery", str(entry["delivery"]), bundle_asset.delivery),
            ("content_hash", str(entry["content_hash"]), bundle_asset.content_hash),
        ):
            if recorded != expected:
                issues.append(
                    _error(
                        error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                        evidence={
                            "field": field,
                            "map_id": bundle_asset.map_id,
                            "role": str(entry["role"]),
                            f"recorded_{field}": recorded,
                            f"bundle_{field}": expected,
                        },
                        message=f"控制图 {bundle_asset.map_id} 的 {field} 留痕与 bundle 不符",
                    )
                )
                return
    if sorted(recorded_identities) != expected_identities:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={
                    "field": "identity",
                    "recorded_identities": recorded_identities,
                    "expected_identities": expected_identities,
                },
                message="实发控制图身份元组与重建 bundle 不一致",
            )
        )


def _control_maps_reconcile_v1(
    *,
    sent_entries: list[dict[str, Any]],
    bundle: ControlBundle,
    issues: list[QualityIssueV1],
) -> None:
    """旧格式：仅按 role 对账 delivery/hash，不要求 map_id/order。"""
    bundle_by_role = {asset.role: asset for asset in bundle.control_maps}
    recorded_roles = sorted(str(entry.get("role")) for entry in sent_entries)
    bundle_roles = sorted(bundle_by_role)
    if recorded_roles != bundle_roles:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                evidence={
                    "field": "map_id",
                    "recorded_keys": recorded_roles,
                    "bundle_keys": bundle_roles,
                },
                message="实发控制图 role 集合与重建 bundle 不一致",
            )
        )
        return
    for entry in sent_entries:
        role = str(entry.get("role"))
        bundle_asset = bundle_by_role.get(role)
        if bundle_asset is None:
            continue
        recorded_delivery = entry.get("delivery")
        if recorded_delivery != bundle_asset.delivery:
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                    evidence={
                        "field": "delivery",
                        "map_id": bundle_asset.map_id,
                        "role": role,
                        "recorded_delivery": str(recorded_delivery),
                        "bundle_delivery": bundle_asset.delivery,
                    },
                    message=f"控制图 {bundle_asset.map_id} 的 delivery 留痕与 bundle 不符",
                )
            )
            continue
        recorded_hash = entry.get("content_hash")
        if recorded_hash != bundle_asset.content_hash:
            issues.append(
                _error(
                    error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
                    evidence={
                        "field": "content_hash",
                        "map_id": bundle_asset.map_id,
                        "role": role,
                        "recorded_content_hash": str(recorded_hash),
                        "bundle_content_hash": bundle_asset.content_hash,
                    },
                    message=f"控制图 {bundle_asset.map_id} 的 content_hash 留痕与 bundle 不符",
                )
            )


def _control_maps_sent_schema_version(asset: db_models.RenderAsset) -> str | None:
    provenance = asset.provenance_manifest_json
    if not isinstance(provenance, dict):
        return None
    value = provenance.get(CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY)
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _reconstructed_bundle_reconcile(
    *,
    expected_bundle: ControlBundle | None,
    recorded_input_hash: str | None,
    sent_entries: list[dict[str, Any]] | None,
    issues: list[QualityIssueV1],
) -> bool:
    """(a') 记录实发 input hash vs 当前重建 bundle_hash。返回是否有错。

    基准 bundle 必须带**实发子集派生 hash**(与 pipeline attempt.input_hash
    同一推导规则):置空 bundle_hash 会让本对账与报告 input 分量双双失真——
    按装配 bug 显式 FAIL(P2-8),绝不静默回退全量包口径第二基准。
    """
    if expected_bundle is None or recorded_input_hash is None:
        return False
    if not expected_bundle.bundle_hash:
        issues.append(
            _error(
                error_codes.QUALITY_INPUT_BUNDLE_MISMATCH,
                evidence={
                    "field": "reconstructed_bundle_hash_blank",
                    "recorded_input_hash": recorded_input_hash,
                },
                message=(
                    "重建基准 bundle 的 bundle_hash 为空——实发子集口径下必须携带 "
                    "_derive_bundle_hash 派生 hash(与 pipeline input_hash 同规则),"
                    "置空属调用方装配 bug(P2-8)"
                ),
            )
        )
        return True
    if expected_bundle.bundle_hash == recorded_input_hash:
        return False
    sent_roles = (
        sorted(str(entry.get("role")) for entry in sent_entries)
        if sent_entries is not None
        else None
    )
    issues.append(
        _error(
            error_codes.QUALITY_INPUT_BUNDLE_MISMATCH,
            evidence={
                "field": "reconstructed_bundle_hash",
                "recorded_input_hash": recorded_input_hash,
                "reconstructed_input_hash": expected_bundle.bundle_hash,
                "sent_control_map_roles": sent_roles,
            },
            message="记录的实发控制输入 hash 与当前重建 bundle_hash 不一致",
        )
    )
    return True


def _size_contract_reconcile(
    *,
    preflight_replay: Q0PreflightReplayContext | None,
    expected_bundle: ControlBundle | None,
    issues: list[QualityIssueV1],
) -> bool:
    """(d') 尺寸契约回放一致性:回放 bundle 的 output_size vs 对账 bundle。返回是否一致。"""
    if (
        preflight_replay is None
        or expected_bundle is None
        or preflight_replay.bundle.output_size == expected_bundle.output_size
    ):
        return True
    issues.append(
        _error(
            error_codes.QUALITY_INPUT_HASH_MISMATCH,
            evidence={
                "field": "output_size",
                "replay_output_size": list(preflight_replay.bundle.output_size),
                "bundle_output_size": list(expected_bundle.output_size),
            },
            message="回放尺寸契约与 bundle.output_size 不一致",
        )
    )
    return False


def _preflight_replay(
    *,
    preflight_replay: Q0PreflightReplayContext | None,
    issues: list[QualityIssueV1],
    metrics: list[QualityMetricV1],
) -> None:
    """preflight 回放:调同一个 run_preflight,结论折进 metrics/issues。

    回放失败不翻转裁决(§6.1:前置失败由生产流程处理;资产已产出 + 回放
    失败 = 漂移或留痕失真,warning 留痕)。上下文缺失 → 指标记 0,不编造。
    """
    preflight_replayed = preflight_replay is not None
    preflight_ok = False
    preflight_failure_code: str | None = None
    if preflight_replay is not None:
        result = run_preflight(
            preflight_replay.spatial_model,
            preflight_replay.room_id,
            preflight_replay.room_type,
            preflight_replay.camera_xy,
            preflight_replay.bundle,
            preflight_replay.size_contract,
            preflight_replay.protocol,
            render_mode=preflight_replay.render_mode,
        )
        preflight_ok = result.ok
        preflight_failure_code = result.failure_code
        if not result.ok:
            issues.append(
                _warning(
                    error_codes.QUALITY_INPUT_PREFLIGHT_REPLAY_FAILED,
                    evidence={
                        "failure_code": str(result.failure_code),
                        # 资产已产出而回放失败 = 漂移或留痕失真;生产前置闸
                        # 语义(失败不产资产)不受 Q0 影响(§6.1)。
                        "asset_already_produced": True,
                    },
                    message=(
                        f"preflight 回放失败(资产已产出,生产前置闸已裁决): "
                        f"{result.failure_code}: {result.failure_reason}"
                    ),
                )
            )
    metrics.extend(
        [
            QualityMetricV1(
                name="preflight_replayed", value=1.0 if preflight_replayed else 0.0
            ),
            QualityMetricV1(name="preflight_ok", value=1.0 if preflight_ok else 0.0),
            QualityMetricV1(
                name="preflight_failure_code_present",
                value=1.0 if preflight_failure_code else 0.0,
            ),
        ]
    )


def _sent_control_map_entries(asset: db_models.RenderAsset) -> list[dict[str, Any]] | None:
    """从资产 provenance 取实发控制图记录;缺失/畸形 → None(按缺失处理)。"""
    provenance = asset.provenance_manifest_json
    if not isinstance(provenance, dict):
        return None
    entries = provenance.get(PROVENANCE_CONTROL_MAPS_SENT_KEY)
    if not isinstance(entries, list) or not entries:
        return None
    if not all(isinstance(entry, dict) for entry in entries):
        return None
    return list(entries)


def _missing_frozen_fields(
    *,
    generation_attempt: db_models.RenderAttempt | None,
    asset: db_models.RenderAsset,
    job_config_hash: str | None,
    scene_spec_snapshot: db_models.SceneSpecSnapshot | None,
    expected_bundle: ControlBundle | None,
    sent_entries: list[dict[str, Any]] | None,
) -> list[str]:
    """(d) 聚合缺失的冻结/留痕字段(排序后输出,保证 canonical 文档确定)。"""
    missing: list[str] = []
    if generation_attempt is None:
        missing.append("generation_attempt")
    else:
        if _clean(generation_attempt.input_hash) is None:
            missing.append("attempt.input_hash")
        if _clean(generation_attempt.renderer_config_hash) is None:
            missing.append("attempt.renderer_config_hash")
    if _clean(asset.render_input_hash) is None:
        missing.append("asset.render_input_hash")
    if _clean(asset.renderer_config_hash) is None:
        missing.append("asset.renderer_config_hash")
    if _clean(asset.content_hash) is None:
        missing.append("asset.content_hash")
    if job_config_hash is None:
        missing.append("job.renderer_config_snapshot_json")
    if scene_spec_snapshot is None:
        missing.append("scene_spec_snapshot")
    if expected_bundle is None:
        missing.append("expected_bundle")
    if sent_entries is None:
        missing.append(f"asset.provenance_manifest_json.{PROVENANCE_CONTROL_MAPS_SENT_KEY}")
    return sorted(missing)
