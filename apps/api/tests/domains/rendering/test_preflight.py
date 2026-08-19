"""渲染前确定性校验(preflight)测试(阶段 A / Task A6,设计 §6.2)。

钉住的契约:
- PreflightResult 为 frozen dataclass:ok 时 failure_code/failure_reason 均为 None,
  失败时 ok=False 且两者均有值(码用于落库聚合,reason 面向排障);
- check_structure:结构全无效 → input_structure_empty;目标房间缺失 →
  input_structure_room_missing;目标房间几何无效 → input_structure_room_invalid;
- check_camera:非有限(NaN/inf)或越出 MAX_COORD_MM → input_camera_invalid;
  合相机位(含边界值)通过;camera_xy=None(未选定机位,由渲染器推导)不拦;
  room 非 None 时 eye/target 任一落在房间多边形外 → input_camera_invalid
  (与 camera_for_room 机位合法性同口径,§6.2「相机位于合法区域」),
  room 为 None(无房间上下文)时只校验有限性与坐标界;
- check_control_bundle:model_input 图尺寸 != provider_input →
  input_control_size_mismatch(provider_input 已与 requested_output 同宽高比,
  像素相等即蕴含宽高比一致);未知协议 → capability_protocol_unknown;role
  不在能力矩阵(含词表内但协议未声明的 lineart/instance,fail-closed)→
  capability_control_role_unsupported;model_input 图数超 max_control_images →
  capability_multi_image_supported 的反面 capability_multi_image_unsupported;
  quality_only/archive_only 图不校验尺寸、不占多图配额;
- run_preflight 按 结构 → 相机 → 控制包 顺序短路,首个失败即返回。

只依赖纯几何与纯函数,不触数据库/网络/供应商。
"""

import hashlib
from dataclasses import FrozenInstanceError

import pytest

from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    DELIVERY_ARCHIVE_ONLY,
    DELIVERY_MODEL_INPUT,
    DELIVERY_QUALITY_ONLY,
    ControlBundle,
    ControlMapAsset,
    _derive_bundle_hash,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.preflight import (
    MAX_COORD_MM,
    PreflightResult,
    check_camera,
    check_control_bundle,
    check_structure,
    run_preflight,
)
from app.domains.rendering.size_contract import SizeContract

CAMERA_XY: CameraXY = ((600.0, 600.0), (3000.0, 2400.0))


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]


def _room(
    room_id: str = "room-living",
    room_type: str = "living_room",
    polygon: list[Point2D] | None = None,
) -> RoomGeometry:
    return RoomGeometry(
        id=room_id,
        name="房间",
        room_type=room_type,
        area=None,
        polygon=polygon if polygon is not None else _rect(0.0, 0.0, 4200.0, 3600.0),
    )


def _spatial_model() -> SpatialModel:
    """两房间空间模型:客厅 + 卧室(双房间避免单房间回退干扰断言)。"""
    return SpatialModel(
        rooms=[_room(), _room("room-bedroom", "bedroom", _rect(4200.0, 0.0, 7800.0, 3000.0))],
        walls=[],
        openings=[],
        structural_elements=[],
    )


def _size_contract() -> SizeContract:
    """非方图契约:provider_input 与 requested_output 同宽高比(16:9)。"""
    return SizeContract(
        logical_viewport=(1280, 720),
        provider_input=(1280, 720),
        requested_output=(1920, 1080),
        resize_policy_version="resize-policy-v1",
    )


def _asset(
    role: str = "whitebox",
    delivery: str = DELIVERY_MODEL_INPUT,
    width: int = 1280,
    height: int = 720,
    map_id: str | None = None,
) -> ControlMapAsset:
    png_bytes = f"png-{role}-{width}x{height}".encode()
    return ControlMapAsset(
        map_id=map_id or role,
        role=role,
        delivery=delivery,
        png_bytes=png_bytes,
        width=width,
        height=height,
        content_hash=hashlib.sha256(png_bytes).hexdigest(),
    )


