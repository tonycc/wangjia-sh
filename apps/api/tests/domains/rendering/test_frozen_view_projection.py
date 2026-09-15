"""冻结机位在 Prompt、控制图与 Q3 投影中的一致性回归。"""

import math
from dataclasses import replace

import pytest

from app.domains.rendering.control_bundle import ControlBundle, build_control_bundle
from app.domains.rendering.control_maps import OpeningGeometry, Point2D
from app.domains.rendering.instance_map import render_instance_map
from app.domains.rendering.perspective import visible_openings
from app.domains.rendering.semantic_expectation import (
    SemanticExpectationBuildError,
    build_semantic_expectation,
)
from app.domains.rendering.semantic_map import (
    PALETTE,
    build_semantic_canvas,
    control_camera_for_room,
)
from app.domains.rendering.size_contract import SizeContract
from app.domains.rendering.viewport_contract import build_camera_viewport_contract
from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from tests.domains.scenes.conftest import (
    current_v2_contract,
    rect_room,
    rect_spatial_model,
    sample_layout,
)


def _input(case: str) -> SceneSpecBuildInput:
    if case == "default":
        # roomDefaultRenderCamera 对 2m × 2m 空房的真实输出，无需手动改动相机。
        room = rect_room(w=2000, d=2000)
        camera_xy = ((1500.0, 1500.0), (240.0, 240.0))
        eye_height, target_height, fov = 1400.0, 1020.0, 60.0
        window_points = [Point2D(0, 1200), Point2D(0, 1400)]
        host = "wall-w"
    else:
        room = rect_room(w=4000, d=3000)
        camera_xy = ((1500.0, 1500.0), (1800.0, 1500.0))
        eye_height, target_height, fov = (
            (2300.0, 300.0, 50.0) if case == "look_down" else (1200.0, 1200.0, 50.0)
        )
        window_points = [Point2D(4000, 1000), Point2D(4000, 2000)]
        host = "wall-e"
    model = replace(
        rect_spatial_model(room=room),
        structural_elements=[],
        openings=[OpeningGeometry(
            id="window", kind="window", points=window_points, host_ids=[host],
            sill_mm=1000, head_mm=2200,
        )],
    )
    layout = sample_layout(room, items=[])
    viewport = build_camera_viewport_contract(
        room=room,
        spatial_model=model,
        layout=layout,
        structure_hash=layout.structure_hash,
        layout_revision=0,
        camera_preset_id="user-selected",
        camera_xy=camera_xy,
        eye_height_mm=eye_height,
        target_height_mm=target_height,
        fov_horizontal_deg=fov,
    )
    return SceneSpecBuildInput(
        structure_snapshot_id="snap",
        structure_hash=layout.structure_hash,
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        camera_xy=camera_xy,
        viewport_contract=viewport,
    )


def _render_parameters(inp: SceneSpecBuildInput) -> dict:
    viewport = inp.viewport_contract
    assert viewport is not None
    return {
        "camera_xy": viewport.camera_xy,
        "camera_eye_height_m": viewport.eye_mm.y / 1000,
        "camera_target_height_m": viewport.target_mm.y / 1000,
        "camera_fov_horizontal_deg": viewport.fov_horizontal_deg,
    }


def _camera(inp: SceneSpecBuildInput, size: tuple[int, int]):
    params = _render_parameters(inp)
    return control_camera_for_room(
        inp.spatial_model.rooms[0], *size,
        camera_xy=params["camera_xy"],
        eye_height_m=params["camera_eye_height_m"],
        target_height_m=params["camera_target_height_m"],
        fov_horizontal_deg=params["camera_fov_horizontal_deg"],
    )


def _forbid_derived_camera(*_args, **_kwargs):
    raise AssertionError("冻结主链不得重新推导相机")


@pytest.mark.parametrize("case", ["default", "look_down", "horizontal"])
def test_frozen_prompt_and_semantic_agree_on_visible_window(case: str, monkeypatch) -> None:
    inp = _input(case)
    monkeypatch.setattr(
        "app.domains.rendering.perspective.camera_for_room", _forbid_derived_camera,
    )
    spec = build_scene_spec_v2(
        inp, input_contract=current_v2_contract(inp), style_name="现代简约", room_type="客厅",
    )

    assert ("当前视角范围内没有可见窗户" in spec.design.frozen_prompt) == (
        case != "horizontal"
    )
    # 缩小同一 3:4 画幅做像素校验，不改变冻结 FOV 或眼高。
    canvas = build_semantic_canvas(
        inp.spatial_model, "客厅", 120, 160,
        room_id=inp.target_room_id, **_render_parameters(inp),
    )
    assert canvas is not None
    has_window_pixels = any(
        tuple(canvas.pixels[index:index + 3]) == PALETTE["window"]
        for index in range(0, len(canvas.pixels), 3)
    )
    assert has_window_pixels == (case == "horizontal")


