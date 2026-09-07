"""SceneSpec 校验：非法坐标、尺寸、hash、相机与来源。"""

from __future__ import annotations

import math

import pytest

from app.domains.rendering.control_maps import Point2D, StructuralElementGeometry
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.rendering.placement_rules import PlacementEvidence, resolve_item_placement
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec
from tests.domains.scenes.conftest import rect_room, rect_spatial_model, sample_layout


def _valid_spec(**kwargs):
    room = rect_room()
    return build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room),
            **kwargs,
        )
    )


def test_validate_accepts_builder_output() -> None:
    spec = _valid_spec()
    validate_scene_spec(spec)  # 不应抛


def test_scene_spec_rejects_tabletop_item_without_horizontal_support() -> None:
    room = rect_room()
    support = resolve_item_placement(
        FurnitureItem(
            slot_id=f"{room.id}:fixture:0",
            name="书桌",
            role="fixture",
            x_mm=1000,
            y_mm=1000,
            width_mm=500,
            depth_mm=500,
            height_mm=750,
            orientation_deg=0,
            required_category="desk",
        ),
        PlacementEvidence(
            mounting_mode="floor",
            confirmed_conditions=frozenset({"user_clearance", "passage_clearance"}),
        ),
    )
    lamp = resolve_item_placement(
        FurnitureItem(
            slot_id=f"{room.id}:fixture:1",
            name="台灯",
            role="fixture",
            x_mm=1250,
            y_mm=1000,
            width_mm=500,
            depth_mm=500,
            height_mm=300,
            orientation_deg=0,
            required_category="table_lamp",
        ),
        PlacementEvidence(
            installation_confirmed=True,
            support_slot_id=support.slot_id,
            support_top_elevation_mm=750,
        ),
    )

    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=rect_spatial_model(room=room),
                target_room_id=room.id,
                furniture_layout=sample_layout(room, items=[support, lamp]),
            )
        )

    assert exc.value.code == "invalid_placement_support"


def test_non_finite_furniture_coordinate_rejected() -> None:
    room = rect_room()
    items = [
        FurnitureItem(
            slot_id=f"{room.id}:primary:0",
            name="沙发",
            role="primary",
            x_mm=math.nan,
            y_mm=1000,
            width_mm=2200,
            depth_mm=900,
            height_mm=800,
            orientation_deg=90,
        )
    ]
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=rect_spatial_model(room=room),
                target_room_id=room.id,
                furniture_layout=sample_layout(room, items=items),
            )
        )
    assert exc.value.code == "non_finite_coordinate"


def test_non_positive_dimension_rejected() -> None:
    room = rect_room()
    items = [
        FurnitureItem(
            slot_id=f"{room.id}:primary:0",
            name="沙发",
            role="primary",
            x_mm=2000,
            y_mm=1000,
            width_mm=0,
            depth_mm=900,
            height_mm=800,
            orientation_deg=90,
        )
    ]
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=rect_spatial_model(room=room),
                target_room_id=room.id,
                furniture_layout=sample_layout(room, items=items),
            )
        )
    assert exc.value.code == "non_positive_dimension"


def test_duplicate_slot_id_rejected() -> None:
    room = rect_room()
    item = FurnitureItem(
        slot_id="dup",
        name="沙发",
        role="primary",
        x_mm=2000,
        y_mm=1000,
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        orientation_deg=90,
    )
    dup = FurnitureItem(
        slot_id="dup",
        name="茶几",
        role="central",
        x_mm=2000,
        y_mm=1800,
        width_mm=1200,
        depth_mm=600,
        height_mm=450,
        orientation_deg=90,
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=rect_spatial_model(room=room),
                target_room_id=room.id,
                furniture_layout=sample_layout(room, items=[item, dup]),
            )
        )
    assert exc.value.code == "duplicate_slot_id"


def test_coinciding_camera_rejected_via_manual_mutation() -> None:
    spec = _valid_spec()
    eye = spec.presentation.camera.eye_mm
    broken = spec.model_copy(
        update={
            "presentation": spec.presentation.model_copy(
                update={
                    "camera": spec.presentation.camera.model_copy(
                        update={
                            "target_mm": eye.model_copy(),
                            "plan_target": spec.presentation.camera.plan_eye.model_copy(),
                        }
                    )
                }
            ),
            "metadata": spec.metadata.model_copy(update={"content_hash": None}),
        }
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken)
    assert exc.value.code == "invalid_camera"


