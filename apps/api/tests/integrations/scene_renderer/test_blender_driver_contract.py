"""Blender driver contract helpers that do not require Blender runtime."""

from __future__ import annotations

from app.integrations.scene_renderer import blender_driver


class _Matrix4:
    def __init__(self, rows):
        self.rows = tuple(tuple(float(value) for value in row) for row in rows)

    def __matmul__(self, other: _Matrix4) -> _Matrix4:
        return _Matrix4(
            [
                [
                    sum(self.rows[row][k] * other.rows[k][col] for k in range(4))
                    for col in range(4)
                ]
                for row in range(4)
            ]
        )

    def inverted(self) -> _Matrix4:
        work = [
            list(row) + [1.0 if row_index == col else 0.0 for col in range(4)]
            for row_index, row in enumerate(self.rows)
        ]
        for pivot in range(4):
            if work[pivot][pivot] == 0:
                swap = next(row for row in range(pivot + 1, 4) if work[row][pivot] != 0)
                work[pivot], work[swap] = work[swap], work[pivot]
            factor = work[pivot][pivot]
            assert factor != 0
            work[pivot] = [value / factor for value in work[pivot]]
            for row in range(4):
                if row == pivot:
                    continue
                scale = work[row][pivot]
                work[row] = [
                    value - scale * work[pivot][col]
                    for col, value in enumerate(work[row])
                ]
        return _Matrix4([row[4:] for row in work])


def test_source_identity_matrix_stays_identity_after_blender_import_frame() -> None:
    identity = [
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]

    transformed = blender_driver._matrix_to_blender(identity, _Matrix4)

    assert transformed.rows == (
        (1.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )


def test_structure_object_names_map_to_package_semantic_ids() -> None:
    assert blender_driver._semantic_for_object_name("wall:room-living:wall-0:0:0") == (
        "room-living:wall-0"
    )
    assert blender_driver._semantic_for_object_name("structure:pillar-1") == "pillar-1"


def test_blender_camera_frame_is_reordered_for_screen_rasterization() -> None:
    # Blender Camera.view_frame(): top-right, bottom-right, bottom-left, top-left.
    frame = ("top-right", "bottom-right", "bottom-left", "top-left")

    assert blender_driver._ordered_camera_frame(frame) == (
        "bottom-left",
        "bottom-right",
        "top-right",
        "top-left",
    )


def test_package_tone_mapping_and_light_temperature_are_deterministic() -> None:
    assert blender_driver._view_transform_for_tone_mapping("aces") == "AgX"
    assert blender_driver._view_transform_for_tone_mapping("filmic") == "Filmic"
    red, green, blue = blender_driver._kelvin_to_rgb(4000.0)
    assert red == 1.0
    assert 0.75 < green < 0.85
    assert 0.60 < blue < 0.70
