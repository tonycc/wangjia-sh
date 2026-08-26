"""ControlBundle 契约与构建器测试(阶段 A / Task A4,设计 §7.1/§7.2)。

钉住的契约:
- 多图同包:whitebox + semantic 两图都在,role 是真实角色而非硬编码 "lineart";
- delivery 均为 model_input(都发给主模型);
- content_hash == sha256(png_bytes),bundle_hash 由稳定序列化派生、同输入恒同;
- 同源性:两图同 camera_xy 推导出的构图(构造性同参)、同尺寸(== size_contract.provider_input);
- 目标房间不存在 → ControlMapBuildError,携带 error_codes.INPUT_CONTROL_MAP_FAILED。

只依赖纯几何与纯函数,不触数据库/网络/供应商。
"""

import hashlib
import io

import pytest
from PIL import Image

from app.domains.rendering.control_bundle import (
    APPEARANCE_REF_TOP_K,
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION,
    CONTROL_RENDERER_VERSION_V5,
    CONTROL_RENDERER_VERSION_V6,
    CONTROL_RENDERER_VERSION_V7,
    ROLE_DEPTH,
    ROLE_NORMAL,
    ROLE_SILHOUETTE,
    SUPPORTED_CONTROL_RENDERER_VERSIONS,
    ControlBundle,
    ControlMapAsset,
    ControlMapBuildError,
    StyleReferenceInput,
    appearance_ref_top_k,
    build_control_bundle,
    bundle_for_delivery,
    freeze_control_renderer_version,
    uses_ai_control_renderer,
    uses_geometry_control_maps,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.error_codes import INPUT_CONTROL_MAP_FAILED
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.glb_rasterizer import (
    GEOMETRY_CONTROL_RECIPE_VERSION,
    GeometryControlMaps,
)
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.size_contract import SizeContract, build_size_contract

# 合法的用户选定机位:eye/target 均在房内、间距 > 300mm(世界毫米)
CAMERA_XY: CameraXY = ((600.0, 600.0), (3000.0, 2400.0))

SCENE_SPEC_HASH = hashlib.sha256(b"scene-spec-fixture").hexdigest()
CAMERA_HASH = hashlib.sha256(b"camera-fixture").hexdigest()
LAYOUT_HASH = hashlib.sha256(b"layout-fixture").hexdigest()


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]


