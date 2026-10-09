"""当前控制图三图同源性与固定夹具验收。

验收的对象是"白模图、Semantic 图和家具实例图必须来自同一个 SceneSpec、布局
revision、相机、输出尺寸和深度关系;任何一个 hash 不一致都必须在 preflight 阶段
失败"。三个渲染器各归各的 Task 钉过单测,本文件做的是**跨渲染器集成验收**:

- 同源三图:同一空间模型、布局、尺寸合同和完整用户相机生成
  whitebox、semantic 与 instance，三图尺寸等于 provider_input；
- whitebox 只表达建筑结构，家具通过 semantic_footprint_v1 与 instance 表达；
- 同一夹具两次调用逐字节相同；
- hash 不一致 → preflight 失败:control_maps 尺寸被篡改(或 bundle 声明的
  output_size 漂移)时 run_preflight 返回 input_control_size_mismatch,不发包;
- 实例 ID 稳定:同 slot_id 跨调用同色、不同实例不同色(A5 的集成确认);
- 可追溯:bundle_hash 随 scene_spec/camera/layout 任一输入 hash 变化而变化,
  同输入恒同。

只依赖纯几何与纯函数,不触数据库/网络/供应商。
"""

import hashlib

import pytest

from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import (
    ControlBundle,
    ControlMapAsset,
    build_control_bundle,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.instance_map import InstanceMapResult, render_instance_map
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.preflight import run_preflight
from app.domains.rendering.size_contract import SizeContract

# 合法的用户选定机位:eye/target 均在房内、间距 > 300mm(世界毫米)
CAMERA_XY: CameraXY = ((600.0, 600.0), (3000.0, 2400.0))

SCENE_SPEC_HASH = hashlib.sha256(b"scene-spec-fixture").hexdigest()
CAMERA_HASH = hashlib.sha256(b"camera-fixture").hexdigest()
LAYOUT_HASH = hashlib.sha256(b"layout-fixture").hexdigest()

# 一件家具即可钉"同一 slot 同色/不同实例不同色";几何一致性用可见性更稳的双件
# 布局(见 _layout_geometric_pair 注释)。
_LAYOUT_SINGLE: list[tuple[str, str, str, float, float, int, int, int]] = [
    ("room-living:storage:0", "高柜", "storage", 1600.0, 2400.0, 1600, 600, 2200),
]
_LAYOUT_PAIR: list[tuple[str, str, str, float, float, int, int, int]] = [
    ("room-living:storage:0", "矮柜", "storage", 1600.0, 2400.0, 1600, 600, 600),
    ("room-living:central:0", "高柜", "central", 3000.0, 2400.0, 800, 500, 1200),
]


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]


def _spatial_model() -> SpatialModel:
    """两房间空间模型:客厅 4200x3600 + 卧室 3600x3000(mm),无墙/门窗。

    双房间避免 select_target_room 的 sole-room 回退让断言走过与构造不符的路径
    (与 A4/A5/A6 各测试文件的 fixture 同源)。
    """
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


def _layout(
    items_spec: list[tuple[str, str, str, float, float, int, int, int]],
) -> FurnitureLayout:
    items = [
        FurnitureItem(
            slot_id=slot_id,
            name=name,
            role=role,
            x_mm=x_mm,
            y_mm=y_mm,
            width_mm=width_mm,
            depth_mm=depth_mm,
            height_mm=height_mm,
            orientation_deg=0.0,
        )
        for slot_id, name, role, x_mm, y_mm, width_mm, depth_mm, height_mm in items_spec
    ]
    return FurnitureLayout(
        room_id="room-living",
        items=items,
        structure_hash="fixture-hash",
        origin_world_x=0.0,
        origin_world_y=0.0,
    )


def _size_contract() -> SizeContract:
    # 小尺寸 fixture:验收只关心三图同源与契约一致性,不需要供应商档位大图
    return SizeContract(
        logical_viewport=(128, 128),
        provider_input=(128, 128),
        requested_output=(1024, 1024),
        resize_policy_version="resize-policy-v1",
    )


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
        "camera_hash": CAMERA_HASH,
        "layout_hash": LAYOUT_HASH,
    }
    kwargs.update(overrides)
    return build_control_bundle(**kwargs)  # type: ignore[arg-type]


