"""SceneCompiler 纯函数确定性与 GLB 契约。"""

from __future__ import annotations

import hashlib
import math
import struct

import pytest

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    WallGeometry,
)
from app.domains.scene_compiler.assets import (
    ReadyDesignAsset,
    ReadyLod,
    ReadyPbrMaterial,
    resolve_furniture_bindings,
)
from app.domains.scene_compiler.compiler import (
    compile_preview_scene,
    compile_render_scene_package,
)
from app.domains.scene_compiler.geometry import (
    build_floor_mesh,
    build_wall_solids_and_openings,
    earclip_triangulate,
)
from app.domains.scene_compiler.glb import parse_glb_json_chunk
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import with_content_hash
from app.domains.scenes.schemas import PlanPointMm, SceneRoom
from tests.domains.scenes.conftest import (
    l_shaped_room,
    sample_layout,
)


def _ready_sofa() -> ReadyDesignAsset:
    return ReadyDesignAsset(
        id="asset-sofa-1",
        code="sofa_ready",
        content_version="v1",
        semantic_category="sofa",
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        default_orientation_deg=90,
        preview_lod=ReadyLod(
            id="lod-p",
            purpose="preview",
            uri="https://example.com/sofa-preview.glb",
            content_hash="a" * 64,
            content_version="v1",
            format="glb",
        ),
        render_lod=ReadyLod(
            id="lod-r",
            purpose="render",
            uri="https://example.com/sofa-render.glb",
            content_hash="b" * 64,
            content_version="v1",
            format="glb",
        ),
    )