def _bundle(
    *maps: ControlMapAsset,
    output_size: tuple[int, int] = (1280, 720),
) -> ControlBundle:
    kwargs = {
        "schema_version": CONTROL_BUNDLE_SCHEMA_VERSION,
        "scene_spec_hash": "scene-hash",
        "camera_hash": "camera-hash",
        "layout_hash": "layout-hash",
        "output_size": output_size,
        "control_maps": maps,
    }
    return ControlBundle(
        **kwargs,
        bundle_hash=_derive_bundle_hash(**kwargs),
    )


def _default_bundle() -> ControlBundle:
    """合法基线:whitebox + semantic 双图,尺寸对齐 16:9 契约。"""
    return _bundle(_asset("whitebox"), _asset("semantic"))


def _v2_bundle(
    *roles: str,
    output_size: tuple[int, int] = (1280, 720),
) -> ControlBundle:
    maps = tuple(
        ControlMapAsset(
            map_id=role,
            role=role,
            delivery=DELIVERY_MODEL_INPUT,
            png_bytes=(data := f"png-v2-{role}".encode()),
            width=1280,
            height=720,
            content_hash=hashlib.sha256(data).hexdigest(),
        )
        for role in roles
    )
    kwargs = {
        "schema_version": CONTROL_BUNDLE_SCHEMA_VERSION,
        "scene_spec_hash": "scene-v2",
        "camera_hash": "camera-v2",
        "layout_hash": "layout-v2",
        "output_size": output_size,
        "control_maps": maps,
    }
    return ControlBundle(
        **kwargs,
        bundle_hash=_derive_bundle_hash(**kwargs),
    )


