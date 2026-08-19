"""Q0 输入一致性对账报告测试(阶段 B1 / Task B1.3,设计 §6.1/§5.2/§5.3)。

钉住的契约:

- 全量一致夹具 → decision=PASS 且无 error 级 issue;同一输入两次构建
  report_hash 恒同(§2.1 稳定性断言);
- 六类对账各配一条稳定 issue code:跨记录 hash 不一致
  (quality_input_hash_mismatch / quality_input_bundle_mismatch /
  quality_input_config_mismatch / quality_input_control_map_mismatch)、
  缺失冻结数据(quality_input_provenance_missing)、留痕 schema/version 漂移
  (quality_input_schema_version_drift);任一 error issue → 报告 FAIL;
- 篡改任一输入 hash(或重建场景任一输入)→ report_hash 必变(§5.2);
- layout_hash 对账走真实 ``FurnitureLayout.to_dict()`` 口径(与 pipeline
  留痕同路径):一致夹具 PASS,篡改布局 FAIL,布局缺失跳过并留痕;
- preflight 回放复用同一个 ``run_preflight`` 公共函数(monkeypatch 间谍证明
  调用、失败短路钉住顺序语义),其结论只进 metrics/issues:资产已产出时
  preflight 失败不翻转 Q0 裁决(生产前置闸已处理,§6.1);
- 纯函数边界:构建过程不发生任何 session add/commit/flush、ORM 属性保持
  无脏、不触供应商——只读 ORM 属性(§2.2「规则只返回结构化报告,不直接
  修改 ORM 状态」);
- 与 B1.2 集成:报告经 QualityReportService.save_report 落库,重读重建后
  report_hash 不变(round-trip)。
"""

import hashlib
import inspect
from dataclasses import replace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

import app.domains.rendering.quality_rules.q0_input as q0_module
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.identity.models import Tenant
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import (
    QUALITY_CONFIG_V1,
    RENDER_CONFIG_SNAPSHOT_V1,
)
from app.domains.rendering.control_bundle import (
    CONTROL_RENDERER_VERSION_V6,
    SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS,
    ControlBundle,
    _derive_bundle_hash,
    build_control_bundle,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    FurnitureLayout,
    layout_structure_hash,
)
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.quality_report import (
    DECISION_FAIL,
    DECISION_PASS,
    INPUT_HASH_FIELDS,
    MODE_SHADOW,
    POLICY_VERSION_Q0_Q2_SHADOW_V1,
    QUALITY_REPORT_SCHEMA_VERSION,
    REPORT_TYPE_DETERMINISTIC,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    canonical_json_sha256,
    compute_report_hash,
    derive_quality_input_hash,
)
from app.domains.rendering.quality_rules.q0_input import (
    Q0PreflightReplayContext,
    evaluate_q0_input_consistency,
)
from app.domains.rendering.quality_service import (
    QualityReportService,
    report_from_row,
)
from app.domains.rendering.size_contract import SizeContract

CAMERA_XY: CameraXY = ((600.0, 600.0), (3000.0, 2400.0))
PREFLIGHT_PROTOCOL = "ali_multimodal"
SCENE_SPEC_HASH = hashlib.sha256(b"scene-spec-fixture").hexdigest()
ASSET_CONTENT_HASH = hashlib.sha256(b"render-output-png").hexdigest()


def _camera_hash(camera_xy: CameraXY | None) -> str:
    """与 pipeline._camera_hash 同规则(取整后序列化,sha256 前 16 位)。

    测试侧独立实现一份,钉住"留痕口径即 bundle.camera_hash"这一契约——
    若 pipeline 口径漂移,一致性夹具会立刻破(hash 对账失败)。
    """
    if camera_xy is None:
        canonical = "none"
    else:
        (eye_x, eye_y), (target_x, target_y) = camera_xy
        canonical = repr((round(eye_x), round(eye_y), round(target_x), round(target_y)))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]


def _spatial_model() -> SpatialModel:
    """两房间空间模型(与 A4/A6/A10 各测试文件 fixture 同源)。"""
    living = RoomGeometry(
        id="room-living",
        name="客厅",
        room_type="living_room",
        area=15.12,
        polygon=_rect(0.0, 0.0, 4200.0, 3600.0),
    )
    bedroom = RoomGeometry(
        id="room-bedroom",
        name="卧室",
        room_type="bedroom",
        area=10.8,
        polygon=_rect(4200.0, 0.0, 7800.0, 3000.0),
    )
    return SpatialModel(rooms=[living, bedroom], walls=[], openings=[], structural_elements=[])


def _size_contract() -> SizeContract:
    return SizeContract(
        logical_viewport=(128, 128),
        provider_input=(128, 128),
        requested_output=(1024, 1024),
        resize_policy_version="resize-policy-v1",
    )


def _layout() -> FurnitureLayout:
    """生产同形的布局对象:一件家具,房间局部坐标(与 pipeline 留痕同型)。

    pipeline 的 layout_hash = layout_structure_hash(layout.to_dict());本
    fixture 的布局对象直接喂同一路径,钉住「Q0 重算 == 生产留痕」。
    """
    return FurnitureLayout(
        room_id="room-living",
        items=[
            FurnitureItem(
                slot_id="room-living:storage:0",
                name="高柜",
                role="storage",
                x_mm=1600.0,
                y_mm=2400.0,
                width_mm=1600,
                depth_mm=600,
                height_mm=2200,
                orientation_deg=0.0,
            )
        ],
        structure_hash="struct-q0",
        origin_world_x=0.0,
        origin_world_y=0.0,
        layout_revision=1,
    )


def _layout_hash() -> str:
    """生产口径:layout_structure_hash(layout.to_dict())(pipeline.py 同路径)。"""
    return layout_structure_hash(_layout().to_dict())


def _quality_snapshot() -> dict[str, object]:
    """与 config_freeze.build_quality_config_snapshot 同形的冻结质量快照。"""
    return {
        "config_version": QUALITY_CONFIG_V1,
        "blank_min_variance": 16.0,
        "blank_max_single_color_ratio": 0.92,
        "min_width": 256,
        "min_height": 256,
        "require_public_url": True,
    }