def test_near_far_order_rejected() -> None:
    spec = _valid_spec()
    cam = spec.presentation.camera
    broken = spec.model_copy(
        update={
            "presentation": spec.presentation.model_copy(
                update={
                    "camera": cam.model_copy(
                        update={
                            "near_mm": cam.near_mm.model_copy(update={"value": 9000}),
                            "far_mm": cam.far_mm.model_copy(update={"value": 100}),
                        }
                    )
                }
            )
        }
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken)
    assert exc.value.code == "invalid_camera_clip"


def test_missing_rule_version_rejected() -> None:
    spec = _valid_spec()
    broken = spec.model_copy(
        update={
            "assumptions": spec.assumptions.model_copy(
                update={
                    "ceiling_height_mm": spec.assumptions.ceiling_height_mm.model_copy(
                        update={"rule_version": ""}
                    )
                }
            )
        }
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken)
    assert exc.value.code == "missing_rule_version"


def test_default_vs_snapshot_sources_differ() -> None:
    spec = _valid_spec()
    assert spec.assumptions.ceiling_height_mm.source == ValueSource.SYSTEM_DEFAULT
    wall = next(w for w in spec.structure.walls if w.thickness_mm is not None)
    assert wall.thickness_mm.source == ValueSource.SOURCE_SNAPSHOT
    assert wall.thickness_mm.source != spec.assumptions.ceiling_height_mm.source


def test_tampered_content_hash_rejected() -> None:
    spec = _valid_spec()
    broken = spec.model_copy(
        update={
            "metadata": spec.metadata.model_copy(update={"content_hash": "deadbeef" * 8})
        }
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken)
    assert exc.value.code == "content_hash_mismatch"


def test_duplicate_wall_id_rejected() -> None:
    room = rect_room()
    model = rect_spatial_model(room=room)
    dup_walls = list(model.walls) + [
        type(model.walls[0])(
            id=model.walls[0].id,
            curve_type=model.walls[0].curve_type,
            points=list(model.walls[0].points),
            thickness=model.walls[0].thickness,
        )
    ]
    model = type(model)(
        rooms=model.rooms,
        walls=dup_walls,
        openings=model.openings,
        structural_elements=model.structural_elements,
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=model,
                target_room_id=room.id,
                furniture_layout=sample_layout(room),
            )
        )
    assert exc.value.code == "duplicate_wall_id"


def test_duplicate_opening_and_element_ids_rejected() -> None:
    room = rect_room()
    model = rect_spatial_model(room=room)
    openings = list(model.openings) + [
        type(model.openings[0])(
            id=model.openings[0].id,
            kind=model.openings[0].kind,
            points=list(model.openings[0].points),
            host_ids=list(model.openings[0].host_ids),
        )
    ]
    model_dup_opening = type(model)(
        rooms=model.rooms,
        walls=model.walls,
        openings=openings,
        structural_elements=model.structural_elements,
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=model_dup_opening,
                target_room_id=room.id,
                furniture_layout=sample_layout(room),
            )
        )
    assert exc.value.code == "duplicate_opening_id"

    elements = list(model.structural_elements) + [
        StructuralElementGeometry(
            id=model.structural_elements[0].id,
            kind="pillar",
            polygon=[Point2D(0, 0), Point2D(1, 0), Point2D(1, 1)],
        )
    ]
    model_dup_el = type(model)(
        rooms=model.rooms,
        walls=model.walls,
        openings=model.openings,
        structural_elements=elements,
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=model_dup_el,
                target_room_id=room.id,
                furniture_layout=sample_layout(room),
            )
        )
    assert exc.value.code == "duplicate_structural_element_id"


def test_structural_element_non_finite_rejected() -> None:
    room = rect_room()
    model = rect_spatial_model(room=room)
    model = type(model)(
        rooms=model.rooms,
        walls=model.walls,
        openings=model.openings,
        structural_elements=[
            StructuralElementGeometry(
                id="bad-pillar",
                kind="pillar",
                polygon=[
                    Point2D(math.nan, 0),
                    Point2D(100, 0),
                    Point2D(100, 100),
                ],
            )
        ],
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=model,
                target_room_id=room.id,
                furniture_layout=sample_layout(room),
            )
        )
    assert exc.value.code == "non_finite_coordinate"