def _render_instance(**overrides: object) -> InstanceMapResult:
    width, height = _size_contract().provider_input
    kwargs: dict[str, object] = {
        "model": _spatial_model(),
        "room_type": "living_room",
        "layout": _layout(_LAYOUT_SINGLE),
        "width": width,
        "height": height,
        "room_id": "room-living",
        "camera_xy": CAMERA_XY,
        "camera_eye_height_m": 1.6,
        "camera_target_height_m": 1.0,
        "camera_fov_horizontal_deg": 65.0,
    }
    kwargs.update(overrides)
    result = render_instance_map(**kwargs)  # type: ignore[arg-type]
    assert result is not None
    return result


def _asset(bundle: ControlBundle, role: str) -> ControlMapAsset:
    matches = [m for m in bundle.control_maps if m.role == role]
    assert len(matches) == 1, f"expected exactly one {role} map, got {len(matches)}"
    return matches[0]


def _record(result: InstanceMapResult, slot_id: str):
    matches = [record for record in result.instances if record.slot_id == slot_id]
    assert len(matches) == 1, f"expected exactly one record for {slot_id}"
    return matches[0]


def _render_pair() -> tuple[ControlBundle, InstanceMapResult]:
    """当前配方夹具：结构白模、家具语义轮廓和实例图使用同一布局。"""
    layout = _layout(_LAYOUT_PAIR)
    bundle = _build_bundle(furniture_layout=layout)
    instance = _render_instance(layout=layout)
    return bundle, instance


class TestSameOriginThreeMaps:
    """同源三图:whitebox + semantic + instance 同尺寸、确定性、几何一致。"""

    def test_all_three_maps_match_provider_input_size(self) -> None:
        contract = _size_contract()
        bundle, instance = _render_pair()
        for asset in bundle.control_maps:
            assert (asset.width, asset.height) == contract.provider_input
        assert (instance.width, instance.height) == contract.provider_input
        assert bundle.output_size == contract.provider_input

    def test_fixed_fixture_is_byte_identical_across_runs(self) -> None:
        """固定夹具两次调用:三图逐字节相同(确定性是同源可回放的前提)。"""
        bundle_first, instance_first = _render_pair()
        bundle_second, instance_second = _render_pair()
        assert [a.png_bytes for a in bundle_first.control_maps] == [
            a.png_bytes for a in bundle_second.control_maps
        ]
        assert bundle_first.bundle_hash == bundle_second.bundle_hash
        assert instance_first.png_bytes == instance_second.png_bytes
        assert [r.color for r in instance_first.instances] == [
            r.color for r in instance_second.instances
        ]

    def test_semantic_map_present_and_differs_from_whitebox(self) -> None:
        """semantic 同包同尺寸,内容与 whitebox 不同(两路渲染各司其职)。"""
        bundle = _build_bundle()
        whitebox = _asset(bundle, "whitebox")
        semantic = _asset(bundle, "semantic")
        assert (semantic.width, semantic.height) == (whitebox.width, whitebox.height)
        assert semantic.content_hash != whitebox.content_hash