def _renderer_config_snapshot() -> dict[str, object]:
    """与 config_freeze.build_renderer_config_snapshot 同形的 job 冻结快照。"""
    return {
        "version": RENDER_CONFIG_SNAPSHOT_V1,
        "control_map_style": "solid",
        "furniture_control_style": "semantic_footprint_v1",
        "render_mode": "edit",
        "model": {
            "config_id": "aimodel-1",
            "protocol": PREFLIGHT_PROTOCOL,
            "model": "wan2.7-image-pro",
            "params": {"image_size": "1024x1024"},
            "unit_price": None,
        },
        "quality": _quality_snapshot(),
        "size_contract": _size_contract().to_dict(),
    }


def _expected_quality_config_hash() -> str:
    """§5.3:quality_config_hash = 冻结质量快照的 canonical JSON SHA-256
    (全链共享 helper,UTF-8 原文语义,B1.6 收敛)。"""
    return canonical_json_sha256(_quality_snapshot())


def _expected_config_snapshot_hash() -> str:
    return canonical_json_sha256(_renderer_config_snapshot())


def _build_bundle(**overrides: object) -> ControlBundle:
    kwargs: dict[str, object] = {
        "spatial_model": _spatial_model(),
        "room_type": "living_room",
        "size_contract": _size_contract(),
        "room_id": "room-living",
        "camera_xy": CAMERA_XY,
        "camera_eye_height_m": 1.6,
        "camera_target_height_m": 1.0,
        "camera_fov_horizontal_deg": 65.0,
        "scene_spec_hash": SCENE_SPEC_HASH,
        "camera_hash": _camera_hash(CAMERA_XY),
        "layout_hash": _layout_hash(),
        "control_renderer_version": CONTROL_RENDERER_VERSION_V6,
    }
    kwargs.update(overrides)
    return build_control_bundle(**kwargs)  # type: ignore[arg-type]


def _v3_provenance(
    bundle: ControlBundle,
    *,
    roles: tuple[str, ...] | None = None,
) -> dict[str, object]:
    assets = [
        asset
        for asset in bundle.control_maps
        if roles is None or asset.role in roles
    ]
    return {
        "control_maps_sent_schema_version": "control-maps-sent-v3",
        "control_maps_sent": [
            {
                "order": index,
                "map_id": asset.map_id,
                "role": asset.role,
                "delivery": asset.delivery,
                "content_hash": asset.content_hash,
                "object_path": f"maps/{asset.map_id}.png",
            }
            for index, asset in enumerate(assets)
        ],
    }