def test_canonical_rules_version_and_rule_versions_enforced() -> None:
    from app.domains.scenes.canonical import with_content_hash

    spec = _valid_spec()
    broken_version = with_content_hash(
        spec.model_copy(
            update={
                "metadata": spec.metadata.model_copy(
                    update={
                        "canonical_rules_version": "scene-canonical-v999",
                        "content_hash": None,
                    }
                )
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken_version)
    assert exc.value.code == "unsupported_canonical_rules_version"

    broken_rules = with_content_hash(
        spec.model_copy(
            update={
                "metadata": spec.metadata.model_copy(
                    update={"rule_versions": {}, "content_hash": None}
                )
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken_rules)
    assert exc.value.code == "invalid_rule_versions"


def test_duplicate_expression_consistency_rejected() -> None:
    from app.domains.scenes.canonical import with_content_hash

    spec = _valid_spec()

    rev_broken = with_content_hash(
        spec.model_copy(
            update={
                "metadata": spec.metadata.model_copy(
                    update={
                        "layout_revision": spec.metadata.layout_revision + 1,
                        "content_hash": None,
                    }
                )
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(rev_broken)
    assert exc.value.code == "layout_revision_mismatch"

    item = spec.design.furniture_instances[0]
    items = [
        (
            item.model_copy(update={"world_x_mm": item.world_x_mm + 50.0})
            if i.slot_id == item.slot_id
            else i
        )
        for i in spec.design.furniture_instances
    ]
    world_broken = with_content_hash(
        spec.model_copy(
            update={
                "design": spec.design.model_copy(update={"furniture_instances": items}),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(world_broken)
    assert exc.value.code == "furniture_world_local_mismatch"

    cam = spec.presentation.camera
    cam_broken = with_content_hash(
        spec.model_copy(
            update={
                "presentation": spec.presentation.model_copy(
                    update={
                        "camera": cam.model_copy(
                            update={
                                "plan_eye": cam.plan_eye.model_copy(
                                    update={"x": cam.plan_eye.x + 100.0}
                                )
                            }
                        )
                    }
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(cam_broken)
    assert exc.value.code == "camera_plan_world_mismatch"


def test_approx_eq_accepts_eps_boundary_float_noise() -> None:
    """真实户型常见：local+origin 与 world 差约 1e-3，binary float 略超 eps。"""
    from app.domains.scenes.validation import _approx_eq

    assert _approx_eq(2477.011, 2477.012)
    assert not _approx_eq(2477.011, 2477.013)


def test_opening_head_above_wall_rejected_even_if_below_ceiling() -> None:
    """墙高 2000、开口上沿 2100、吊顶 2800 必须拒绝（不能只跟吊顶比）。"""
    from app.domains.scenes.canonical import with_content_hash

    spec = _valid_spec()
    opening = spec.structure.openings[0]
    openings = [
        (
            opening.model_copy(
                update={
                    "vertical_range": opening.vertical_range.model_copy(
                        update={
                            "sill_mm": opening.vertical_range.sill_mm.model_copy(
                                update={"value": 0.0}
                            ),
                            "head_mm": opening.vertical_range.head_mm.model_copy(
                                update={"value": 2100.0}
                            ),
                        }
                    )
                }
            )
            if o.id == opening.id
            else o
        )
        for o in spec.structure.openings
    ]
    broken = with_content_hash(
        spec.model_copy(
            update={
                "structure": spec.structure.model_copy(
                    update={
                        "ceiling_height_mm": spec.structure.ceiling_height_mm.model_copy(
                            update={"value": 2800.0}
                        ),
                        "wall_height_mm": spec.structure.wall_height_mm.model_copy(
                            update={"value": 2000.0}
                        ),
                        "openings": openings,
                    }
                ),
                "assumptions": spec.assumptions.model_copy(
                    update={
                        "ceiling_height_mm": spec.assumptions.ceiling_height_mm.model_copy(
                            update={"value": 2800.0}
                        ),
                        "wall_height_mm": spec.assumptions.wall_height_mm.model_copy(
                            update={"value": 2000.0}
                        ),
                    }
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken)
    assert exc.value.code == "opening_above_wall"


def test_negative_wall_height_and_inverted_opening_rejected() -> None:
    from app.domains.scenes.canonical import with_content_hash

    spec = _valid_spec()
    neg_wall = with_content_hash(
        spec.model_copy(
            update={
                "structure": spec.structure.model_copy(
                    update={
                        "wall_height_mm": spec.structure.wall_height_mm.model_copy(
                            update={"value": -100.0}
                        )
                    }
                ),
                "assumptions": spec.assumptions.model_copy(
                    update={
                        "wall_height_mm": spec.assumptions.wall_height_mm.model_copy(
                            update={"value": -100.0}
                        )
                    }
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(neg_wall)
    assert exc.value.code == "non_positive_dimension"

    opening = spec.structure.openings[0]
    openings = [
        (
            opening.model_copy(
                update={
                    "vertical_range": opening.vertical_range.model_copy(
                        update={
                            "sill_mm": opening.vertical_range.sill_mm.model_copy(
                                update={"value": 2200.0}
                            ),
                            "head_mm": opening.vertical_range.head_mm.model_copy(
                                update={"value": 900.0}
                            ),
                        }
                    )
                }
            )
            if o.id == opening.id
            else o
        )
        for o in spec.structure.openings
    ]
    inverted = with_content_hash(
        spec.model_copy(
            update={
                "structure": spec.structure.model_copy(update={"openings": openings}),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(inverted)
    assert exc.value.code == "invalid_opening_vertical_range"


def test_invalid_camera_fov_up_and_eye_height_rejected() -> None:
    from app.domains.scenes.canonical import with_content_hash
    from app.domains.scenes.schemas import PlanPointMm, Vec3Mm

    spec = _valid_spec()
    cam = spec.presentation.camera

    fov_broken = with_content_hash(
        spec.model_copy(
            update={
                "presentation": spec.presentation.model_copy(
                    update={
                        "camera": cam.model_copy(
                            update={
                                "fov_horizontal_deg": cam.fov_horizontal_deg.model_copy(
                                    update={"value": 200.0}
                                )
                            }
                        )
                    }
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(fov_broken)
    assert exc.value.code == "invalid_fov"

    up_broken = with_content_hash(
        spec.model_copy(
            update={
                "presentation": spec.presentation.model_copy(
                    update={
                        "camera": cam.model_copy(
                            update={"up": Vec3Mm(x=0.0, y=0.0, z=0.0)}
                        )
                    }
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(up_broken)
    assert exc.value.code == "invalid_camera_up"

    # 视线沿 +X，up 也沿 +X → 平行，look-at 基退化
    parallel_cam = cam.model_copy(
        update={
            "eye_mm": Vec3Mm(x=0.0, y=1500.0, z=0.0),
            "target_mm": Vec3Mm(x=1000.0, y=1500.0, z=0.0),
            "plan_eye": PlanPointMm(x=0.0, y=0.0),
            "plan_target": PlanPointMm(x=1000.0, y=0.0),
            "up": Vec3Mm(x=1.0, y=0.0, z=0.0),
            "eye_height_mm": cam.eye_height_mm.model_copy(update={"value": 1500.0}),
            "target_height_mm": cam.target_height_mm.model_copy(update={"value": 1500.0}),
        }
    )
    parallel_broken = with_content_hash(
        spec.model_copy(
            update={
                "presentation": spec.presentation.model_copy(
                    update={"camera": parallel_cam}
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(parallel_broken)
    assert exc.value.code == "camera_up_parallel_to_view"

    height_broken = with_content_hash(
        spec.model_copy(
            update={
                "presentation": spec.presentation.model_copy(
                    update={
                        "camera": cam.model_copy(
                            update={
                                "eye_height_mm": cam.eye_height_mm.model_copy(
                                    update={"value": float(cam.eye_mm.y) + 250.0}
                                )
                            }
                        )
                    }
                ),
                "metadata": spec.metadata.model_copy(update={"content_hash": None}),
            }
        )
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(height_broken)
    assert exc.value.code == "camera_eye_height_mismatch"


def test_unknown_override_slot_ids_rejected() -> None:
    room = rect_room()
    with pytest.raises(SceneSpecValidationError) as exc:
        build_scene_spec(
            SceneSpecBuildInput(
                structure_snapshot_id="snap-1",
                structure_hash="struct-hash-1",
                spatial_model=rect_spatial_model(room=room),
                target_room_id=room.id,
                furniture_layout=sample_layout(room),
                user_override_slot_ids=frozenset({"missing-slot"}),
            )
        )
    assert exc.value.code == "unknown_override_slot_ids"


def test_camera_and_wall_thickness_empty_rule_version_rejected() -> None:
    spec = _valid_spec()
    wall = next(w for w in spec.structure.walls if w.thickness_mm is not None)
    walls = [
        (
            w.model_copy(
                update={
                    "thickness_mm": w.thickness_mm.model_copy(update={"rule_version": ""})
                }
            )
            if w.id == wall.id
            else w
        )
        for w in spec.structure.walls
    ]
    broken_wall = spec.model_copy(
        update={
            "structure": spec.structure.model_copy(update={"walls": walls}),
            "metadata": spec.metadata.model_copy(update={"content_hash": None}),
        }
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken_wall)
    assert exc.value.code == "missing_rule_version"

    broken_cam = spec.model_copy(
        update={
            "presentation": spec.presentation.model_copy(
                update={
                    "camera": spec.presentation.camera.model_copy(
                        update={
                            "near_mm": spec.presentation.camera.near_mm.model_copy(
                                update={"rule_version": ""}
                            )
                        }
                    )
                }
            ),
            "metadata": spec.metadata.model_copy(update={"content_hash": None}),
        }
    )
    with pytest.raises(SceneSpecValidationError) as exc:
        validate_scene_spec(broken_cam)
    assert exc.value.code == "missing_rule_version"