@pytest.mark.parametrize("case", ["default", "look_down", "horizontal"])
@pytest.mark.parametrize("size", [(96, 128), (192, 256), (128, 96)])
def test_q3_uses_frozen_camera_for_openings_and_horizon(case: str, size, monkeypatch) -> None:
    inp = _input(case)
    params = _render_parameters(inp)
    room = inp.spatial_model.rooms[0]
    camera = _camera(inp, size)
    monkeypatch.setattr(
        "app.domains.rendering.perspective.camera_for_room", _forbid_derived_camera,
    )
    monkeypatch.setattr(
        "app.domains.rendering.semantic_expectation.camera_for_room", _forbid_derived_camera,
    )
    bundle = build_control_bundle(
        inp.spatial_model, "客厅",
        SizeContract(
            logical_viewport=size, provider_input=size, requested_output=size,
            resize_policy_version="resize-policy-v1",
        ),
        room_id=room.id, furniture_layout=inp.furniture_layout,
        scene_spec_hash="a" * 64, camera_hash="b" * 64, layout_hash="c" * 64,
        **params,
    )
    instance = render_instance_map(
        inp.spatial_model, "客厅", inp.furniture_layout, *size, room_id=room.id, **params,
    )
    assert instance is not None
    expectation = build_semantic_expectation(
        spatial_model=inp.spatial_model, room_type="客厅", room_id=room.id,
        furniture_layout=inp.furniture_layout, control_bundle=bundle, instance_map=instance,
        camera_xy=inp.camera_xy, camera=camera,
    )

    assert bool(expectation.visible_openings) == (case == "horizontal")
    horizontal_distance = math.hypot(
        camera.target[0] - camera.eye[0], camera.target[2] - camera.eye[2],
    )
    pitch_tangent = (camera.eye[1] - camera.target[1]) / horizontal_distance
    expected_horizon = max(0.0, min(
        1.0, 0.5 - pitch_tangent * (size[0] / size[1]) / (2 * math.tan(
            camera.fov_horizontal_rad / 2,
        )),
    ))
    assert expectation.camera.horizon == pytest.approx(expected_horizon, abs=1 / size[1])
    projected = visible_openings(
        inp.spatial_model, room, *size, camera=camera,
    )
    assert [opening.bbox for opening in expectation.visible_openings] == [
        opening.bbox for opening in projected
    ]
    mismatched_camera = replace(camera, width=size[0] + 1)
    with pytest.raises(SemanticExpectationBuildError, match="camera dimensions"):
        build_semantic_expectation(
            spatial_model=inp.spatial_model, room_type="客厅", room_id=room.id,
            furniture_layout=inp.furniture_layout, control_bundle=bundle, instance_map=instance,
            camera_xy=inp.camera_xy, camera=mismatched_camera,
        )
    with pytest.raises(ValueError, match="画幅"):
        visible_openings(inp.spatial_model, room, *size, camera=mismatched_camera)


def test_q3_fallback_hash_includes_full_explicit_camera() -> None:
    inp = _input("horizontal")
    size = (96, 128)
    camera = _camera(inp, size)
    instance = render_instance_map(
        inp.spatial_model, "客厅", inp.furniture_layout, *size,
        room_id=inp.target_room_id, **_render_parameters(inp),
    )
    assert instance is not None
    bundle = ControlBundle(
        schema_version="control-bundle-v3", scene_spec_hash="a" * 64,
        camera_hash="", layout_hash="c" * 64, output_size=size,
        control_maps=(), bundle_hash="d" * 64,
    )
    cameras = [
        camera,
        replace(camera, eye=(camera.eye[0], 1.8, camera.eye[2])),
        replace(camera, target=(camera.target[0], 0.5, camera.target[2])),
        replace(camera, fov_horizontal_rad=math.radians(74)),
    ]
    hashes = {
        build_semantic_expectation(
            spatial_model=inp.spatial_model, room_type="客厅", room_id=inp.target_room_id,
            furniture_layout=inp.furniture_layout, control_bundle=bundle, instance_map=instance,
            camera_xy=inp.camera_xy, camera=value,
        ).input_hashes["camera_hash"]
        for value in cameras
    }
    assert len(hashes) == len(cameras)