# ---------------------------------------------------------------------------
# ORM 夹具:最小父链 user → job → scene → asset/attempt(全量留痕的一致态)
# ---------------------------------------------------------------------------


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    event.listens_for(engine, "connect")(
        lambda dbapi_conn, _: dbapi_conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def _seed_render_graph(
    db_session: Session,
    *,
    bundle: ControlBundle,
    sent_roles: tuple[str, ...] = ("whitebox", "semantic"),
    provenance: dict[str, object] | None = None,
    scene_spec_snapshot_id: str | None = "spec-snap-1",
    scene_spec_snapshot_hash: str | None = SCENE_SPEC_HASH,
    attempt_status: str = "SUCCEEDED",
    claim_token: str | None = None,
    asset_status: str = "selected",
    renderer_config_snapshot: dict[str, object] | None = None,
) -> dict[str, object]:
    """种出一条与 ``bundle`` 完全一致的生产留痕链,返回各 ORM 对象。

    留痕口径与 pipeline 一致(实发口径):attempt.input_hash =
    实发图子集的 _derive_bundle_hash;attempt.control_image_hash =
    whitebox content_hash;asset.render_input_hash/renderer_config_hash/
    provenance_manifest_json 模拟 pipeline 尚未补齐的对账列(见 q0_input
    模块 docstring 的缺口记录)——缺省按"已补齐"种值,传 None/{} 即构造
    缺失冻结数据场景。
    """
    if provenance is None:
        sent_assets = [
            asset for asset in bundle.control_maps if asset.role in sent_roles
        ]
        provenance = {
            "generator": "q0-test-fixture",
            "control_maps_sent_schema_version": "control-maps-sent-v3",
            "control_maps_sent": [
                {
                    "order": index,
                    "map_id": asset.map_id,
                    "role": asset.role,
                    "delivery": asset.delivery,
                    "content_hash": asset.content_hash,
                    "object_path": f"maps/{asset.map_id}.png",
                }
                for index, asset in enumerate(sent_assets)
            ],
        }
    snapshot = (
        renderer_config_snapshot
        if renderer_config_snapshot is not None
        else _renderer_config_snapshot()
    )
    config_hash = canonical_json_sha256(snapshot)
    sent_assets = tuple(
        asset for asset in bundle.control_maps if asset.role in sent_roles
    ) or bundle.control_maps[:1]
    input_hash = _derive_bundle_hash(
        scene_spec_hash=bundle.scene_spec_hash,
        camera_hash=bundle.camera_hash,
        layout_hash=bundle.layout_hash,
        output_size=bundle.output_size,
        control_maps=sent_assets,
    )

    if db_session.get(Tenant, DEFAULT_TENANT_ID) is None:
        db_session.add(
            Tenant(
                id=DEFAULT_TENANT_ID,
                code=DEFAULT_TENANT_ID,
                name="Quality Q0 test tenant",
            )
        )
    user = db_models.User(id="user-q0", openid="openid-q0")
    style = db_models.StyleTemplate(
        id="style-q0",
        code="modern_minimal",
        name="现代简约",
        description="d",
        enabled=True,
        prompt_config={},
    )
    # SceneSpecSnapshot.structure_snapshot_id 有 FK,补最小 floor_plan → structure 父链
    floor_plan = db_models.FloorPlanSnapshot(
        id="fp-q0",
        source_plan_id="plan-q0",
        city="上海",
        community_name="测试小区",
        name="测试户型",
        area_square_meters=89.0,
        room_summary="2室1厅",
    )
    structure = db_models.StructureSnapshot(
        id="struct-q0",
        floor_plan_snapshot_id=floor_plan.id,
        rooms=[],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    job = db_models.RenderJob(
        id="job-q0-1",
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user.id,
        style_template_id=style.id,
        renderer_config_snapshot_json=snapshot,
    )
    scene = db_models.RenderScene(
        id="scene-q0-1",
        render_job_id=job.id,
        room_type="living_room",
        structure_room_id="room-living",
        status="SUCCEEDED",
        claim_token=claim_token,
        scene_spec_snapshot_id=scene_spec_snapshot_id,
    )
    spec_row = None
    if scene_spec_snapshot_id is not None and scene_spec_snapshot_hash is not None:
        spec_row = db_models.SceneSpecSnapshot(
            id=scene_spec_snapshot_id,
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id="struct-q0",
            target_room_id="room-living",
            schema_version=1,
            canonical_rules_version="rules-v1",
            content_hash=scene_spec_snapshot_hash,
            canonical_json="{}",
            revision=1,
        )
    asset = db_models.RenderAsset(
        id="asset-q0-1",
        render_scene_id=scene.id,
        image_url="https://assets.test/q0.png",
        width=1024,
        height=1024,
        status=asset_status,
        content_hash=ASSET_CONTENT_HASH,
        render_input_hash=input_hash,
        renderer_config_hash=config_hash,
        provenance_manifest_json=provenance,
    )
    attempt = db_models.RenderAttempt(
        id="attempt-q0-1",
        render_scene_id=scene.id,
        attempt_type="generation",
        attempt_no=1,
        status=attempt_status,
        control_image_hash=bundle.control_maps[0].content_hash,
        input_hash=input_hash,
        renderer_config_hash=config_hash,
        asset_id=asset.id,
    )
    scene.selected_asset_id = asset.id
    rows = [
        row
        for row in (user, style, floor_plan, structure, job, spec_row, scene, asset, attempt)
        if row
    ]
    db_session.add_all(rows)
    db_session.commit()
    return {
        "user": user,
        "job": job,
        "scene": scene,
        "asset": asset,
        "attempt": attempt,
        "spec_row": spec_row,
        "input_hash": input_hash,
        "config_hash": config_hash,
    }


def _sent_subset_bundle(bundle: ControlBundle) -> ControlBundle:
    """实发子集口径的 bundle(P2-8 冻结约定):裁 whitebox 首图 +
    **实发子集派生 hash**(与 pipeline input_hash 同一推导规则)。

    与 worker/pipeline 的单图降级裁剪同形,但 bundle_hash 绝不置空——
    置空的 bundle_hash 会让它流进报告 input 分量与对账基准(P2-8 的
    bug 向量)。
    """
    return replace(
        bundle,
        control_maps=bundle.control_maps[:1],
        bundle_hash=_derive_bundle_hash(
            scene_spec_hash=bundle.scene_spec_hash,
            camera_hash=bundle.camera_hash,
            layout_hash=bundle.layout_hash,
            output_size=bundle.output_size,
            control_maps=bundle.control_maps[:1],
        ),
    )


def _replay_context(bundle: ControlBundle, **overrides: object) -> Q0PreflightReplayContext:
    kwargs: dict[str, object] = {
        "spatial_model": _spatial_model(),
        "room_id": "room-living",
        "room_type": "living_room",
        "camera_xy": CAMERA_XY,
        "bundle": bundle,
        "size_contract": _size_contract(),
        "protocol": PREFLIGHT_PROTOCOL,
        "furniture_layout": _layout(),
    }
    kwargs.update(overrides)
    return Q0PreflightReplayContext(**kwargs)  # type: ignore[arg-type]


def _evaluate(
    graph: dict[str, object],
    *,
    bundle: ControlBundle | None = None,
    replay: object = "default",
):
    effective_bundle = bundle if bundle is not None else _build_bundle()
    if replay == "default":
        replay = _replay_context(effective_bundle)
    return evaluate_q0_input_consistency(
        scene=graph["scene"],
        asset=graph["asset"],
        generation_attempt=graph["attempt"],
        render_job=graph["job"],
        scene_spec_snapshot=graph["spec_row"],
        expected_bundle=effective_bundle,
        expected_renderer_config_hash=graph["config_hash"],
        preflight_replay=replay,
    )


def _issue_codes(report) -> list[str]:
    return [issue.code for issue in report.issues]


def _issue(report, code: str):
    matches = [issue for issue in report.issues if issue.code == code]
    assert len(matches) == 1, f"expected exactly one {code}, got {_issue_codes(report)}"
    return matches[0]


def _metric(report, name: str):
    matches = [metric for metric in report.metrics if metric.name == name]
    assert len(matches) == 1, f"expected metric {name}"
    return matches[0]


# ---------------------------------------------------------------------------
# 全量一致 → PASS;report 常量与 input 六 hash;确定性
# ---------------------------------------------------------------------------


class TestConsistentReportPasses:
    def test_pass_decision_and_report_shape(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_PASS
        assert report.schema_version == QUALITY_REPORT_SCHEMA_VERSION
        assert report.policy_version == POLICY_VERSION_Q0_Q2_SHADOW_V1
        assert report.report_type == REPORT_TYPE_DETERMINISTIC
        assert report.mode == MODE_SHADOW
        assert report.rule_versions == {"q0_reconciliation": "q0-reconciliation-v1"}
        assert not [
            issue for issue in report.issues if issue.severity == SEVERITY_ERROR
        ], f"PASS 报告不得携带 error issue: {_issue_codes(report)}"

    def test_input_hashes_block(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate(graph, bundle=bundle)

        assert set(report.input_hashes) == set(INPUT_HASH_FIELDS)
        assert report.input_hashes == {
            "scene_spec_hash": SCENE_SPEC_HASH,
            "camera_hash": bundle.camera_hash,
            "layout_hash": bundle.layout_hash,
            "control_bundle_hash": bundle.bundle_hash,
            "asset_content_hash": ASSET_CONTENT_HASH,
            "quality_config_hash": _expected_quality_config_hash(),
        }

    def test_preflight_metrics_recorded(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate(graph, bundle=bundle)

        assert _metric(report, "preflight_ok").value == 1.0
        assert _metric(report, "preflight_replayed").value == 1.0
        assert _metric(report, "preflight_failure_code_present").value == 0.0
        # 尺寸契约回放一致性(§6.1 对账项:尺寸契约)
        assert _metric(report, "size_contract_match").value == 1.0
        assert _metric(report, "renderer_config_match").value == 1.0
        assert _metric(report, "input_hash_match").value == 1.0
        assert _metric(report, "bundle_hash_match").value == 1.0

    def test_determinism_same_inputs_same_hash(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        first = _evaluate(graph, bundle=bundle)
        second = _evaluate(graph, bundle=bundle)

        assert compute_report_hash(first) == compute_report_hash(second)


class TestReportHashSensitivity:
    """§5.2:任一输入 hash 变化 → report_hash 必变(逐个字段翻转)。"""

    @pytest.mark.parametrize("field", sorted(INPUT_HASH_FIELDS))
    def test_flipping_any_input_hash_changes_report_hash(
        self, db_session: Session, field: str
    ) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        baseline = _evaluate(graph, bundle=bundle)

        tampered_inputs = dict(baseline.input_hashes)
        tampered_inputs[field] = "ff" * 32
        tampered = replace(baseline, input_hashes=tampered_inputs)

        assert compute_report_hash(tampered) != compute_report_hash(baseline)

    @pytest.mark.parametrize(
        ("field", "replacement"),
        [
            ("scene_spec_hash", hashlib.sha256(b"scene-spec-v2").hexdigest()),
            ("camera_hash", _camera_hash(((900.0, 900.0), (3600.0, 2800.0)))),
            ("layout_hash", layout_structure_hash({"tampered": True})),
        ],
        ids=["scene_spec_hash", "camera_hash", "layout_hash"],
    )
    def test_rebuilt_bundle_drift_changes_report_hash(
        self, db_session: Session, field: str, replacement: str
    ) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        baseline = _evaluate(graph, bundle=bundle)

        drifted = _evaluate(graph, bundle=_build_bundle(**{field: replacement}))

        assert compute_report_hash(drifted) != compute_report_hash(baseline)


# ---------------------------------------------------------------------------
# (a) 跨记录 input hash 三方对账:attempt vs asset vs 重建 bundle
# ---------------------------------------------------------------------------


class TestInputHashReconciliation:
    def test_attempt_input_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["attempt"].input_hash = "00" * 32

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.severity == SEVERITY_ERROR
        assert issue.decision == DECISION_FAIL
        assert issue.evidence["attempt_input_hash"] == "00" * 32
        assert issue.evidence["expected_input_hash"] == graph["input_hash"]

    def test_asset_render_input_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["asset"].render_input_hash = "11" * 32

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["asset_render_input_hash"] == "11" * 32

    def test_reconstructed_bundle_mismatch_with_recorded_sent_set(
        self, db_session: Session
    ) -> None:
        """记录实发(双图)与当前重建(单图降级)不符 → bundle 对账失败。

        B1.6 钉死的对账基准:实发口径的重建 bundle(回放上下文的
        ``bundle`` 字段)——留痕按实发图集合推导,与**全量** bundle 比较
        是设计内恒误报。本用例构造:留痕与 provenance 声明双图实发,
        回放只重建出 whitebox 单图(降级)——实发集合漂移,对账必须 FAIL。
        """
        full_bundle = _build_bundle()
        sent_bundle = _sent_subset_bundle(full_bundle)
        graph = _seed_render_graph(
            db_session, bundle=full_bundle, sent_roles=("whitebox", "semantic")
        )

        report = _evaluate(
            graph,
            bundle=sent_bundle,
            replay=_replay_context(sent_bundle, protocol="liblib_ultra"),
        )

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_BUNDLE_MISMATCH)
        assert issue.evidence["recorded_input_hash"] == graph["input_hash"]
        assert issue.evidence["reconstructed_input_hash"] == sent_bundle.bundle_hash
        assert issue.evidence["sent_control_map_roles"] == ["semantic", "whitebox"]

    def test_single_image_delivery_consistent(self, db_session: Session) -> None:
        """对照组:单图降级链路(留痕与重建同按 whitebox 子集)→ PASS。"""
        full_bundle = _build_bundle()
        sent_bundle = _sent_subset_bundle(full_bundle)
        graph = _seed_render_graph(
            db_session, bundle=full_bundle, sent_roles=("whitebox",)
        )

        report = _evaluate(
            graph,
            bundle=sent_bundle,
            replay=_replay_context(sent_bundle, protocol="liblib_ultra"),
        )

        assert report.decision == DECISION_PASS
        assert report.input_hashes["control_bundle_hash"] == sent_bundle.bundle_hash

    def test_single_image_tampered_input_hash_fails(self, db_session: Session) -> None:
        """P2-8 反向钉住:单图链路实发口径对齐后,篡改留痕仍 FAIL。

        篡改 attempt.input_hash(≠ 实发子集重建 hash)→
        quality_input_bundle_mismatch;对齐的是基准口径,漂移检测不削弱。
        """
        full_bundle = _build_bundle()
        sent_bundle = _sent_subset_bundle(full_bundle)
        graph = _seed_render_graph(
            db_session, bundle=full_bundle, sent_roles=("whitebox",)
        )
        graph["attempt"].input_hash = "66" * 32
        graph["asset"].render_input_hash = "66" * 32

        report = _evaluate(
            graph,
            bundle=sent_bundle,
            replay=_replay_context(sent_bundle, protocol="liblib_ultra"),
        )

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_BUNDLE_MISMATCH)
        assert issue.evidence["recorded_input_hash"] == "66" * 32
        assert issue.evidence["reconstructed_input_hash"] == sent_bundle.bundle_hash
        assert issue.evidence["sent_control_map_roles"] == ["whitebox"]

    def test_single_image_blank_subset_hash_is_call_site_bug(
        self, db_session: Session
    ) -> None:
        """P2-8 装配闸:裁剪 bundle 带置空 bundle_hash → 显式 FAIL(不回退全量包)。

        空 bundle_hash 会同时污染(a') 对账基准与报告 control_bundle_hash
        input 分量——装配侧(P2-8 前 worker 的裁剪写法)必须显式爆炸,
        绝不静默回退到全量 bundle_hash 第二口径。
        """
        full_bundle = _build_bundle()
        blanked_bundle = replace(
            full_bundle,
            control_maps=full_bundle.control_maps[:1],
            bundle_hash="",
        )
        graph = _seed_render_graph(
            db_session, bundle=full_bundle, sent_roles=("whitebox",)
        )

        report = _evaluate(
            graph,
            bundle=blanked_bundle,
            replay=_replay_context(blanked_bundle, protocol="liblib_ultra"),
        )

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_BUNDLE_MISMATCH)
        assert issue.evidence["field"] == "reconstructed_bundle_hash_blank"


# ---------------------------------------------------------------------------
# (b) renderer config hash 三方对账:attempt vs asset vs job 冻结快照
# ---------------------------------------------------------------------------


class TestRendererConfigReconciliation:
    def test_attempt_config_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["attempt"].renderer_config_hash = "22" * 32

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONFIG_MISMATCH)
        assert issue.evidence["attempt_renderer_config_hash"] == "22" * 32
        assert issue.evidence["job_config_snapshot_hash"] == _expected_config_snapshot_hash()

    def test_asset_config_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["asset"].renderer_config_hash = "33" * 32

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        _issue(report, error_codes.QUALITY_INPUT_CONFIG_MISMATCH)

    def test_expected_hash_mismatch_flags_call_site_bug(
        self, db_session: Session
    ) -> None:
        """worker 声明的期望 hash 与 job 快照重算不符 = 装配 bug,Q0 显式 FAIL。"""
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate(graph, bundle=bundle)

        tampered = evaluate_q0_input_consistency(
            scene=graph["scene"],
            asset=graph["asset"],
            generation_attempt=graph["attempt"],
            render_job=graph["job"],
            scene_spec_snapshot=graph["spec_row"],
            expected_bundle=bundle,
            expected_renderer_config_hash="44" * 32,
            preflight_replay=_replay_context(bundle),
        )

        assert report.decision == DECISION_PASS
        assert tampered.decision == DECISION_FAIL
        _issue(tampered, error_codes.QUALITY_INPUT_CONFIG_MISMATCH)


# ---------------------------------------------------------------------------
# (c) 控制图 role/delivery/content_hash 对账(provenance 实发集合 vs bundle)
# ---------------------------------------------------------------------------


class TestControlMapReconciliation:
    def test_missing_schema_version_fails(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        provenance.pop("control_maps_sent_schema_version")
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "schema_version"

    def test_v3_missing_order_fails(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        for entry in provenance["control_maps_sent"]:
            entry.pop("order")
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "order"

    def test_v3_wrong_order_type_fails(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        for entry in provenance["control_maps_sent"]:
            entry["order"] = str(entry["order"])
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "order"

    def test_role_drift_with_matching_map_id_fails(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        provenance["control_maps_sent"][0]["role"] = "depth"
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "role"
        assert issue.evidence["map_id"] == bundle.control_maps[0].map_id

    def test_explicit_v1_schema_still_reconciles_by_role(
        self, db_session: Session
    ) -> None:
        bundle = _build_bundle()
        provenance = {
            "control_maps_sent_schema_version": "control-maps-sent-v1",
            "control_maps_sent": [
                {
                    "role": asset.role,
                    "delivery": asset.delivery,
                    "content_hash": asset.content_hash,
                }
                for asset in bundle.control_maps
            ],
        }
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)
        report = _evaluate(graph, bundle=bundle)
        assert error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH not in _issue_codes(report)

    def test_role_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        provenance["control_maps_sent"][0]["map_id"] = "depth"
        provenance["control_maps_sent"][0]["role"] = "depth"
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "map_id"

    def test_delivery_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        provenance["control_maps_sent"][0]["delivery"] = "archive_only"
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "delivery"
        assert issue.evidence["role"] == "whitebox"

    def test_content_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        provenance = _v3_provenance(bundle)
        provenance["control_maps_sent"][0]["content_hash"] = "55" * 32
        graph = _seed_render_graph(db_session, bundle=bundle, provenance=provenance)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "content_hash"
        assert issue.evidence["role"] == "whitebox"

    def test_same_role_multiple_appearance_refs_reconciled_by_map_id(
        self, db_session: Session
    ) -> None:
        """P1：两张 appearance_ref 同 role，按 map_id 对账不折叠（缺一不可）。"""
        import hashlib as _hl

        from app.domains.rendering.control_bundle import AppearanceRefInput
        from tests.domains.rendering.test_appearance_ref import _webp_bytes

        def _ref(slot: str, name: str, seed: int) -> AppearanceRefInput:
            data = _webp_bytes((seed, seed, seed))
            return AppearanceRefInput(
                png_bytes=data,
                content_hash=_hl.sha256(data).hexdigest(),
                width=64,
                height=64,
                object_path=f"assets/{slot}.webp",
                slot_id=slot,
                furniture_name=name,
            )

        bundle = _build_bundle(
            appearance_primary=(_ref("s1", "沙发", 1), _ref("s2", "茶几", 2)),
        )
        appearance = [a for a in bundle.control_maps if a.role == "appearance_ref"]
        assert len(appearance) == 2  # 两张同 role，map_id 不同

        # 完整留痕（按 map_id + order）→ PASS 控制图对账
        graph = _seed_render_graph(
            db_session, bundle=bundle, provenance=_v3_provenance(bundle)
        )
        report = _evaluate(graph, bundle=bundle)
        assert error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH not in _issue_codes(report)

    def test_same_role_collapsed_provenance_detected(
        self, db_session: Session
    ) -> None:
        """P1：留痕只报一张 appearance_ref（被折叠）→ 集合不一致 FAIL。"""
        import hashlib as _hl

        from app.domains.rendering.control_bundle import AppearanceRefInput
        from tests.domains.rendering.test_appearance_ref import _webp_bytes

        def _ref(slot: str, name: str, seed: int) -> AppearanceRefInput:
            data = _webp_bytes((seed, seed, seed))
            return AppearanceRefInput(
                png_bytes=data,
                content_hash=_hl.sha256(data).hexdigest(),
                width=64,
                height=64,
                object_path=f"assets/{slot}.webp",
                slot_id=slot,
                furniture_name=name,
            )

        bundle = _build_bundle(
            appearance_primary=(_ref("s1", "沙发", 1), _ref("s2", "茶几", 2)),
        )
        # 留痕只报第一张 appearance_ref（折叠），其余图正常
        entries = [
            {
                "order": i,
                "map_id": a.map_id,
                "role": a.role,
                "delivery": a.delivery,
                "content_hash": a.content_hash,
                "object_path": f"maps/{a.map_id}.png",
            }
            for i, a in enumerate(bundle.control_maps)
            if not (a.role == "appearance_ref" and "s2" in a.map_id)
        ]
        graph = _seed_render_graph(
            db_session,
            bundle=bundle,
            provenance={
                "control_maps_sent_schema_version": "control-maps-sent-v3",
                "control_maps_sent": entries,
            },
        )
        report = _evaluate(graph, bundle=bundle)
        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "map_id"

    def test_swapped_appearance_ref_order_fails(
        self, db_session: Session
    ) -> None:
        """交换两张 appearance_ref 的 order 仍集合相同，但图序错位 → FAIL。"""
        import hashlib as _hl

        from app.domains.rendering.control_bundle import AppearanceRefInput
        from tests.domains.rendering.test_appearance_ref import _webp_bytes

        def _ref(slot: str, name: str, seed: int) -> AppearanceRefInput:
            data = _webp_bytes((seed, seed, seed))
            return AppearanceRefInput(
                png_bytes=data,
                content_hash=_hl.sha256(data).hexdigest(),
                width=64,
                height=64,
                object_path=f"assets/{slot}.webp",
                slot_id=slot,
                furniture_name=name,
            )

        bundle = _build_bundle(
            appearance_primary=(_ref("s1", "沙发", 1), _ref("s2", "茶几", 2)),
        )
        appearance = [a for a in bundle.control_maps if a.role == "appearance_ref"]
        assert len(appearance) == 2
        entries = []
        for index, asset in enumerate(bundle.control_maps):
            order = index
            if asset.map_id == appearance[0].map_id:
                order = bundle.control_maps.index(appearance[1])
            elif asset.map_id == appearance[1].map_id:
                order = bundle.control_maps.index(appearance[0])
            entries.append(
                {
                    "order": order,
                    "map_id": asset.map_id,
                    "role": asset.role,
                    "delivery": asset.delivery,
                    "content_hash": asset.content_hash,
                    "object_path": f"maps/{asset.map_id}.png",
                }
            )
        graph = _seed_render_graph(
            db_session,
            bundle=bundle,
            provenance={
                "control_maps_sent_schema_version": "control-maps-sent-v3",
                "control_maps_sent": entries,
            },
        )
        report = _evaluate(graph, bundle=bundle)
        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH)
        assert issue.evidence["field"] == "order"


# ---------------------------------------------------------------------------
# (d) SceneSpec/相机/布局 hash 一致性:冻结输入 vs bundle 声明
# ---------------------------------------------------------------------------


class TestFrozenInputHashConsistency:
    def test_full_r3_camera_hash_is_replayed_without_legacy_rehash(
        self,
        db_session: Session,
    ) -> None:
        camera_hash = hashlib.sha256(b"camera-viewport-v2").hexdigest()
        bundle = _build_bundle(camera_hash=camera_hash)
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate(
            graph,
            bundle=bundle,
            replay=_replay_context(bundle, camera_hash=camera_hash),
        )

        assert report.decision == DECISION_PASS
        assert report.input_hashes["camera_hash"] == camera_hash

    def test_scene_spec_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(
            db_session,
            bundle=bundle,
            scene_spec_snapshot_hash=hashlib.sha256(b"other-spec").hexdigest(),
        )

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "scene_spec_hash"
        assert issue.evidence["snapshot_content_hash"] != bundle.scene_spec_hash

    def test_camera_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        drifted_bundle = _build_bundle(camera_hash=_camera_hash(None))

        report = _evaluate(graph, bundle=drifted_bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "camera_hash"
        assert issue.evidence["replay_camera_hash"] == _camera_hash(CAMERA_XY)
        assert issue.evidence["bundle_camera_hash"] == drifted_bundle.camera_hash

    def test_layout_hash_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        drifted_bundle = _build_bundle(
            layout_hash=layout_structure_hash({"tampered": True})
        )

        report = _evaluate(graph, bundle=drifted_bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "layout_hash"

    def test_layout_reconciliation_uses_real_furniture_layout_dict(
        self, db_session: Session
    ) -> None:
        """layout_hash 对账钉住生产口径:layout_structure_hash(layout.to_dict())。

        与 pipeline 留痕同路径(非镜像 payload):一致 → PASS;篡改布局内容
        (同 room、家具挪位)→ 重算 hash 变 → FAIL 且 evidence 携带双方 hash;
        回放上下文不带布局 → 跳过比对、warning 留痕、不翻转裁决。
        """
        # 一致:bundle.layout_hash 由同一 FurnitureLayout.to_dict() 推出
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        report = _evaluate(graph, bundle=bundle)
        assert report.decision == DECISION_PASS
        assert _metric(report, "layout_reconciled").value == 1.0

        # 篡改:同房间布局家具挪位 → to_dict() 变化 → hash 变 → FAIL
        moved_layout = FurnitureLayout(
            room_id="room-living",
            items=[
                FurnitureItem(
                    slot_id="room-living:storage:0",
                    name="高柜",
                    role="storage",
                    x_mm=2200.0,  # 挪位
                    y_mm=2400.0,
                    width_mm=1600,
                    depth_mm=600,
                    height_mm=2200,
                    orientation_deg=0.0,
                )
            ],
            structure_hash="struct-q0",
            origin_world_x=0.0,
            origin_world_y=0.0,
            layout_revision=1,
        )
        tampered = _evaluate(
            graph,
            bundle=bundle,
            replay=_replay_context(bundle, furniture_layout=moved_layout),
        )
        assert tampered.decision == DECISION_FAIL
        issue = _issue(tampered, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "layout_hash"
        assert issue.evidence["recomputed_layout_hash"] == layout_structure_hash(
            moved_layout.to_dict()
        )
        assert issue.evidence["bundle_layout_hash"] == bundle.layout_hash

        # 缺失:回放上下文不带布局 → 跳过比对,warning 留痕,不翻转裁决
        skipped = _evaluate(
            graph,
            bundle=bundle,
            replay=_replay_context(bundle, furniture_layout=None),
        )
        assert skipped.decision == DECISION_PASS
        assert _metric(skipped, "layout_reconciled").value == 0.0
        skip_issue = _issue(skipped, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert skip_issue.severity == SEVERITY_WARNING
        assert skip_issue.decision == DECISION_PASS
        assert skip_issue.evidence["skipped_reason"] == "furniture_layout_unavailable"


# ---------------------------------------------------------------------------
# (e) 资产 ↔ attempt ↔ scene 链路对账(只读断言,不改状态)
# ---------------------------------------------------------------------------


class TestLinkageReconciliation:
    def test_attempt_asset_linkage_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["attempt"].asset_id = "asset-other"

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "attempt_asset_linkage"
        assert issue.evidence["attempt_asset_id"] == "asset-other"
        assert issue.evidence["asset_id"] == "asset-q0-1"

    def test_attempt_scene_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["attempt"].render_scene_id = "scene-other"

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "attempt_scene_id"

    def test_selected_asset_mismatch_is_warning_not_fail(
        self, db_session: Session
    ) -> None:
        """selected 指向被评测资产之外:重渲染中的合法中间态,warning 观察项。"""
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["scene"].selected_asset_id = "asset-newer"

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_PASS
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.severity == SEVERITY_WARNING
        assert issue.decision == DECISION_PASS
        assert issue.evidence["field"] == "selected_asset_id"

    def test_scene_spec_snapshot_linkage_mismatch(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["scene"].scene_spec_snapshot_id = "spec-snap-other"

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        assert issue.evidence["field"] == "scene_spec_snapshot_linkage"


# ---------------------------------------------------------------------------
# 缺失冻结数据 → 各自的稳定 issue(不猜、不回退运行时重解)
# ---------------------------------------------------------------------------


class TestMissingFrozenData:
    def test_missing_generation_attempt(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate({**graph, "attempt": None}, bundle=bundle)

        assert report.decision == DECISION_FAIL
        _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)

    def test_missing_render_input_hash(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["asset"].render_input_hash = None

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)
        assert "asset.render_input_hash" in issue.evidence["missing_fields"]

    def test_missing_asset_config_hash(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["asset"].renderer_config_hash = None

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)
        assert "asset.renderer_config_hash" in issue.evidence["missing_fields"]

    def test_missing_provenance_skips_control_map_check(
        self, db_session: Session
    ) -> None:
        """provenance 缺失:控制图对账无从谈起 → 缺失 issue,不得误判 mismatch。"""
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle, provenance={})

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)
        assert "asset.provenance_manifest_json.control_maps_sent" in (
            issue.evidence["missing_fields"]
        )
        assert error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH not in _issue_codes(report)

    def test_provenance_not_a_mapping(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(
            db_session, bundle=bundle, provenance={"control_maps_sent": "not-a-list"}
        )

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)

    def test_missing_scene_spec_snapshot(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate({**graph, "spec_row": None}, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)
        assert "scene_spec_snapshot" in issue.evidence["missing_fields"]

    def test_missing_expected_bundle(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = evaluate_q0_input_consistency(
            scene=graph["scene"],
            asset=graph["asset"],
            generation_attempt=graph["attempt"],
            render_job=graph["job"],
            scene_spec_snapshot=graph["spec_row"],
            expected_bundle=None,
            expected_renderer_config_hash=graph["config_hash"],
            preflight_replay=None,
        )

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_PROVENANCE_MISSING)
        assert "expected_bundle" in issue.evidence["missing_fields"]
        # 无重建 bundle:input 侧的 scene_spec/camera/layout/control_bundle hash
        # 全部缺省为空串(未知而非伪造),config/asset 两侧仍可留痕。
        assert report.input_hashes["control_bundle_hash"] == ""
        assert report.input_hashes["asset_content_hash"] == ASSET_CONTENT_HASH
        assert report.input_hashes["quality_config_hash"] == _expected_quality_config_hash()


# ---------------------------------------------------------------------------
# schema/version 漂移(§6.1:ControlBundle schema/version 对账)
# ---------------------------------------------------------------------------


class TestSchemaVersionDrift:
    def test_bundle_schema_version_drift(self, db_session: Session) -> None:
        bundle = _build_bundle()
        drifted = replace(bundle, schema_version="control-bundle-v0")
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = _evaluate(graph, bundle=drifted)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_SCHEMA_VERSION_DRIFT)
        assert issue.evidence["field"] == "control_bundle_schema_version"
        assert issue.evidence["expected"] == sorted(
            SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS
        )

    def test_quality_config_version_drift(self, db_session: Session) -> None:
        bundle = _build_bundle()
        snapshot = _renderer_config_snapshot()
        snapshot["quality"] = {**_quality_snapshot(), "config_version": "quality-v0"}
        graph = _seed_render_graph(
            db_session, bundle=bundle, renderer_config_snapshot=snapshot
        )

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        issue = _issue(report, error_codes.QUALITY_INPUT_SCHEMA_VERSION_DRIFT)
        assert issue.evidence["field"] == "quality_config_version"
        assert issue.evidence["expected"] == QUALITY_CONFIG_V1


# ---------------------------------------------------------------------------
# preflight 回放:复用同一 run_preflight,结论进 metrics/issues,不翻转裁决
# ---------------------------------------------------------------------------


class TestPreflightReplay:
    def test_replay_calls_public_run_preflight(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """回放必须调用同一个 ``run_preflight`` 公共函数,不得复制规则(§6.1)。"""
        calls: list[tuple] = []
        real_run_preflight = q0_module.run_preflight

        def _spy(*args, **kwargs):
            calls.append((args, kwargs))
            return real_run_preflight(*args, **kwargs)

        monkeypatch.setattr(q0_module, "run_preflight", _spy)

        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        report = _evaluate(graph, bundle=bundle)

        assert len(calls) == 1
        assert report.decision == DECISION_PASS

    def test_preflight_failure_does_not_flip_decision_when_asset_exists(
        self, db_session: Session
    ) -> None:
        """资产已产出 + 回放 preflight 失败 → 裁决仍由对账决定(PASS),
        preflight 失败以独立 issue 留痕(§6.1:前置失败由生产流程处理)。

        用未知协议触发 capability 失败(不改相机/结构,隔离变量:只有
        preflight 结论翻负,其余对账项全部一致)。
        """
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        replay = _replay_context(bundle, protocol="no_such_protocol")

        report = _evaluate(graph, bundle=bundle, replay=replay)

        assert report.decision == DECISION_PASS
        assert _metric(report, "preflight_ok").value == 0.0
        assert _metric(report, "preflight_failure_code_present").value == 1.0
        issue = _issue(report, error_codes.QUALITY_INPUT_PREFLIGHT_REPLAY_FAILED)
        assert issue.severity == SEVERITY_WARNING
        assert issue.decision == DECISION_PASS
        assert issue.evidence["failure_code"] == error_codes.CAPABILITY_PROTOCOL_UNKNOWN

    def test_replay_short_circuits_structure_before_camera(
        self, db_session: Session
    ) -> None:
        """结构失败时相机错误不掩盖归因(run_preflight 短路语义,§6.2)。"""
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        replay = _replay_context(
            bundle,
            spatial_model=SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[]),
            camera_xy=None,  # 相机同样非法;结构先短路
        )

        report = _evaluate(graph, bundle=bundle, replay=replay)

        issue = _issue(report, error_codes.QUALITY_INPUT_PREFLIGHT_REPLAY_FAILED)
        assert issue.evidence["failure_code"] == error_codes.INPUT_STRUCTURE_EMPTY

    def test_no_replay_context_records_metric(self, db_session: Session) -> None:
        """缺回放上下文(重建失败降级)→ preflight 指标记 0,不编造结论。"""
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)

        report = evaluate_q0_input_consistency(
            scene=graph["scene"],
            asset=graph["asset"],
            generation_attempt=graph["attempt"],
            render_job=graph["job"],
            scene_spec_snapshot=graph["spec_row"],
            expected_bundle=bundle,
            expected_renderer_config_hash=graph["config_hash"],
            preflight_replay=None,
        )

        assert _metric(report, "preflight_replayed").value == 0.0
        assert _metric(report, "preflight_ok").value == 0.0
        assert error_codes.QUALITY_INPUT_PREFLIGHT_REPLAY_FAILED not in _issue_codes(report)


# ---------------------------------------------------------------------------
# 纯函数边界:不触 DB 写、不改 ORM 状态、不调供应商
# ---------------------------------------------------------------------------


class TestPurity:
    def test_no_session_writes_and_orm_state_untouched(
        self, db_session: Session
    ) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        # 制造不一致:Q0 只许产出 issue,不得"顺手修"任何 ORM 字段。
        graph["attempt"].input_hash = "00" * 32
        db_session.commit()  # 落库为干净态,随后评估不得再弄脏
        db_session.expire_all()  # 强制后续读走 DB(评估只读属性,不得触写)

        report = _evaluate(graph, bundle=bundle)

        assert report.decision == DECISION_FAIL
        _issue(report, error_codes.QUALITY_INPUT_HASH_MISMATCH)
        # 纯函数断言:评估后 session 无新对象、无删除、无脏属性(对账不修改留痕)。
        assert not db_session.new, "Q0 不得向 session 登记新对象"
        assert not db_session.deleted, "Q0 不得删除任何 ORM 对象"
        assert not db_session.dirty, "Q0 不得修改任何 ORM 属性"
        # 落库行原样:Q0 不修复、不覆盖留痕。
        assert db_session.get(db_models.RenderAttempt, "attempt-q0-1").input_hash == "00" * 32

    def test_no_provider_adapter_invoked(self, db_session: Session) -> None:
        """Q0 模块不持有也不调用任何供应商适配器:公开面上无 renderer/
        provider 参数,回放只经 run_preflight(纯函数,无 HTTP)。"""
        params = set(inspect.signature(evaluate_q0_input_consistency).parameters)
        assert not params & {"renderer", "provider", "adapter", "client", "session"}

        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        report = _evaluate(graph, bundle=bundle)
        # 运行留痕为空:B1.3 纯函数不采集 host/耗时等运行审计(B1.6 worker 负责)。
        assert report.runtime_audit is None
        assert report.source_attempt_id is None


# ---------------------------------------------------------------------------
# B1.2 集成:save_report 落库 → 重读重建 → report_hash 不变
# ---------------------------------------------------------------------------


class TestPersistenceRoundTrip:
    def test_save_and_reload_preserves_report_hash(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        report = _evaluate(graph, bundle=bundle)
        assert report.decision == DECISION_PASS

        service = QualityReportService(db_session)
        row = service.save_report(
            report,
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=graph["scene"].id,
            render_asset_id=graph["asset"].id,
            input_hash=derive_quality_input_hash(report),
            input_hash_fields=dict(report.input_hashes),
        )
        db_session.commit()

        reloaded = service.get_report(row.id, tenant_id=DEFAULT_TENANT_ID)
        assert reloaded is not None
        rebuilt = report_from_row(reloaded)
        assert compute_report_hash(rebuilt) == compute_report_hash(report)
        assert rebuilt.decision == DECISION_PASS
        assert rebuilt.rule_versions == {"q0_reconciliation": "q0-reconciliation-v1"}

    def test_failing_report_round_trips_with_issues(self, db_session: Session) -> None:
        bundle = _build_bundle()
        graph = _seed_render_graph(db_session, bundle=bundle)
        graph["attempt"].input_hash = "00" * 32
        report = _evaluate(graph, bundle=bundle)
        assert report.decision == DECISION_FAIL

        service = QualityReportService(db_session)
        row = service.save_report(
            report,
            tenant_id=DEFAULT_TENANT_ID,
            render_scene_id=graph["scene"].id,
            render_asset_id=graph["asset"].id,
            input_hash=derive_quality_input_hash(report),
        )
        db_session.commit()

        rebuilt = report_from_row(service.get_report(row.id, tenant_id=DEFAULT_TENANT_ID))
        assert compute_report_hash(rebuilt) == row.report_hash
        assert _issue(rebuilt, error_codes.QUALITY_INPUT_HASH_MISMATCH).severity == (
            SEVERITY_ERROR
        )