class TestPreflightResultShape:
    """结果对象自身的不变量:不可变、ok/失败两态字段互斥。"""

    def test_ok_result_has_no_failure_fields(self) -> None:
        result = PreflightResult(ok=True)
        assert result.ok is True
        assert result.failure_code is None
        assert result.failure_reason is None

    def test_failure_result_carries_code_and_reason(self) -> None:
        result = PreflightResult(
            ok=False,
            failure_code=error_codes.INPUT_CAMERA_INVALID,
            failure_reason="测试失败原因",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID
        assert result.failure_reason == "测试失败原因"

    def test_result_is_frozen(self) -> None:
        result = PreflightResult(ok=True)
        with pytest.raises(FrozenInstanceError):
            result.ok = False  # type: ignore[misc]


class TestCheckStructure:
    """结构语义校验:复用 structure_validation,旧码映射到新分组码。"""

    def test_valid_model_and_room_passes(self) -> None:
        result = check_structure(_spatial_model(), "room-living", "living_room")
        assert result.ok is True
        assert result.failure_code is None

    def test_no_valid_room_gives_input_structure_empty(self) -> None:
        model = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
        result = check_structure(model, None, "living_room")
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_STRUCTURE_EMPTY
        assert result.failure_reason

    def test_all_rooms_invalid_also_empty(self) -> None:
        # 构建后房间全被几何校验否掉 → 语义上同样是"无任何有效房间"
        model = SpatialModel(
            rooms=[_room(polygon=[Point2D(0.0, 0.0), Point2D(1.0, 1.0)])],
            walls=[],
            openings=[],
            structural_elements=[],
        )
        result = check_structure(model, None, "living_room")
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_STRUCTURE_EMPTY

    def test_target_room_missing_gives_room_missing(self) -> None:
        result = check_structure(_spatial_model(), "room-not-exist", "living_room")
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_STRUCTURE_ROOM_MISSING
        assert result.failure_reason and "room-not-exist" in result.failure_reason

    def test_target_room_invalid_geometry_gives_room_invalid(self) -> None:
        model = SpatialModel(
            rooms=[
                _room(),
                _room("room-bad", "bedroom", polygon=[Point2D(0.0, 0.0), Point2D(5.0, 5.0)]),
            ],
            walls=[],
            openings=[],
            structural_elements=[],
        )
        result = check_structure(model, "room-bad", "bedroom")
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_STRUCTURE_ROOM_INVALID
        assert result.failure_reason and "room-bad" in result.failure_reason


class TestCheckCamera:
    """机位校验:有限性 + MAX_COORD_MM 坐标界(与 structure_validation 同语义)。"""

    def test_valid_camera_passes(self) -> None:
        result = check_camera(CAMERA_XY, _room())
        assert result.ok is True
        assert result.failure_code is None

    def test_none_camera_rejected(self) -> None:
        result = check_camera(None, _room())
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID

    @pytest.mark.parametrize(
        "bad_point",
        [
            (float("nan"), 600.0),
            (600.0, float("inf")),
            (600.0, float("-inf")),
        ],
        ids=["nan-eye", "inf-target", "neg-inf-target"],
    )
    def test_non_finite_camera_rejected(self, bad_point: tuple[float, float]) -> None:
        camera: CameraXY = (bad_point, (3000.0, 2400.0))
        result = check_camera(camera, _room())
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID
        assert result.failure_reason

    def test_non_finite_eye_rejected(self) -> None:
        camera: CameraXY = ((600.0, 600.0), (float("nan"), 2400.0))
        result = check_camera(camera, _room())
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID

    def test_out_of_bounds_camera_rejected(self) -> None:
        camera: CameraXY = ((MAX_COORD_MM + 1.0, 600.0), (3000.0, 2400.0))
        result = check_camera(camera, _room())
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID

    def test_camera_at_bound_passes(self) -> None:
        # 边界值(恰好 MAX_COORD_MM)不拦:界是"荒谬坐标"阈值,本身仍合法
        camera: CameraXY = ((MAX_COORD_MM, 0.0), (-MAX_COORD_MM, 0.0))
        result = check_camera(camera, None)
        assert result.ok is True

    def test_camera_inside_room_passes(self) -> None:
        # eye/target 均在房间多边形内(含边界)→ 放行
        room = _room()  # (0,0)-(4200,3600) 矩形
        camera: CameraXY = ((400.0, 400.0), (4100.0, 3500.0))
        result = check_camera(camera, room)
        assert result.ok is True

    def test_camera_on_room_boundary_passes(self) -> None:
        # 边界上的点按"在内"处理(与 room_openings.point_in_polygon 同口径)
        room = _room()
        camera: CameraXY = ((0.0, 100.0), (4200.0, 100.0))
        result = check_camera(camera, room)
        assert result.ok is True

    def test_eye_outside_room_rejected(self) -> None:
        # 数值有限且未越 MAX_COORD_MM,但 eye 在目标房间外 → 硬失败,
        # 不让 camera_for_room 静默替换成启发式机位(§6.2「相机位于合法区域」)
        room = _room()
        camera: CameraXY = ((-500.0, -500.0), (2000.0, 1800.0))
        result = check_camera(camera, room)
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID
        assert result.failure_reason and "房间外" in result.failure_reason

    def test_target_outside_room_rejected(self) -> None:
        room = _room()
        camera: CameraXY = ((600.0, 600.0), (5000.0, 1800.0))
        result = check_camera(camera, room)
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID
        assert result.failure_reason and "target" in result.failure_reason

    def test_none_room_skips_polygon_check(self) -> None:
        # room=None(无目标房间上下文):只校验有限性与坐标界,不做房间区域判定
        camera: CameraXY = ((-500.0, -500.0), (2000.0, 1800.0))
        result = check_camera(camera, None)
        assert result.ok is True

    def test_degenerate_separation_rejected(self) -> None:
        # eye/target 间距 < 300mm(forward 退化)→ input_camera_invalid,
        # 与建单校验/perspective._MIN_OVERRIDE_SEPARATION_MM 同源同阈值
        room = _room()  # (0,0)-(4200,3600) 矩形,两点均在房内
        camera: CameraXY = ((600.0, 600.0), (700.0, 700.0))  # 间距约 141mm
        result = check_camera(camera, room)
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID
        assert result.failure_reason and "间距" in result.failure_reason

    def test_separation_exactly_at_threshold_passes(self) -> None:
        # 恰好 300mm 不拦(阈值语义 >=,与 perspective 的 < 判退同源)
        room = _room()
        camera: CameraXY = ((600.0, 600.0), (900.0, 600.0))  # 间距恰 300mm
        result = check_camera(camera, room)
        assert result.ok is True

    def test_degenerate_separation_rejected_without_room(self) -> None:
        # room=None 也拦退化间距(数值规则,不依赖房间几何)
        camera: CameraXY = ((600.0, 600.0), (600.0, 600.0))
        result = check_camera(camera, None)
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID


class TestCheckControlBundleSize:
    """尺寸契约:model_input 图必须逐像素等于 provider_input(宽高比一致性蕴含其中)。"""

    def test_matching_bundle_passes(self) -> None:
        result = check_control_bundle(_default_bundle(), _size_contract(), "ali_multimodal")
        assert result.ok is True
        assert result.failure_code is None

    def test_pixel_size_mismatch_rejected(self) -> None:
        bundle = _bundle(_asset("whitebox", width=640, height=640))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CONTROL_SIZE_MISMATCH
        assert result.failure_reason and "whitebox" in result.failure_reason

    def test_non_16_9_size_rejected_by_pixel_check(self) -> None:
        # 1280x960(4:3)与 provider_input(1280x720)逐像素不等 → 尺寸错配;
        # 像素相等已强制,宽高比偏差场景天然被同一校验覆盖,无需独立容差分支
        bundle = _bundle(_asset("whitebox", width=1280, height=960))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CONTROL_SIZE_MISMATCH

    def test_non_model_input_maps_skip_size_check(self) -> None:
        bundle = _bundle(
            _asset("whitebox"),
            _asset("semantic"),
            _asset("instance", delivery=DELIVERY_QUALITY_ONLY, width=64, height=64),
            _asset("depth", delivery=DELIVERY_ARCHIVE_ONLY, width=32, height=32),
        )
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is True

    def test_bundle_without_required_model_inputs_is_rejected(self) -> None:
        bundle = _bundle(_asset("depth", delivery=DELIVERY_QUALITY_ONLY, width=64, height=64))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.failure_code == error_codes.INPUT_CONTROL_BUNDLE_INVALID


class TestCheckControlBundleCapability:
    """能力矩阵:协议存在性、role 支持、多图配额。"""

    def test_unknown_protocol_rejected(self) -> None:
        result = check_control_bundle(_default_bundle(), _size_contract(), "no_such_protocol")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_PROTOCOL_UNKNOWN
        assert result.failure_reason and "no_such_protocol" in result.failure_reason

    def test_unsupported_role_rejected(self) -> None:
        # lineart 在全局词表内,但不在 ali_multimodal.roles
        bundle = _bundle(_asset("lineart"))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED
        assert result.failure_reason and "lineart" in result.failure_reason

    @pytest.mark.parametrize("role", ["lineart", "instance"])
    def test_undeclared_vocabulary_role_fail_closed(self, role: str) -> None:
        # fail-closed:lineart/instance 虽在 §7.2 词表内,但协议未声明
        # 支持 → 一律拦下,不做 role→信号类别的隐式映射(映射放行正是被修掉的缺陷)
        bundle = _bundle(_asset(role))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED
        assert result.failure_reason and role in result.failure_reason

    def test_style_reference_role_is_supported(self) -> None:
        bundle = _bundle(
            _asset("whitebox"),
            _asset("semantic"),
            _asset("style_ref"),
        )
        result = check_control_bundle(
            bundle,
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.ok is True

    def test_unknown_role_fail_closed(self) -> None:
        # 词表外的任意字符串同样被拦(无任何协议声明它)
        bundle = _bundle(_asset("hologram"))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED

    def test_multi_image_over_quota_rejected(self) -> None:
        # ali_multimodal max_control_images=9:10 张 model_input 超配额
        bundle = _bundle(*[_asset("whitebox") for _ in range(10)])
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_MULTI_IMAGE_UNSUPPORTED
        assert result.failure_reason

    def test_over_quota_blocked_by_count_gate(self) -> None:
        # 数量闸先于 role 判定:超 max_control_images=9 时整个 bundle 该协议都消化不了
        bundle = _bundle(
            *[
                ControlMapAsset(
                    map_id=f"whitebox-{index}",
                    role="whitebox",
                    delivery=DELIVERY_MODEL_INPUT,
                    png_bytes=b"png-whitebox",
                    width=1280,
                    height=720,
                    content_hash=f"hash-whitebox-{index}",
                )
                for index in range(10)
            ]
        )
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_MULTI_IMAGE_UNSUPPORTED

    def test_ali_whitebox_semantic_pair_passes(self) -> None:
        # wan2.7 实测消费 whitebox + semantic 双图(9 图配额内)→ 放行
        bundle = _bundle(_asset("whitebox"), _asset("semantic"))
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.ok is True

    def test_required_semantic_cannot_be_quality_only(self) -> None:
        bundle = _bundle(
            _asset("whitebox"),
            _asset("semantic", delivery=DELIVERY_QUALITY_ONLY),
        )
        result = check_control_bundle(bundle, _size_contract(), "ali_multimodal")
        assert result.failure_code == error_codes.INPUT_CONTROL_BUNDLE_INVALID

    def test_unknown_protocol_wins_over_role_mismatch(self) -> None:
        # 协议都不存在时无从谈 role 支持性:先报 protocol_unknown
        result = check_control_bundle(_default_bundle(), _size_contract(), "ghost")
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_PROTOCOL_UNKNOWN


class TestV2ControlBundleContract:
    def test_three_image_recipe_requires_edit_mode(self) -> None:
        bundle = _v2_bundle("whitebox", "semantic", "style_ref")
        result = check_control_bundle(
            bundle,
            _size_contract(),
            "ali_multimodal",
            render_mode="reference",
        )
        assert result.failure_code == (
            error_codes.CAPABILITY_STYLE_REFERENCE_REQUIRES_EDIT
        )

    def test_three_image_recipe_passes_in_edit_mode(self) -> None:
        result = check_control_bundle(
            _v2_bundle("whitebox", "semantic", "style_ref"),
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.ok is True

    def test_lone_depth_is_incomplete_recipe(self) -> None:
        # depth 已是 ali_multimodal 支持 role；单独出现仍缺 whitebox/semantic/normal/
        # silhouette，按不完整配方拦下，而不是 capability_control_role_unsupported。
        result = check_control_bundle(
            _bundle(_asset("depth")),
            _size_contract(),
            "ali_multimodal",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CONTROL_BUNDLE_INVALID

    def test_v7_geometry_recipe_passes_in_edit_mode(self) -> None:
        result = check_control_bundle(
            _v2_bundle(
                "whitebox",
                "semantic",
                "style_ref",
                "depth",
                "normal",
                "silhouette",
                "appearance_ref",
            ),
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.ok is True

    def test_incomplete_geometry_recipe_is_rejected(self) -> None:
        result = check_control_bundle(
            _v2_bundle("whitebox", "semantic", "depth"),
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.failure_code == error_codes.INPUT_CONTROL_BUNDLE_INVALID

    def test_wrong_role_order_fails_before_provider(self) -> None:
        result = check_control_bundle(
            _v2_bundle("semantic", "whitebox", "style_ref"),
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.failure_code == error_codes.INPUT_CONTROL_BUNDLE_INVALID

    def test_viewport_mismatch_has_stable_code(self) -> None:
        result = check_control_bundle(
            _v2_bundle("whitebox", "semantic", output_size=(720, 1280)),
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.failure_code == error_codes.INPUT_VIEWPORT_MISMATCH

    def test_content_hash_mismatch_has_stable_code(self) -> None:
        bundle = _v2_bundle("whitebox", "semantic")
        bad_asset = bundle.control_maps[0]
        bad_maps = (
            ControlMapAsset(
                map_id=bad_asset.map_id,
                role=bad_asset.role,
                delivery=bad_asset.delivery,
                png_bytes=b"tampered",
                width=bad_asset.width,
                height=bad_asset.height,
                content_hash=bad_asset.content_hash,
            ),
            bundle.control_maps[1],
        )
        tampered = ControlBundle(
            schema_version=bundle.schema_version,
            scene_spec_hash=bundle.scene_spec_hash,
            camera_hash=bundle.camera_hash,
            layout_hash=bundle.layout_hash,
            output_size=bundle.output_size,
            control_maps=bad_maps,
            bundle_hash=bundle.bundle_hash,
        )
        result = check_control_bundle(
            tampered,
            _size_contract(),
            "ali_multimodal",
            render_mode="edit",
        )
        assert result.failure_code == error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH


class TestRunPreflight:
    """组合校验:按 结构 → 相机 → 控制包 顺序,首个失败短路。"""

    def test_all_pass(self) -> None:
        result = run_preflight(
            _spatial_model(),
            "room-living",
            "living_room",
            CAMERA_XY,
            _default_bundle(),
            _size_contract(),
            "ali_multimodal",
        )
        assert result.ok is True
        assert result.failure_code is None
        assert result.failure_reason is None

    def test_structure_failure_short_circuits(self) -> None:
        # 结构失败 + 相机越界 + 协议未知 同时存在:只报最先的结构错误
        bad_model = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
        bad_camera: CameraXY = ((float("nan"), 0.0), (0.0, 0.0))
        result = run_preflight(
            bad_model,
            "room-living",
            "living_room",
            bad_camera,
            _default_bundle(),
            _size_contract(),
            "no_such_protocol",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_STRUCTURE_EMPTY

    def test_camera_failure_short_circuits_before_bundle(self) -> None:
        # 结构通过、相机失败、控制包也有问题:报相机错误
        bad_camera: CameraXY = ((MAX_COORD_MM * 2.0, 0.0), (0.0, 0.0))
        result = run_preflight(
            _spatial_model(),
            "room-living",
            "living_room",
            bad_camera,
            _default_bundle(),
            _size_contract(),
            "no_such_protocol",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID

    def test_camera_outside_room_short_circuits_before_bundle(self) -> None:
        # 数值有限但 eye 在目标房间外:结构通过后报相机错误,不走到控制包
        outside_camera: CameraXY = ((-500.0, -500.0), (2000.0, 1800.0))
        result = run_preflight(
            _spatial_model(),
            "room-living",
            "living_room",
            outside_camera,
            _default_bundle(),
            _size_contract(),
            "no_such_protocol",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID

    def test_bundle_failure_reported_when_earlier_checks_pass(self) -> None:
        result = run_preflight(
            _spatial_model(),
            "room-living",
            "living_room",
            CAMERA_XY,
            _default_bundle(),
            _size_contract(),
            "no_such_protocol",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.CAPABILITY_PROTOCOL_UNKNOWN

    def test_camera_check_needs_target_room(self) -> None:
        # 目标房间缺失时相机校验拿不到房间也无妨:结构已先短路,不会走到相机
        result = run_preflight(
            _spatial_model(),
            "room-not-exist",
            "living_room",
            CAMERA_XY,
            _default_bundle(),
            _size_contract(),
            "ali_multimodal",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_STRUCTURE_ROOM_MISSING

    def test_none_camera_is_rejected(self) -> None:
        result = run_preflight(
            _spatial_model(),
            "room-living",
            "living_room",
            None,
            _default_bundle(),
            _size_contract(),
            "ali_multimodal",
        )
        assert result.ok is False
        assert result.failure_code == error_codes.INPUT_CAMERA_INVALID