class TestTamperedBundleFailsPreflight:
    """hash/尺寸不一致 → preflight 在发包前拦下(input_control_size_mismatch)。

    篡改构造保持 bundle_hash 与内容自洽(重算),故被拦的唯一理由是控制图尺寸
    与 size_contract 不符——若这条校验被绕过,尺寸错误的控制图就会进入供应商
    (设计 §7.3"任何一个 hash 不一致都必须在 preflight 阶段失败"的 preflight 侧)。
    """

    def _tampered_bundle(
        self, *, width: int, height: int, output_size: tuple[int, int] | None = None
    ) -> ControlBundle:
        genuine = _build_bundle()
        tampered_maps = tuple(
            ControlMapAsset(
                map_id=asset.map_id,
                role=asset.role,
                delivery=asset.delivery,
                png_bytes=asset.png_bytes,
                width=width,
                height=height,
                content_hash=asset.content_hash,
            )
            for asset in genuine.control_maps
        )
        return ControlBundle(
            schema_version=genuine.schema_version,
            scene_spec_hash=genuine.scene_spec_hash,
            camera_hash=genuine.camera_hash,
            layout_hash=genuine.layout_hash,
            output_size=output_size if output_size is not None else genuine.output_size,
            control_maps=tampered_maps,
            bundle_hash=genuine.bundle_hash,
        )

    def _run(self, bundle: ControlBundle) -> object:
        return run_preflight(
            _spatial_model(),
            "room-living",
            "living_room",
            CAMERA_XY,
            bundle,
            _size_contract(),
            "ali_multimodal",
        )

    def test_tampered_control_map_size_fails(self) -> None:
        result = self._run(self._tampered_bundle(width=64, height=64))
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CONTROL_SIZE_MISMATCH
        assert result.failure_reason and "whitebox" in result.failure_reason

    def test_tampered_aspect_ratio_fails_by_pixel_check(self) -> None:
        # 宽度不变、高度篡改 → 宽高比漂移;像素相等校验天然覆盖,无独立容差分支
        result = self._run(self._tampered_bundle(width=128, height=96))
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CONTROL_SIZE_MISMATCH

    def test_output_size_drift_fails_with_viewport_code(self) -> None:
        """R6:bundle 画幅声明漂移必须在付费调用前 fail-closed。"""
        result = self._run(self._tampered_bundle(width=128, height=128, output_size=(64, 64)))
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_VIEWPORT_MISMATCH

    def test_genuine_bundle_passes(self) -> None:
        """对照组:同源构建的 bundle(尺寸未篡改)preflight 放行。"""
        result = self._run(_build_bundle())
        assert result.ok is True


class TestInstanceIdentityIntegration:
    """实例 ID 稳定性的集成确认(A5 单测已钉,此处走 A10 的验收夹具路径)。"""

    def test_same_slot_same_color_across_calls(self) -> None:
        first = _record(_render_instance(), "room-living:storage:0")
        second = _record(_render_instance(), "room-living:storage:0")
        assert first.color == second.color
        assert first.color != (0, 0, 0)

    def test_distinct_instances_distinct_colors(self) -> None:
        layout = _layout([_LAYOUT_SINGLE[0], _LAYOUT_PAIR[1]])
        result = _render_instance(layout=layout)
        colors = [record.color for record in result.instances]
        assert len(set(colors)) == len(colors) == 2
        assert (0, 0, 0) not in colors
        # color_to_slot 双射:质检反查"哪个 slot 缺失/错位"的入口
        assert result.color_to_slot == {r.color: r.slot_id for r in result.instances}


class TestBundleHashTraceability:
    """可追溯:bundle_hash 是冻结输入(content+hash)的函数——同输入恒同,任一变化则变。"""

    def test_stable_for_identical_inputs(self) -> None:
        assert _build_bundle().bundle_hash == _build_bundle().bundle_hash

    @pytest.mark.parametrize(
        ("field", "replacement"),
        [
            ("scene_spec_hash", hashlib.sha256(b"scene-spec-v2").hexdigest()),
            ("camera_hash", hashlib.sha256(b"camera-v2").hexdigest()),
            ("layout_hash", hashlib.sha256(b"layout-v2").hexdigest()),
        ],
        ids=["scene_spec_hash", "camera_hash", "layout_hash"],
    )
    def test_changes_with_each_input_hash(self, field: str, replacement: str) -> None:
        assert _build_bundle(**{field: replacement}).bundle_hash != _build_bundle().bundle_hash

    def test_changes_with_layout_content(self) -> None:
        """布局内容(家具摆放)变化 → 冻结输入的 layout revision 变化 → hash 变。

        semantic 家具轮廓和 instance 都由布局渲染，layout_hash 不变而内容变化时
        bundle 内容 hash 仍必须变化。
        """
        base = _build_bundle(furniture_layout=_layout(_LAYOUT_SINGLE))
        moved_spec = [
            ("room-living:storage:0", "高柜", "storage", 2000.0, 2400.0, 1600, 600, 2200),
        ]
        moved = _build_bundle(furniture_layout=_layout(moved_spec))
        assert moved.bundle_hash != base.bundle_hash

    def test_changes_with_camera_xy(self) -> None:
        """相机变化 → 三图投影变化 → bundle_hash 变化(同源性可追溯的相机侧)。"""
        moved_camera: CameraXY = ((1200.0, 900.0), (3600.0, 2800.0))
        assert _build_bundle(camera_xy=moved_camera).bundle_hash != _build_bundle().bundle_hash