def _spatial_model() -> SpatialModel:
    """两房间空间模型:客厅 4200x3600 + 卧室 3600x3000(mm),无墙/门窗。

    必须是两房间:select_target_room 对单房间模型有"sole room 回退",
    room_id 不存在时会静默返回唯一房间,钉不住"目标房间不存在 → 构建失败"。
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


def _size_contract() -> SizeContract:
    # 小尺寸 fixture:测试只关心契约字段与 hash,不需要供应商档位的 1280 大图
    return SizeContract(
        logical_viewport=(128, 128),
        provider_input=(128, 128),
        requested_output=(1024, 1024),
        resize_policy_version="resize-policy-v1",
    )


def _build(**overrides: object) -> ControlBundle:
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
    if (
        kwargs.get("control_renderer_version") == CONTROL_RENDERER_VERSION_V7
        and "geometry_control_recipe_version" not in kwargs
    ):
        kwargs["geometry_control_recipe_version"] = GEOMETRY_CONTROL_RECIPE_VERSION
    return build_control_bundle(**kwargs)  # type: ignore[arg-type]


def _asset(bundle: ControlBundle, role: str) -> ControlMapAsset:
    matches = [m for m in bundle.control_maps if m.role == role]
    assert len(matches) == 1, f"expected exactly one {role} map, got {len(matches)}"
    return matches[0]


def _style_reference() -> StyleReferenceInput:
    output = io.BytesIO()
    Image.new("RGB", (320, 256), (198, 172, 145)).save(output, format="PNG")
    data = output.getvalue()
    return StyleReferenceInput(
        png_bytes=data,
        content_hash=hashlib.sha256(data).hexdigest(),
        width=320,
        height=256,
        object_path="style-references/tenant/style/bedroom/r1.png",
    )


def _wide_style_reference() -> StyleReferenceInput:
    image = Image.new("RGB", (300, 100), (24, 180, 80))
    image.paste((230, 32, 32), (0, 0, 60, 100))
    image.paste((32, 48, 230), (240, 0, 300, 100))
    output = io.BytesIO()
    image.save(output, format="PNG")
    data = output.getvalue()
    return StyleReferenceInput(
        png_bytes=data,
        content_hash=hashlib.sha256(data).hexdigest(),
        width=300,
        height=100,
        object_path="style-references/tenant/style/living-room/wide.png",
    )


def _empty_layout() -> FurnitureLayout:
    return FurnitureLayout(
        room_id="room-living",
        items=[],
        structure_hash="fixture",
        origin_world_x=0,
        origin_world_y=0,
    )


def _sofa_layout() -> FurnitureLayout:
    return FurnitureLayout(
        room_id="room-living",
        items=[
            FurnitureItem(
                slot_id="living:sofa:0",
                name="沙发",
                role="primary",
                x_mm=2500,
                y_mm=2300,
                width_mm=2100,
                depth_mm=900,
                height_mm=850,
                orientation_deg=90,
            )
        ],
        structure_hash="fixture",
        origin_world_x=0,
        origin_world_y=0,
    )


class TestBundleContents:
    """多图契约:两图都在、真实 role、delivery、版本与透传字段。"""

    def test_two_maps_with_real_roles_not_lineart(self) -> None:
        bundle = _build()
        assert {m.role for m in bundle.control_maps} == {"whitebox", "semantic"}
        assert "lineart" not in {m.role for m in bundle.control_maps}

    def test_both_maps_delivery_is_model_input(self) -> None:
        bundle = _build()
        assert all(m.delivery == "model_input" for m in bundle.control_maps)

    def test_schema_version_and_passthrough_hashes(self) -> None:
        bundle = _build()
        assert bundle.schema_version == CONTROL_BUNDLE_SCHEMA_VERSION
        assert bundle.scene_spec_hash == SCENE_SPEC_HASH
        assert bundle.camera_hash == CAMERA_HASH
        assert bundle.layout_hash == LAYOUT_HASH

    def test_output_size_is_provider_input(self) -> None:
        contract = _size_contract()
        bundle = _build(size_contract=contract)
        assert bundle.output_size == contract.provider_input

    def test_content_hash_is_sha256_of_png_bytes(self) -> None:
        bundle = _build()
        for asset in bundle.control_maps:
            assert asset.content_hash == hashlib.sha256(asset.png_bytes).hexdigest()

    def test_whitebox_and_semantic_differ_in_content(self) -> None:
        bundle = _build()
        whitebox = _asset(bundle, "whitebox")
        semantic = _asset(bundle, "semantic")
        assert whitebox.content_hash != semantic.content_hash

    def test_semantic_footprint_keeps_whitebox_free_of_furniture_boxes(self) -> None:
        structure_only = _build()
        controlled = _build(
            furniture_layout=_sofa_layout(),
            furniture_style="semantic_footprint_v1",
        )

        assert _asset(controlled, "whitebox").content_hash == _asset(
            structure_only, "whitebox"
        ).content_hash
        assert _asset(controlled, "semantic").content_hash != _asset(
            structure_only, "semantic"
        ).content_hash

    def test_v2_order_and_delivery_include_style_then_quality_instance(self) -> None:
        bundle = _build(
            style_reference=_style_reference(),
            furniture_layout=_empty_layout(),
        )

        assert [asset.role for asset in bundle.control_maps] == [
            "whitebox",
            "semantic",
            "style_ref",
            "instance",
        ]
        assert [asset.delivery for asset in bundle.control_maps] == [
            "model_input",
            "model_input",
            "model_input",
            "quality_only",
        ]
        assert bundle_for_delivery(bundle).control_maps == bundle.control_maps[:3]

    def test_portrait_style_reference_preserves_full_landscape_foreground(
        self,
    ) -> None:
        contract = SizeContract(
            logical_viewport=(96, 128),
            provider_input=(96, 128),
            requested_output=(960, 1280),
            resize_policy_version="resize-policy-v1",
        )
        bundle = _build(
            size_contract=contract,
            style_reference=_wide_style_reference(),
        )
        style = _asset(bundle, "style_ref")

        assert (style.width, style.height) == (96, 128)
        assert ("transform", "style-ref-contain-blur-v2") in style.parameters
        with Image.open(io.BytesIO(style.png_bytes)) as rendered:
            left = rendered.convert("RGB").getpixel((1, 64))
            right = rendered.convert("RGB").getpixel((94, 64))
        assert left[0] > 180 and left[2] < 100
        assert right[2] > 180 and right[0] < 100


class TestBundleHash:
    """bundle_hash 稳定性与敏感性(可追溯的前提)。"""

    def test_stable_for_identical_inputs(self) -> None:
        assert _build().bundle_hash == _build().bundle_hash

    def test_full_sha256_hex(self) -> None:
        bundle_hash = _build().bundle_hash
        assert len(bundle_hash) == 64
        int(bundle_hash, 16)  # 纯 hex,不抛即通过

    def test_changes_with_input_hash(self) -> None:
        other = hashlib.sha256(b"another-camera").hexdigest()
        assert _build(camera_hash=other).bundle_hash != _build().bundle_hash

    def test_changes_with_content(self) -> None:
        moved_camera: CameraXY = ((1200.0, 900.0), (3600.0, 2800.0))
        assert _build(camera_xy=moved_camera).bundle_hash != _build().bundle_hash

    def test_changes_with_output_size(self) -> None:
        contract = SizeContract(
            logical_viewport=(160, 160),
            provider_input=(160, 160),
            requested_output=(1024, 1024),
            resize_policy_version="resize-policy-v1",
        )
        assert _build(size_contract=contract).bundle_hash != _build().bundle_hash


class TestSameOrigin:
    """同源性:同一次 build 的 whitebox/semantic 同 camera 同尺寸。"""

    def test_both_maps_match_provider_input_size(self) -> None:
        contract = _size_contract()
        bundle = _build(size_contract=contract)
        for asset in bundle.control_maps:
            assert (asset.width, asset.height) == contract.provider_input

    def test_both_maps_share_size_and_differ_only_by_role(self) -> None:
        bundle = _build()
        whitebox = _asset(bundle, "whitebox")
        semantic = _asset(bundle, "semantic")
        assert (whitebox.width, whitebox.height) == (semantic.width, semantic.height)

    def test_missing_user_camera_is_rejected(self) -> None:
        with pytest.raises(ControlMapBuildError, match="缺少冻结的完整用户相机"):
            _build(camera_xy=None)

    def test_size_contract_long_edge_flows_into_maps(self) -> None:
        contract = build_size_contract("2048*2048", long_edge=256)
        bundle = _build(size_contract=contract)
        for asset in bundle.control_maps:
            assert (asset.width, asset.height) == contract.provider_input == (256, 256)

    def test_v3_consumes_frozen_target_height_and_horizontal_fov(self) -> None:
        baseline = _build(
            control_renderer_version=CONTROL_RENDERER_VERSION,
            camera_eye_height_m=1.5,
            camera_target_height_m=1.0,
            camera_fov_horizontal_deg=60.0,
        )
        changed = _build(
            control_renderer_version=CONTROL_RENDERER_VERSION,
            camera_eye_height_m=2.2,
            camera_target_height_m=1.2,
            camera_fov_horizontal_deg=74.0,
        )

        assert _asset(baseline, "semantic").content_hash != _asset(
            changed,
            "semantic",
        ).content_hash

    def test_retired_renderer_is_rejected(self) -> None:
        with pytest.raises(ControlMapBuildError, match="不支持的 control renderer"):
            _build(
                control_renderer_version="control-renderer-v2",
                camera_eye_height_m=1.5,
                camera_target_height_m=1.0,
                camera_fov_horizontal_deg=60.0,
            )

    def test_v5_ignores_furniture_meshes(self) -> None:
        """冻结 v5 时传入网格也不消费，semantic 与无网格一致。"""
        import numpy as np

        from app.domains.rendering.control_bundle import CONTROL_RENDERER_VERSION_V5
        from app.domains.rendering.glb_rasterizer import GlbMesh

        layout = FurnitureLayout(
            room_id="room-living",
            items=[
                FurnitureItem(
                    slot_id="room-living:sofa:0",
                    name="沙发",
                    role="sofa",
                    x_mm=1000.0,
                    y_mm=1000.0,
                    width_mm=1800.0,
                    depth_mm=800.0,
                    height_mm=700.0,
                    orientation_deg=0.0,
                )
            ],
            structure_hash="h",
            origin_world_x=0.0,
            origin_world_y=0.0,
        )
        mesh = GlbMesh(
            vertices=np.array(
                [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32
            ),
            triangles=np.array([[0, 1, 2]], dtype=np.int64),
        )
        with_meshes = _build(
            control_renderer_version=CONTROL_RENDERER_VERSION_V5,
            furniture_layout=layout,
            furniture_meshes={"room-living:sofa:0": mesh},
        )
        without = _build(
            control_renderer_version=CONTROL_RENDERER_VERSION_V5,
            furniture_layout=layout,
        )
        assert _asset(with_meshes, "semantic").content_hash == _asset(
            without, "semantic"
        ).content_hash

    def test_retired_palette_is_rejected(self) -> None:
        with pytest.raises(ControlMapBuildError, match="不支持的 semantic palette"):
            _build(semantic_palette_version="semantic-palette-v1")

    def test_retired_furniture_style_is_rejected(self) -> None:
        with pytest.raises(
            ControlMapBuildError,
            match="不支持的 furniture control style",
        ):
            _build(furniture_style="filled_v3")


class TestFailureSemantics:
    """目标房间不存在(id 与 room_type 均解析不到)→ ControlMapBuildError,

    携带 INPUT_CONTROL_MAP_FAILED。注意只给错误 room_id 不够:select_target_room
    有 room_type/name/sole-room 回退,id 未命中时会按类型兜底成功。
    """

    def test_missing_room_raises_with_error_code(self) -> None:
        with pytest.raises(ControlMapBuildError) as exc_info:
            _build(room_id="room-not-exist", room_type="kitchen")
        assert exc_info.value.error_code == INPUT_CONTROL_MAP_FAILED

    def test_error_mentions_role_and_room(self) -> None:
        with pytest.raises(ControlMapBuildError) as exc_info:
            _build(room_id="room-not-exist", room_type="kitchen")
        message = str(exc_info.value)
        assert "whitebox" in message
        assert "room-not-exist" in message

    def test_error_code_matches_grouped_constant(self) -> None:
        with pytest.raises(ControlMapBuildError) as exc_info:
            _build(room_id="room-not-exist", room_type="kitchen")
        assert exc_info.value.error_code == "input_control_map_failed"


def _renderer_gate_settings(*, v6: bool, v7: bool):
    from types import SimpleNamespace

    return SimpleNamespace(
        control_renderer_v6_enabled=v6,
        control_renderer_v7_enabled=v7,
    )


class TestControlRendererV7Gate:
    """M4-7：v7 词表 / 版本闸；验收后新任务默认冻 v7。"""

    def test_v7_constants_and_roles_land(self) -> None:
        assert CONTROL_RENDERER_VERSION == CONTROL_RENDERER_VERSION_V5
        assert CONTROL_RENDERER_VERSION_V7 == "control-renderer-v7"
        assert CONTROL_RENDERER_VERSION_V7 in SUPPORTED_CONTROL_RENDERER_VERSIONS
        assert ROLE_NORMAL == "normal"
        assert ROLE_SILHOUETTE == "silhouette"
        assert APPEARANCE_REF_TOP_K == 3

    def test_uses_ai_control_renderer_true_for_v6_and_v7(self) -> None:
        assert uses_ai_control_renderer(CONTROL_RENDERER_VERSION_V6) is True
        assert uses_ai_control_renderer(CONTROL_RENDERER_VERSION_V7) is True
        assert uses_ai_control_renderer(CONTROL_RENDERER_VERSION_V5) is False

    def test_uses_geometry_control_maps_true_only_for_v7(self) -> None:
        assert uses_geometry_control_maps(CONTROL_RENDERER_VERSION_V7) is True
        assert uses_geometry_control_maps(CONTROL_RENDERER_VERSION_V6) is False
        assert uses_geometry_control_maps(CONTROL_RENDERER_VERSION_V5) is False

    def test_appearance_ref_top_k_is_3_for_v6_and_2_for_v7(self) -> None:
        assert appearance_ref_top_k(CONTROL_RENDERER_VERSION_V6) == 3
        assert appearance_ref_top_k(CONTROL_RENDERER_VERSION_V7) == 2
        assert appearance_ref_top_k(CONTROL_RENDERER_VERSION_V5) == 3
        assert APPEARANCE_REF_TOP_K == appearance_ref_top_k(CONTROL_RENDERER_VERSION_V6)

    def test_freeze_defaults_to_v7_when_gates_enabled(self) -> None:
        from app.core.config import Settings, get_settings

        assert Settings.model_fields["control_renderer_v6_enabled"].default is True
        assert Settings.model_fields["control_renderer_v7_enabled"].default is True
        get_settings.cache_clear()
        assert freeze_control_renderer_version() == CONTROL_RENDERER_VERSION_V7

    def test_freeze_falls_back_to_v6_when_v7_disabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _renderer_gate_settings(v6=True, v7=False),
        )
        assert freeze_control_renderer_version() == CONTROL_RENDERER_VERSION_V6

    def test_freeze_returns_v5_when_v6_disabled_even_if_v7_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _renderer_gate_settings(v6=False, v7=True),
        )
        assert freeze_control_renderer_version() == CONTROL_RENDERER_VERSION_V5

    def test_freeze_returns_v7_when_v6_and_v7_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: _renderer_gate_settings(v6=True, v7=True),
        )
        assert freeze_control_renderer_version() == CONTROL_RENDERER_VERSION_V7


def _tiny_png(color: tuple[int, int, int], size: tuple[int, int] = (128, 128)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, color).save(output, format="PNG")
    return output.getvalue()


def _geometry_maps(size: tuple[int, int] = (128, 128)) -> GeometryControlMaps:
    return GeometryControlMaps(
        depth_png=_tiny_png((255, 255, 255), size),
        normal_png=_tiny_png((128, 128, 255), size),
        silhouette_png=_tiny_png((0, 0, 0), size),
        width=size[0],
        height=size[1],
        recipe_version=GEOMETRY_CONTROL_RECIPE_VERSION,
    )


class TestGeometryMapsInBundle:
    """M4-7 步骤 3：v7 装配 depth/normal/silhouette；v5/v6 忽略；超额 fail-closed。"""

    def test_v7_style_two_primary_sheet_and_geometry_fills_nine_slots(self) -> None:
        from tests.domains.rendering.test_appearance_ref import _ref

        bundle = _build(
            control_renderer_version=CONTROL_RENDERER_VERSION_V7,
            style_reference=_style_reference(),
            furniture_layout=_empty_layout(),
            geometry_maps=_geometry_maps(),
            appearance_primary=(
                _ref("p0", "沙发", (10, 0, 0)),
                _ref("p1", "茶几", (0, 10, 0)),
            ),
            appearance_sheet_refs=(_ref("x1", "次要", (0, 0, 10)),),
        )
        model_input = [a for a in bundle.control_maps if a.delivery == "model_input"]
        assert [a.role for a in model_input] == [
            "whitebox",
            "semantic",
            "style_ref",
            ROLE_DEPTH,
            ROLE_NORMAL,
            ROLE_SILHOUETTE,
            "appearance_ref",
            "appearance_ref",
            "appearance_ref",
        ]
        assert len(model_input) == 9
        assert [a.map_id for a in model_input[3:6]] == ["depth", "normal", "silhouette"]
        recipe = ("recipe_version", GEOMETRY_CONTROL_RECIPE_VERSION)
        for asset in model_input[3:6]:
            assert recipe in asset.parameters
        assert [a.role for a in bundle.control_maps] == [
            "whitebox",
            "semantic",
            "style_ref",
            "instance",
            ROLE_DEPTH,
            ROLE_NORMAL,
            ROLE_SILHOUETTE,
            "appearance_ref",
            "appearance_ref",
            "appearance_ref",
        ]

    def test_v7_over_budget_with_extra_primary_raises(self) -> None:
        from tests.domains.rendering.test_appearance_ref import _ref

        with pytest.raises(ControlMapBuildError, match="model_input 控制图超预算"):
            _build(
                control_renderer_version=CONTROL_RENDERER_VERSION_V7,
                style_reference=_style_reference(),
                furniture_layout=_empty_layout(),
                geometry_maps=_geometry_maps(),
                appearance_primary=(
                    _ref("p0", "沙发", (10, 0, 0)),
                    _ref("p1", "茶几", (0, 10, 0)),
                    _ref("p2", "电视柜", (0, 0, 10)),
                ),
                appearance_sheet_refs=(_ref("x1", "次要", (9, 9, 9)),),
            )

    def test_v6_ignores_geometry_maps(self) -> None:
        from tests.domains.rendering.test_appearance_ref import _ref

        bundle = _build(
            control_renderer_version=CONTROL_RENDERER_VERSION_V6,
            style_reference=_style_reference(),
            furniture_layout=_empty_layout(),
            geometry_maps=_geometry_maps(),
            appearance_primary=(_ref("p0", "沙发", (10, 0, 0)),),
        )
        roles = [a.role for a in bundle.control_maps if a.delivery == "model_input"]
        assert ROLE_DEPTH not in roles
        assert ROLE_NORMAL not in roles
        assert ROLE_SILHOUETTE not in roles
        assert "depth" not in {a.map_id for a in bundle.control_maps}
        assert "normal" not in {a.map_id for a in bundle.control_maps}
        assert "silhouette" not in {a.map_id for a in bundle.control_maps}

    def test_v7_without_geometry_maps_raises(self) -> None:
        with pytest.raises(ControlMapBuildError, match="geometry_maps"):
            _build(control_renderer_version=CONTROL_RENDERER_VERSION_V7)

    def test_v7_without_frozen_recipe_raises(self) -> None:
        with pytest.raises(ControlMapBuildError, match="geometry_control_recipe_version"):
            _build(
                control_renderer_version=CONTROL_RENDERER_VERSION_V7,
                geometry_maps=_geometry_maps(),
                geometry_control_recipe_version=None,
            )