def _render_ready_asset(
    *,
    asset_id: str = "asset-sofa-1",
    code: str = "sofa_ready",
    semantic_category: str = "sofa",
    render_uri: str = "design-assets/tenant-a/sofa/render.glb",
) -> ReadyDesignAsset:
    identity = tuple(
        [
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
    )
    base = _ready_sofa()
    return ReadyDesignAsset(
        **{
            **base.__dict__,
            "id": asset_id,
            "code": code,
            "semantic_category": semantic_category,
            "render_lod": ReadyLod(
                id="lod-r",
                purpose="render",
                uri=render_uri,
                content_hash="b" * 64,
                content_version="v1",
                format="glb",
            ),
            "canonical_frame_version": 1,
            "source_to_canonical_matrix": identity,
            "canonical_bounds": {
                "min_m": {"x": -1.1, "y": 0.0, "z": -0.45},
                "max_m": {"x": 1.1, "y": 0.8, "z": 0.45},
            },
            "canonical_forward_axis": "+Z",
        }
    )


def _render_ready_sofa() -> ReadyDesignAsset:
    return _render_ready_asset()


def _render_ready_table() -> ReadyDesignAsset:
    return _render_ready_asset(
        asset_id="asset-table-1",
        code="table_ready",
        semantic_category="table",
        render_uri="design-assets/tenant-a/table/render.glb",
    )


def _ready_pbr_materials() -> list[ReadyPbrMaterial]:
    base_blob = b"generic-base-texture"
    return [
        ReadyPbrMaterial(
            id="pbr-generic",
            code="generic",
            content_version="v1",
            texture_set_hash="c" * 64,
            semantic_category="generic",
            semantic_tags=(),
            base_color_uri="materials/generic/base.png",
            render_params={
                "texture_files": {
                    "base_color": {
                        "sha256": hashlib.sha256(base_blob).hexdigest(),
                        "byte_size": len(base_blob),
                        "content_type": "image/png",
                    }
                }
            },
            physical_width_mm=1000,
            physical_height_mm=1000,
        )
    ]


def _spec_with_pbr_style(spec):
    design = spec.design.model_copy(
        update={
            "style_kit": {
                "material_slots": {
                    "floor": {"semantic_category": "generic"},
                    "wall": {"semantic_category": "generic"},
                    "ceiling": {"semantic_category": "generic"},
                }
            }
        }
    )
    return with_content_hash(spec.model_copy(update={"design": design}))


def test_compile_is_byte_stable_across_shuffled_inputs(rect_input) -> None:
    spec = _spec_with_pbr_style(build_scene_spec(rect_input))
    assets = [_ready_sofa()]
    a = compile_preview_scene(spec, ready_assets=assets)
    shuffled = spec.model_copy(
        update={
            "structure": spec.structure.model_copy(
                update={
                    "walls": list(reversed(spec.structure.walls)),
                    "openings": list(reversed(spec.structure.openings)),
                }
            ),
            "design": spec.design.model_copy(
                update={
                    "furniture_instances": list(
                        reversed(spec.design.furniture_instances)
                    )
                }
            ),
        }
    )
    shuffled_hashed = with_content_hash(shuffled)
    b = compile_preview_scene(shuffled_hashed, ready_assets=list(reversed(assets)))
    assert shuffled_hashed.metadata.content_hash == spec.metadata.content_hash
    assert a.glb_bytes == b.glb_bytes
    assert a.glb_content_hash == b.glb_content_hash
    assert a.manifest_canonical_json == b.manifest_canonical_json
    assert a.manifest.compile_input_hash == b.manifest.compile_input_hash


def test_compile_render_package_requires_canonical_asset(rect_input) -> None:
    spec = _spec_with_pbr_style(build_scene_spec(rect_input))
    with pytest.raises(Exception) as exc:
        compile_render_scene_package(
            spec,
            tenant_id="tenant-a",
            render_job_id="job-1",
            render_scene_id="scene-1",
            scene_spec_snapshot_id="snapshot-1",
            render_artifact_id="artifact-1",
            render_glb_object_path="compiled-scenes/render.glb",
            render_manifest_object_path="compiled-scenes/render.manifest.json",
            ready_assets=[_ready_sofa(), _render_ready_table()],
            ready_materials=_ready_pbr_materials(),
        )
    assert "required_asset_canonical_incomplete" in str(exc.value)


def test_compile_render_package_rejects_signed_asset_url(rect_input) -> None:
    spec = _spec_with_pbr_style(build_scene_spec(rect_input))
    with pytest.raises(Exception) as exc:
        compile_render_scene_package(
            spec,
            tenant_id="tenant-a",
            render_job_id="job-1",
            render_scene_id="scene-1",
            scene_spec_snapshot_id="snapshot-1",
            render_artifact_id="artifact-1",
            render_glb_object_path="compiled-scenes/render.glb",
            render_manifest_object_path="compiled-scenes/render.manifest.json",
            ready_assets=[
                _render_ready_asset(render_uri="https://example.com/sofa.glb?sig=x"),
                _render_ready_table(),
            ],
            ready_materials=_ready_pbr_materials(),
        )
    assert "required_asset_object_path_invalid" in str(exc.value)


def test_compile_render_package_is_hash_stable(rect_input) -> None:
    spec = _spec_with_pbr_style(build_scene_spec(rect_input))
    a = compile_render_scene_package(
        spec,
        tenant_id="tenant-a",
        render_job_id="job-1",
        render_scene_id="scene-1",
        scene_spec_snapshot_id="snapshot-1",
        render_artifact_id="artifact-1",
        render_glb_object_path="compiled-scenes/render.glb",
        render_manifest_object_path="compiled-scenes/render.manifest.json",
        ready_assets=[_render_ready_sofa(), _render_ready_table()],
        ready_materials=_ready_pbr_materials(),
    )
    b = compile_render_scene_package(
        spec,
        tenant_id="tenant-a",
        render_job_id="job-1",
        render_scene_id="scene-1",
        scene_spec_snapshot_id="snapshot-1",
        render_artifact_id="artifact-1",
        render_glb_object_path="compiled-scenes/render.glb",
        render_manifest_object_path="compiled-scenes/render.manifest.json",
        ready_assets=[_render_ready_sofa(), _render_ready_table()],
        ready_materials=_ready_pbr_materials(),
    )
    assert a.package.scene_spec_snapshot_id == "snapshot-1"
    assert a.package_content_hash == b.package_content_hash
    assert a.package_canonical_json == b.package_canonical_json
    furniture = next(i for i in a.package.instances if i.kind == "furniture")
    assert len(furniture.source_to_world_matrix or []) == 16
    assert set(a.package.material_slots) == {"floor", "wall", "ceiling"}
    assert a.package.material_slots["floor"].base_color is not None
    assert a.package.material_slots["floor"].base_color.object_path == (
        "materials/generic/base.png"
    )
    # QUALITY-001: quality expectations are deterministically generated
    assert a.package.expected.quality_expectation_version == "quality-expectation-v1"
    assert (
        a.package.expected.quality_expectation_version
        == b.package.expected.quality_expectation_version
    )
    # Sample points and opening projections may be empty for simple rect rooms
    # (camera may not see all structural elements), but the version must be set.
    # Instance min pixels must cover all required furniture.
    for iid in a.package.expected.required_furniture_instance_ids:
        assert iid in a.package.expected.visible_instance_min_pixels
        assert a.package.expected.visible_instance_min_pixels[iid] >= 16
    assert a.package.material_slots["floor"].base_color.content_type == "image/png"
    assert a.package.lighting.rig_id == "stylekit-light-v2"
    assert a.package.lighting.environment == {
        "color": [0.50, 0.52, 0.54],
        "strength": 0.36,
    }
    assert [light["id"] for light in a.package.lighting.lights] == ["key", "fill"]
    assert a.package.lighting.lights[0]["position_world"]["y"] == pytest.approx(2.72)
    assert a.package.lighting.lights[0]["energy_w"] == pytest.approx(180.0)


def test_glb_header_and_extras_include_scene_hash(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    result = compile_preview_scene(spec, ready_assets=[])
    glb = result.glb_bytes
    magic, version, length = struct.unpack_from("<III", glb, 0)
    assert magic == 0x46546C67
    assert version == 2
    assert length == len(glb)
    doc = parse_glb_json_chunk(glb)
    assert doc["asset"]["extras"]["scene_spec_content_hash"] == spec.metadata.content_hash
    assert any(n["name"].startswith("floor:") for n in doc["nodes"])
    assert any(n["name"] == "camera:main" for n in doc["nodes"])
    camera = next(n for n in doc["nodes"] if n["name"] == "camera:main")
    assert "rotation" in camera
    assert len(camera["rotation"]) == 4


def test_unresolved_when_only_draft_seed_available(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    result = compile_preview_scene(spec, ready_assets=[])
    assert result.manifest.furniture_bindings
    assert all(b.status == "unresolved" for b in result.manifest.furniture_bindings)
    assert all(b.preview_lod is None for b in result.manifest.furniture_bindings)


def test_exact_asset_id_not_rebound_when_missing(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    items = list(spec.design.furniture_instances)
    if not items:
        return
    first = items[0].model_copy(update={"asset_id": "missing-asset"})
    design = spec.design.model_copy(
        update={"furniture_instances": [first, *items[1:]]}
    )
    mutated = with_content_hash(spec.model_copy(update={"design": design}))
    result = compile_preview_scene(mutated, ready_assets=[_ready_sofa()])
    binding = next(b for b in result.manifest.furniture_bindings if b.slot_id == first.slot_id)
    assert binding.status == "unresolved"
    assert binding.reason_code == "asset_not_ready"


def test_l_room_floor_triangulates() -> None:
    room = l_shaped_room()
    scene_room = SceneRoom(
        id=room.id,
        name=room.name,
        room_type=room.room_type,
        area_m2=room.area,
        polygon=[PlanPointMm(x=p.x, y=p.y) for p in room.polygon],
        is_target=True,
    )
    tris = earclip_triangulate(scene_room.polygon)
    assert len(tris) >= 4


def test_floor_triangle_normals_face_plus_y(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    target = next(r for r in spec.structure.rooms if r.is_target)
    floor = build_floor_mesh(target)
    assert floor.indices
    # 标准叉积 u×v 的 Y 分量（不得使用符号相反的错误公式）
    ax, _ay, az = floor.vertices_mm[floor.indices[0]]
    bx, _by, bz = floor.vertices_mm[floor.indices[1]]
    cx, _cy, cz = floor.vertices_mm[floor.indices[2]]
    normal_y = (bz - az) * (cx - ax) - (bx - ax) * (cz - az)
    assert normal_y > 0


def test_opening_volume_has_no_wall_solid(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    wall_height = float(spec.structure.wall_height_mm.value)
    solids, openings, _issues = build_wall_solids_and_openings(
        walls=list(spec.structure.walls),
        openings=list(spec.structure.openings),
        wall_height_mm=wall_height,
    )
    assert openings
    host_by_opening = {o.id: set(o.host_ids) for o in spec.structure.openings}
    for opening in openings:
        hosts = host_by_opening.get(opening.opening_id, set())
        for solid in solids:
            if solid.wall_id not in hosts:
                continue
            planar = math.hypot(
                solid.center_x_mm - opening.center_x_mm,
                solid.center_z_mm - opening.center_z_mm,
            )
            overlap_planar = (
                planar < (solid.length_mm * 0.5 + opening.width_mm * 0.5) - 1.0
            )
            solid_top = solid.bottom_mm + solid.height_mm
            opening_top = opening.bottom_mm + opening.height_mm
            overlap_vertical = (
                solid.bottom_mm < opening_top - 1.0
                and solid_top > opening.bottom_mm + 1.0
            )
            assert not (overlap_planar and overlap_vertical)


def test_window_keeps_sill_and_lintel_wall(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    wall_height = float(spec.structure.wall_height_mm.value)
    solids, openings, _ = build_wall_solids_and_openings(
        walls=list(spec.structure.walls),
        openings=list(spec.structure.openings),
        wall_height_mm=wall_height,
    )
    window = next(o for o in openings if o.kind == "window")
    host = next(
        o.host_ids[0] for o in spec.structure.openings if o.id == window.opening_id
    )
    host_solids = [s for s in solids if s.wall_id == host]
    below = [
        s
        for s in host_solids
        if s.bottom_mm + s.height_mm <= window.bottom_mm + 1.0
        and abs(s.center_x_mm - window.center_x_mm) < window.width_mm
    ]
    above = [
        s
        for s in host_solids
        if s.bottom_mm >= window.bottom_mm + window.height_mm - 1.0
        and abs(s.center_x_mm - window.center_x_mm) < window.width_mm
    ]
    assert below, "window should keep wall below sill"
    assert above, "window should keep lintel above head"


def test_ls2_walls_compile_arc2_unsupported() -> None:
    room = RoomGeometry(
        id="room-ls2",
        name="客厅",
        room_type="living_room",
        area=20.0,
        polygon=[
            Point2D(0, 0),
            Point2D(5000, 0),
            Point2D(5000, 4000),
            Point2D(0, 4000),
        ],
    )
    walls = [
        WallGeometry(
            id="w-s",
            curve_type="LS2",
            points=[room.polygon[0], room.polygon[1]],
            thickness=120.0,
        ),
        WallGeometry(
            id="w-e",
            curve_type="LS2",
            points=[room.polygon[1], room.polygon[2]],
            thickness=120.0,
        ),
        WallGeometry(
            id="w-n",
            curve_type="LS2",
            points=[room.polygon[2], room.polygon[3]],
            thickness=120.0,
        ),
        WallGeometry(
            id="w-w",
            curve_type="LS2",
            points=[room.polygon[3], room.polygon[0]],
            thickness=120.0,
        ),
        WallGeometry(
            id="w-arc",
            curve_type="ARC2",
            points=[Point2D(1000, 1000), Point2D(2000, 2000)],
            thickness=120.0,
        ),
    ]
    model = SpatialModel(
        rooms=[room],
        walls=walls,
        openings=[
            OpeningGeometry(
                id="door-1",
                kind="door",
                points=[Point2D(500, 0), Point2D(1400, 0)],
                host_ids=["w-s"],
            )
        ],
        structural_elements=[],
    )
    build_input = SceneSpecBuildInput(
        structure_snapshot_id="snap-ls2",
        structure_hash="struct-ls2",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=sample_layout(room, structure_hash="struct-ls2"),
        style_template_id="style-1",
        style_template_code="modern_minimal",
        style_prompt_config={"keywords": ["现代"]},
    )
    spec = build_scene_spec(build_input)
    result = compile_preview_scene(spec, ready_assets=[])
    wall_nodes = [n for n in result.manifest.nodes if n.kind == "wall_solid"]
    assert wall_nodes, "LS2 walls must produce wall_solid nodes"
    assert any(
        i.code == "unsupported_curved_wall" and i.subject_id == "w-arc"
        for i in result.manifest.issues
    )


def test_structural_elements_enter_glb(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    result = compile_preview_scene(spec, ready_assets=[])
    structure_nodes = [n for n in result.manifest.nodes if n.kind == "structure_proxy"]
    assert structure_nodes
    assert any(n.semantic_id == "pillar-1" for n in structure_nodes)
    doc = parse_glb_json_chunk(result.glb_bytes)
    assert any(n["name"] == "structure:pillar-1" for n in doc["nodes"])


def test_category_priority_beats_closer_wrong_size(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    table_item = next(
        item for item in spec.design.furniture_instances if "茶几" in item.name
    )
    # 别名 table 尺寸更接近，但精确类别 coffee_table 应优先
    exact = ReadyDesignAsset(
        id="asset-coffee-1",
        code="coffee_exact",
        content_version="v1",
        semantic_category="coffee_table",
        width_mm=table_item.width_mm + 400,
        depth_mm=table_item.depth_mm + 200,
        height_mm=table_item.height_mm + 100,
        default_orientation_deg=0,
        preview_lod=_ready_sofa().preview_lod,
        render_lod=_ready_sofa().render_lod,
    )
    alias_closer = ReadyDesignAsset(
        id="asset-table-1",
        code="table_close",
        content_version="v1",
        semantic_category="table",
        width_mm=table_item.width_mm,
        depth_mm=table_item.depth_mm,
        height_mm=table_item.height_mm,
        default_orientation_deg=0,
        preview_lod=_ready_sofa().preview_lod,
        render_lod=_ready_sofa().render_lod,
    )
    bindings, _ = resolve_furniture_bindings(
        spec, ready_assets=[alias_closer, exact], style_kit=None
    )
    chosen = next(b for b in bindings if b.slot_id == table_item.slot_id)
    assert chosen.design_asset_code == "coffee_exact"


def test_modern_minimal_stylekit_does_not_bind_table_to_sofa(rect_input) -> None:
    from app.domains.styles.style_kit import default_style_kit_for_code

    spec = build_scene_spec(rect_input)
    table_item = next(
        item for item in spec.design.furniture_instances if "茶几" in item.name
    )
    style_kit = default_style_kit_for_code("modern_minimal").model_dump(mode="python")
    coffee = ReadyDesignAsset(
        id="asset-coffee-1",
        code="coffee_ready",
        content_version="v1",
        semantic_category="coffee_table",
        width_mm=table_item.width_mm,
        depth_mm=table_item.depth_mm,
        height_mm=table_item.height_mm,
        default_orientation_deg=0,
        preview_lod=_ready_sofa().preview_lod,
        render_lod=_ready_sofa().render_lod,
    )
    sofa = _ready_sofa()
    bindings, _ = resolve_furniture_bindings(
        spec, ready_assets=[sofa, coffee], style_kit=style_kit
    )
    chosen = next(b for b in bindings if b.slot_id == table_item.slot_id)
    assert chosen.design_asset_code == "coffee_ready"
    assert chosen.semantic_category == "coffee_table"


def test_stylekit_tags_distinguish_default_floor_materials() -> None:
    from app.domains.scene_compiler.assets import resolve_material_bindings
    from app.domains.styles.style_kit import default_style_kit_for_code

    materials = [
        ReadyPbrMaterial(
            id="m1",
            code="aaa_microcement",
            content_version="v1",
            texture_set_hash="a" * 64,
            semantic_category="flooring",
            semantic_tags=("微水泥", "浅色"),
        ),
        ReadyPbrMaterial(
            id="m2",
            code="zzz_warm_wood",
            content_version="v1",
            texture_set_hash="b" * 64,
            semantic_category="flooring",
            semantic_tags=("浅木", "哑光"),
        ),
        ReadyPbrMaterial(
            id="m3",
            code="mmm_stone",
            content_version="v1",
            texture_set_hash="c" * 64,
            semantic_category="flooring",
            semantic_tags=("石材", "精致"),
        ),
    ]
    expected = {
        "modern_minimal": "aaa_microcement",
        "warm_wood": "zzz_warm_wood",
        "light_luxury": "mmm_stone",
    }
    for style_code, asset_code in expected.items():
        kit = default_style_kit_for_code(style_code).model_dump(mode="python")
        bindings, _ = resolve_material_bindings(kit, ready_materials=materials)
        floor = next(item for item in bindings if item.slot == "floor")
        assert floor.status == "resolved"
        assert floor.code == asset_code


def test_pbr_semantic_category_is_hard_filter() -> None:
    """独立类别列硬过滤；tags 含 flooring 也不能把 ceiling_finish 绑到 floor。"""
    from app.domains.scene_compiler.assets import resolve_material_bindings
    from app.domains.styles.style_kit import default_style_kit_for_code

    materials = [
        ReadyPbrMaterial(
            id="ceil-only",
            code="aaa_ceiling_luxury",
            content_version="v1",
            texture_set_hash="d" * 64,
            semantic_category="ceiling_finish",
            # 冲突标签：故意带 flooring，验证不能绕过类别
            semantic_tags=("flooring", "精致"),
        ),
    ]
    kit = default_style_kit_for_code("light_luxury").model_dump(mode="python")
    bindings, issues = resolve_material_bindings(kit, ready_materials=materials)
    by_slot = {item.slot: item for item in bindings}
    assert by_slot["floor"].status == "unresolved"
    assert by_slot["wall"].status == "unresolved"
    assert by_slot["ceiling"].status == "resolved"
    assert by_slot["ceiling"].code == "aaa_ceiling_luxury"
    assert any(issue.subject_id == "floor" for issue in issues)


def test_pbr_binding_freezes_texture_uris(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    style_kit = {
        "material_slots": {
            "floor": {"semantic_category": "wood_floor", "tags": []},
            "wall": {"semantic_category": "paint", "tags": []},
            "ceiling": {"semantic_category": "paint", "tags": []},
        }
    }
    design = spec.design.model_copy(update={"style_kit": style_kit})
    with_kit = with_content_hash(spec.model_copy(update={"design": design}))
    materials = [
        ReadyPbrMaterial(
            id="mat-floor",
            code="wood_floor_a",
            content_version="v1",
            texture_set_hash="c" * 64,
            semantic_category="wood_floor",
            semantic_tags=(),
            base_color_uri="https://example.com/floor-albedo.png",
            normal_uri="https://example.com/floor-normal.png",
            roughness_uri="https://example.com/floor-rough.png",
            metallic_uri="https://example.com/floor-metal.png",
            ao_uri="https://example.com/floor-ao.png",
            physical_width_mm=600.0,
            physical_height_mm=600.0,
            render_params={"tiling": "repeat"},
        )
    ]
    result = compile_preview_scene(with_kit, ready_assets=[], ready_materials=materials)
    floor = next(b for b in result.manifest.material_bindings if b.slot == "floor")
    assert floor.status == "resolved"
    assert floor.base_color_uri.endswith("floor-albedo.png")
    assert floor.normal_uri.endswith("floor-normal.png")
    assert floor.physical_width_mm == 600.0
    assert floor.render_params == {"tiling": "repeat"}


def test_compile_input_hash_includes_pbr_bindings(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    style_kit = {
        "material_slots": {
            "floor": {"semantic_category": "wood_floor", "tags": []},
            "wall": {"semantic_category": "paint", "tags": []},
            "ceiling": {"semantic_category": "paint", "tags": []},
        }
    }
    design = spec.design.model_copy(update={"style_kit": style_kit})
    with_kit = with_content_hash(spec.model_copy(update={"design": design}))
    empty = compile_preview_scene(with_kit, ready_assets=[], ready_materials=[])
    materials = [
        ReadyPbrMaterial(
            id="mat-floor",
            code="wood_floor_a",
            content_version="v1",
            texture_set_hash="c" * 64,
            semantic_category="wood_floor",
            semantic_tags=(),
        )
    ]
    with_mat = compile_preview_scene(
        with_kit, ready_assets=[], ready_materials=materials
    )
    assert empty.manifest.compile_input_hash != with_mat.manifest.compile_input_hash


def test_resolved_furniture_when_ready_asset_matches(rect_input) -> None:
    spec = build_scene_spec(rect_input)
    items = []
    for item in spec.design.furniture_instances:
        if "沙发" in item.name or item.role == "sofa":
            items.append(item)
        else:
            items.append(item.model_copy(update={"name": f"{item.name}-沙发"}))
    design = spec.design.model_copy(update={"furniture_instances": items})
    mutated = with_content_hash(spec.model_copy(update={"design": design}))
    result = compile_preview_scene(mutated, ready_assets=[_ready_sofa()])
    resolved = [b for b in result.manifest.furniture_bindings if b.status == "resolved"]
    assert resolved
    assert resolved[0].design_asset_code == "sofa_ready"
    assert resolved[0].preview_lod is not None
    assert "example.com" in resolved[0].preview_lod.uri
