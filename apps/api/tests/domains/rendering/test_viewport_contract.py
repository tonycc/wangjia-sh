import pytest

from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.viewport_contract import (
    CameraViewportContractV2,
    build_camera_viewport_contract,
    camera_viewport_hash,
    render_size_contract,
    validate_camera_viewport_contract,
)


def _hash_fixture() -> CameraViewportContractV2:
    return CameraViewportContractV2(
        camera_preset_id="system-best-v2:r1:layout-3",
        camera_hash="",
        eye_mm={"x": 500.125, "y": 1500, "z": 3500.5},
        target_mm={"x": 2500, "y": 1200, "z": 2000},
        fov_horizontal_deg=60,
        near_mm=50,
        far_mm=50000,
        logical_viewport={"width": 960, "height": 1280},
        provider_input={"width": 960, "height": 1280},
        requested_output={"width": 960, "height": 1280},
        display_size={"width": 750, "height": 1000},
        resize_policy_version="resize-policy-v1",
        structure_hash="a" * 64,
        layout_revision=3,
    )


def test_camera_viewport_hash_matches_cross_runtime_vector() -> None:
    contract = _hash_fixture()

    assert camera_viewport_hash(contract) == (
        "7bc38b63a4c85887b90a119b0b098e66"
        "b2d7868f1e18711c508fb6b222289d64"
    )

    validated = contract.model_copy(
        update={"camera_hash": camera_viewport_hash(contract)}
    )
    validate_camera_viewport_contract(validated)


def test_camera_viewport_hash_changes_with_camera_or_layout_revision() -> None:
    contract = _hash_fixture()
    first = camera_viewport_hash(contract)

    moved = contract.model_copy(
        update={
            "eye_mm": contract.eye_mm.model_copy(
                update={"x": contract.eye_mm.x + 1}
            )
        }
    )
    revised = contract.model_copy(update={"layout_revision": 4})

    assert camera_viewport_hash(moved) != first
    assert camera_viewport_hash(revised) != first


@pytest.mark.parametrize(
    ("room_label", "width_mm", "depth_mm"),
    [
        ("主卧", 4200, 3600),
        ("客餐厅", 6500, 4200),
        ("卫生间", 2800, 2200),
        ("窄长空间", 1800, 5200),
    ],
)
def test_standard_viewport_is_portrait_three_by_four_without_crop(
    room_label: str,
    width_mm: float,
    depth_mm: float,
) -> None:
    room = RoomGeometry(
        id=f"room-{room_label}",
        name=room_label,
        room_type=room_label,
        area=width_mm * depth_mm / 1_000_000,
        polygon=[
            Point2D(0, 0),
            Point2D(width_mm, 0),
            Point2D(width_mm, depth_mm),
            Point2D(0, depth_mm),
        ],
    )
    model = SpatialModel(
        rooms=[room],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    layout = FurnitureLayout(
        room_id=room.id,
        items=[],
        structure_hash="b" * 64,
        origin_world_x=0,
        origin_world_y=0,
    )

    viewport = build_camera_viewport_contract(
        room=room,
        spatial_model=model,
        layout=layout,
        structure_hash=layout.structure_hash,
        layout_revision=0,
        camera_preset_id=f"user-selected-v1:{room.id}",
        camera_xy=(
            (width_mm * 0.2, depth_mm * 0.2),
            (width_mm * 0.7, depth_mm * 0.7),
        ),
        eye_height_mm=1600,
        target_height_mm=1000,
        fov_horizontal_deg=65,
    )

    assert render_size_contract().requested_output == (960, 1280)
    assert viewport.logical_viewport.model_dump() == {"width": 960, "height": 1280}
    assert viewport.provider_input.model_dump() == {"width": 960, "height": 1280}
    assert viewport.requested_output.model_dump() == {"width": 960, "height": 1280}
    assert viewport.display_size.model_dump() == {"width": 750, "height": 1000}
    assert viewport.crop_policy == "none"
    validate_camera_viewport_contract(viewport)
