"""Build desensitized SpikeScenePackageV1 fixtures for RENDER-001 step 2."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.integrity import (
    design_asset_integrity_issue,
    pbr_material_integrity_issue,
)
from app.domains.design_assets.models import DesignAsset, DesignAssetLod, PbrMaterialAsset
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    WallGeometry,
)
from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    FurnitureLayout,
)
from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod, ReadyPbrMaterial
from app.domains.scene_compiler.canonical import sha256_hex
from app.domains.scene_compiler.compiler import compile_preview_scene
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import with_content_hash
from app.domains.scenes.schemas import (
    AssumedValue,
    OutputSize,
    PlanPointMm,
    SceneSpecV1,
    ValueSource,
    Vec3Mm,
)
from scripts.renderer_spike.canonical import package_content_hash
from scripts.renderer_spike.contracts import (
    SPIKE_SCHEMA_VERSION,
    CoordinateSystemV1,
    SpikeCameraV1,
    SpikeError,
    SpikeErrorCode,
    SpikeExpectedV1,
    SpikeFileRefV1,
    SpikeFurnitureRelationV1,
    SpikeInstanceV1,
    SpikeLightingV1,
    SpikeOpeningProjectionV1,
    SpikeSamplePointV1,
    SpikeScenePackageV1,
    SpikeVec3V1,
)
from scripts.renderer_spike.evaluator import (
    build_opening_projection,
    build_sample_point,
    camera_depth_m,
    project_world_point_px,
)
from scripts.renderer_spike.furniture_authority import (
    CANONICAL_FRAME_VERSION,
    MATRIX_RULE_VERSION,
    CanonicalFurnitureAsset,
    calibrate_asset,
    canonical_world_matrix,
    right_from_forward,
    source_world_matrix,
)

PACKAGE_TOOL_VERSION = "renderer-spike-package-v2-furniture-authority"
FIXTURE_OUTPUT_PX = 1024
FURNITURE_MIN_VISIBLE_PIXELS = 96

# Audited front-axis calibration for the five RENDER-001 furniture assets.
# These replace the legacy mini-program display offsets. After calibration,
# canonical +Z is the functional front and canonical X is furniture width.
AUDITED_CANONICAL_YAW_DEG: dict[str, float] = {
    "sofa": 0.0,
    "coffee_table_marina": 0.0,
    "double_bed_3": -90.0,
    "low_poly_bedside_table": 0.0,
    "closet_m34223": 0.0,
}

AUDITED_MAX_HEIGHT_MM: dict[str, float] = {
    # Raw closet proportions exceed the 2.8 m fixture ceiling when footprint-only
    # calibration is used. Its reviewed physical variant is the 2.4 m-height SKU.
    "closet_m34223": 2400.0,
}

PREFERRED_ASSET_CODE_BY_NAME: dict[str, str] = {
    "沙发": "sofa",
    "茶几": "coffee_table_marina",
    "双人床": "double_bed_3",
    "床头柜": "low_poly_bedside_table",
    "衣柜": "closet_m34223",
}

STYLE_KIT: dict[str, Any] = {
    "schema_version": 1,
    "material_slots": {
        "floor": {"semantic_category": "floor", "tags": []},
        "wall": {"semantic_category": "wall", "tags": []},
        "ceiling": {"semantic_category": "ceiling", "tags": []},
    },
    "furniture_sets_by_room": {
        "living_room": [
            {"role": "primary", "semantic_category": "sofa"},
            {"role": "central", "semantic_category": "table"},
        ],
        "bedroom": [
            {"role": "primary", "semantic_category": "bed"},
            {"role": "storage", "semantic_category": "closet"},
            {"role": "secondary", "semantic_category": "nightstand"},
        ],
    },
    "lighting_rig": {
        "primary_type": "area",
        "intensity": 1.0,
        "color_temperature_k": 4000,
        "placement": "ceiling_center",
        "exposure": 1.0,
        "color_space": "srgb",
        "tone_mapping": "aces",
    },
}


@dataclass(frozen=True)
class FixtureCameraOverride:
    """Meters, Y-up. Used when auto camera does not frame required openings."""

    eye_m: tuple[float, float, float]
    target_m: tuple[float, float, float]
    horizontal_fov_deg: float
    up: tuple[float, float, float] = (0.0, 1.0, 0.0)


@dataclass(frozen=True)
class FixtureSampleOverride:
    """Explicit structure sample when auto floor/wall probes are unreliable."""

    sample_id: str
    point_m: tuple[float, float, float]
    semantic_id: str
    normal: tuple[float, float, float]


@dataclass(frozen=True)
class FixtureDefinition:
    fixture_id: str
    structure_hash: str
    room: RoomGeometry
    openings: list[OpeningGeometry]
    furniture: list[FurnitureItem]
    camera_override: FixtureCameraOverride | None = None
    # Optional explicit floor sample (meters, Y-up) when auto probes hit furniture.
    floor_sample_m: tuple[float, float, float] | None = None
    sample_overrides: tuple[FixtureSampleOverride, ...] = ()


@dataclass(frozen=True)
class AuthoritativeFurniturePlacement:
    item: FurnitureItem
    asset: ReadyDesignAsset
    calibration: CanonicalFurnitureAsset
    origin_m: tuple[float, float, float]
    forward_world: tuple[float, float, float]
    canonical_to_world_matrix: tuple[float, ...]
    source_to_world_matrix: tuple[float, ...]
    relations: tuple[SpikeFurnitureRelationV1, ...]

    @property
    def instance_id(self) -> str:
        return f"furniture:{self.item.slot_id}"


def _walls_from_polygon(room: RoomGeometry, thickness: float = 120.0) -> list[WallGeometry]:
    poly = room.polygon
    walls: list[WallGeometry] = []
    for i in range(len(poly)):
        a = poly[i]
        b = poly[(i + 1) % len(poly)]
        walls.append(
            WallGeometry(
                id=f"{room.id}:wall-{i}",
                curve_type="line",
                points=[a, b],
                thickness=thickness,
            )
        )
    return walls


def _spatial(room: RoomGeometry, openings: list[OpeningGeometry]) -> SpatialModel:
    return SpatialModel(
        rooms=[room],
        walls=_walls_from_polygon(room),
        openings=openings,
        structural_elements=[],
    )


def fixture_definitions() -> list[FixtureDefinition]:
    living_rect = RoomGeometry(
        id="room-living",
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
    living_l = RoomGeometry(
        id="room-living-l",
        name="客厅",
        room_type="living_room",
        area=18.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 3000),
            Point2D(3000, 3000),
            Point2D(3000, 5000),
            Point2D(0, 5000),
        ],
    )
    bedroom_rect = RoomGeometry(
        id="room-bedroom",
        name="卧室",
        room_type="bedroom",
        area=14.4,
        polygon=[
            Point2D(0, 0),
            Point2D(4000, 0),
            Point2D(4000, 3600),
            Point2D(0, 3600),
        ],
    )
    bedroom_compact = RoomGeometry(
        id="room-bedroom-compact",
        name="卧室",
        room_type="bedroom",
        area=11.4,
        polygon=[
            Point2D(0, 0),
            Point2D(3800, 0),
            Point2D(3800, 3000),
            Point2D(0, 3000),
        ],
    )

    return [
        FixtureDefinition(
            fixture_id="living-rect-openings",
            structure_hash="struct-living-rect-v1",
            room=living_rect,
            openings=[
                OpeningGeometry(
                    id="door-1",
                    kind="door",
                    points=[Point2D(500, 0), Point2D(1400, 0)],
                    host_ids=["room-living:wall-0"],
                ),
                OpeningGeometry(
                    id="window-1",
                    kind="window",
                    points=[Point2D(3000, 4000), Point2D(4500, 4000)],
                    host_ids=["room-living:wall-2"],
                ),
            ],
            furniture=[
                FurnitureItem(
                    slot_id="room-living:primary:0",
                    name="沙发",
                    role="primary",
                    x_mm=2000,
                    y_mm=800,
                    width_mm=2200,
                    depth_mm=900,
                    height_mm=850,
                    orientation_deg=90,
                ),
                FurnitureItem(
                    slot_id="room-living:central:0",
                    name="茶几",
                    role="central",
                    x_mm=2000,
                    y_mm=1800,
                    width_mm=1200,
                    depth_mm=600,
                    height_mm=450,
                    orientation_deg=90,
                ),
            ],
            # 从已通过机械闸的 SE 角机位温和收窄视角并抬高 target。
            camera_override=FixtureCameraOverride(
                eye_m=(4.3, 1.55, 3.4),
                target_m=(2.3, 1.2, 0.9),
                horizontal_fov_deg=82.0,
            ),
        ),
        FixtureDefinition(
            fixture_id="living-l-shape",
            structure_hash="struct-living-l-v1",
            room=living_l,
            openings=[
                OpeningGeometry(
                    id="door-1",
                    kind="door",
                    points=[Point2D(800, 0), Point2D(1700, 0)],
                    host_ids=["room-living-l:wall-0"],
                ),
                OpeningGeometry(
                    id="window-1",
                    kind="window",
                    points=[Point2D(500, 5000), Point2D(2000, 5000)],
                    host_ids=["room-living-l:wall-4"],
                ),
                OpeningGeometry(
                    id="window-2",
                    kind="window",
                    points=[Point2D(6000, 800), Point2D(6000, 2200)],
                    host_ids=["room-living-l:wall-1"],
                ),
            ],
            furniture=[
                FurnitureItem(
                    slot_id="room-living-l:primary:0",
                    name="沙发",
                    role="primary",
                    x_mm=2200,
                    y_mm=1200,
                    width_mm=2200,
                    depth_mm=900,
                    height_mm=850,
                    orientation_deg=90,
                ),
                FurnitureItem(
                    slot_id="room-living-l:central:0",
                    name="茶几",
                    role="central",
                    x_mm=2200,
                    y_mm=2200,
                    width_mm=1200,
                    depth_mm=600,
                    height_mm=450,
                    orientation_deg=90,
                ),
            ],
            # 保留已通过机械闸的主翼东南角区域，抬高 target 形成双墙透视。
            camera_override=FixtureCameraOverride(
                eye_m=(4.9, 1.55, 2.9),
                target_m=(2.6, 1.2, 1.0),
                horizontal_fov_deg=82.0,
            ),
        ),
        FixtureDefinition(
            fixture_id="bedroom-rect-pbr",
            structure_hash="struct-bedroom-rect-v1",
            room=bedroom_rect,
            openings=[
                OpeningGeometry(
                    id="door-1",
                    kind="door",
                    points=[Point2D(400, 0), Point2D(1300, 0)],
                    host_ids=["room-bedroom:wall-0"],
                ),
                OpeningGeometry(
                    id="window-1",
                    kind="window",
                    points=[Point2D(2200, 3600), Point2D(3400, 3600)],
                    host_ids=["room-bedroom:wall-2"],
                ),
            ],
            furniture=[
                FurnitureItem(
                    slot_id="room-bedroom:primary:0",
                    name="双人床",
                    role="primary",
                    x_mm=2000,
                    y_mm=2200,
                    width_mm=2000,
                    depth_mm=1600,
                    height_mm=900,
                    orientation_deg=0,
                ),
                FurnitureItem(
                    slot_id="room-bedroom:storage:0",
                    name="衣柜",
                    role="storage",
                    x_mm=600,
                    y_mm=600,
                    width_mm=1800,
                    depth_mm=600,
                    height_mm=2400,
                    orientation_deg=0,
                ),
                FurnitureItem(
                    slot_id="room-bedroom:secondary:0",
                    name="床头柜",
                    role="secondary",
                    x_mm=700,
                    y_mm=2200,
                    width_mm=450,
                    depth_mm=400,
                    height_mm=550,
                    orientation_deg=0,
                ),
            ],
            # 从南侧同时观察东墙床组和北墙衣柜。
            floor_sample_m=(1.65, 0.0, 0.75),
            camera_override=FixtureCameraOverride(
                eye_m=(2.0, 1.55, 0.35),
                target_m=(2.1, 1.0, 2.25),
                horizontal_fov_deg=86.0,
            ),
        ),
        FixtureDefinition(
            fixture_id="bedroom-compact-multi-opening",
            structure_hash="struct-bedroom-compact-v1",
            room=bedroom_compact,
            openings=[
                OpeningGeometry(
                    id="door-1",
                    kind="door",
                    points=[Point2D(200, 0), Point2D(1000, 0)],
                    host_ids=["room-bedroom-compact:wall-0"],
                ),
                OpeningGeometry(
                    id="door-2",
                    kind="door",
                    points=[Point2D(0, 900), Point2D(0, 1700)],
                    host_ids=["room-bedroom-compact:wall-3"],
                ),
                OpeningGeometry(
                    id="window-1",
                    kind="window",
                    points=[Point2D(2200, 3000), Point2D(3200, 3000)],
                    host_ids=["room-bedroom-compact:wall-2"],
                ),
            ],
            furniture=[
                FurnitureItem(
                    slot_id="room-bedroom-compact:primary:0",
                    name="双人床",
                    role="primary",
                    x_mm=1600,
                    y_mm=1600,
                    width_mm=1800,
                    depth_mm=1400,
                    height_mm=900,
                    orientation_deg=0,
                ),
                FurnitureItem(
                    slot_id="room-bedroom-compact:storage:0",
                    name="衣柜",
                    role="storage",
                    x_mm=2700,
                    y_mm=700,
                    width_mm=900,
                    depth_mm=550,
                    height_mm=2200,
                    orientation_deg=90,
                ),
                FurnitureItem(
                    slot_id="room-bedroom-compact:secondary:0",
                    name="床头柜",
                    role="secondary",
                    x_mm=2400,
                    y_mm=1600,
                    width_mm=400,
                    depth_mm=350,
                    height_mm=550,
                    orientation_deg=0,
                ),
            ],
            # 从南侧观察床组与北墙衣柜，避开南门投影。
            floor_sample_m=(1.7, 0.0, 0.85),
            camera_override=FixtureCameraOverride(
                eye_m=(1.8, 1.55, 0.35),
                target_m=(2.1, 1.0, 2.0),
                horizontal_fov_deg=88.0,
            ),
            sample_overrides=(
                FixtureSampleOverride(
                    sample_id="wall-west",
                    # North solid of west wall (avoid door-2 opening at z≈0.9–1.7).
                    point_m=(0.06, 1.4, 2.35),
                    semantic_id="room-bedroom-compact:wall-3",
                    normal=(1.0, 0.0, 0.0),
                ),
            ),
        ),
    ]


def load_ready_catalog(db: Session) -> tuple[list[ReadyDesignAsset], list[ReadyPbrMaterial]]:
    assets: list[ReadyDesignAsset] = []
    for asset in db.scalars(select(DesignAsset).where(DesignAsset.deleted_at.is_(None))):
        if asset.status != C.ASSET_STATUS_ACTIVE:
            continue
        issue = design_asset_integrity_issue(db, asset)
        if issue is not None and issue.code not in {
            "canonical_frame_missing",
            "canonical_matrix_missing",
            "canonical_bounds_missing",
            "canonical_forward_axis_invalid",
            "lod_byte_size_missing",
        }:
            continue
        lods = {
            lod.purpose: lod
            for lod in db.scalars(
                select(DesignAssetLod).where(
                    DesignAssetLod.design_asset_id == asset.id,
                    DesignAssetLod.deleted_at.is_(None),
                    DesignAssetLod.content_version == asset.content_version,
                )
            )
        }
        preview = lods.get(C.LOD_PURPOSE_PREVIEW)
        render = lods.get(C.LOD_PURPOSE_RENDER)
        if preview is None or render is None:
            continue
        if not preview.content_hash or not render.content_hash:
            continue
        assets.append(
            ReadyDesignAsset(
                id=asset.id,
                code=asset.code,
                content_version=asset.content_version,
                semantic_category=asset.semantic_category,
                width_mm=float(asset.width_mm or 0),
                depth_mm=float(asset.depth_mm or 0),
                height_mm=float(asset.height_mm or 0),
                default_orientation_deg=float(asset.default_orientation_deg or 0),
                preview_lod=ReadyLod(
                    id=preview.id,
                    purpose=preview.purpose,
                    uri=preview.uri,
                    content_hash=preview.content_hash,
                    content_version=preview.content_version,
                    format=preview.format,
                    byte_size=preview.byte_size or 0,
                ),
                render_lod=ReadyLod(
                    id=render.id,
                    purpose=render.purpose,
                    uri=render.uri,
                    content_hash=render.content_hash,
                    content_version=render.content_version,
                    format=render.format,
                    byte_size=render.byte_size or 0,
                ),
            )
        )

    materials: list[ReadyPbrMaterial] = []
    for mat in db.scalars(select(PbrMaterialAsset).where(PbrMaterialAsset.deleted_at.is_(None))):
        if mat.status != C.ASSET_STATUS_ACTIVE:
            continue
        if pbr_material_integrity_issue(mat) is not None:
            continue
        materials.append(
            ReadyPbrMaterial(
                id=mat.id,
                code=mat.code,
                content_version=mat.content_version,
                texture_set_hash=mat.texture_set_hash or "",
                semantic_category=mat.semantic_category,
                semantic_tags=tuple(mat.semantic_tags_json or []),
                base_color_uri=mat.base_color_uri,
                normal_uri=mat.normal_uri,
                roughness_uri=mat.roughness_uri,
                metallic_uri=mat.metallic_uri,
                ao_uri=mat.ao_uri,
                physical_width_mm=mat.physical_width_mm,
                physical_height_mm=mat.physical_height_mm,
                render_params=mat.render_params_json,
            )
        )
    if not assets:
        raise SpikeError(
            SpikeErrorCode.SPIKE_ASSET_NOT_PRODUCTION_READY,
            "no production-ready design assets in catalog",
        )
    needed = {"floor", "wall", "ceiling"}
    have = {m.semantic_category for m in materials}
    if not needed.issubset(have):
        raise SpikeError(
            SpikeErrorCode.SPIKE_ASSET_NOT_PRODUCTION_READY,
            f"missing PBR categories: {sorted(needed - have)}",
        )
    return assets, materials


def build_scene_spec_for_fixture(
    defn: FixtureDefinition,
    *,
    furniture: list[FurnitureItem] | None = None,
    asset_ids_by_slot: dict[str, str] | None = None,
) -> SceneSpecV1:
    layout = FurnitureLayout(
        room_id=defn.room.id,
        items=list(furniture if furniture is not None else defn.furniture),
        structure_hash=defn.structure_hash,
        origin_world_x=min(p.x for p in defn.room.polygon),
        origin_world_y=min(p.y for p in defn.room.polygon),
        layout_revision=0,
    )
    inp = SceneSpecBuildInput(
        structure_snapshot_id=f"fixture-{defn.fixture_id}",
        structure_hash=defn.structure_hash,
        spatial_model=_spatial(defn.room, defn.openings),
        target_room_id=defn.room.id,
        furniture_layout=layout,
        style_template_id="style-render001-fixture",
        style_template_code="render001_fixture",
        style_prompt_config={"keywords": ["现代"], "mood": "明亮"},
    )
    spec = build_scene_spec(inp)
    style_hash = hashlib.sha256(
        json.dumps(STYLE_KIT, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    presentation = spec.presentation.model_copy(
        update={
            "output_size": OutputSize(
                width=FIXTURE_OUTPUT_PX,
                height=FIXTURE_OUTPUT_PX,
                source="system_default",
            )
        }
    )
    if defn.camera_override is not None:
        ov = defn.camera_override
        eye_mm = Vec3Mm(
            x=ov.eye_m[0] * 1000.0,
            y=ov.eye_m[1] * 1000.0,
            z=ov.eye_m[2] * 1000.0,
        )
        target_mm = Vec3Mm(
            x=ov.target_m[0] * 1000.0,
            y=ov.target_m[1] * 1000.0,
            z=ov.target_m[2] * 1000.0,
        )
        cam = presentation.camera.model_copy(
            update={
                "eye_mm": eye_mm,
                "target_mm": target_mm,
                "up": Vec3Mm(x=ov.up[0], y=ov.up[1], z=ov.up[2]),
                "eye_height_mm": AssumedValue(
                    value=eye_mm.y,
                    source=ValueSource.USER_OVERRIDE,
                    confidence=1.0,
                    user_confirmed=True,
                    rule_version="render001-fixture-camera-v1",
                ),
                "target_height_mm": AssumedValue(
                    value=target_mm.y,
                    source=ValueSource.USER_OVERRIDE,
                    confidence=1.0,
                    user_confirmed=True,
                    rule_version="render001-fixture-camera-v1",
                ),
                "fov_horizontal_deg": AssumedValue(
                    value=ov.horizontal_fov_deg,
                    source=ValueSource.USER_OVERRIDE,
                    confidence=1.0,
                    user_confirmed=True,
                    rule_version="render001-fixture-camera-v1",
                ),
                "plan_eye": PlanPointMm(x=eye_mm.x, y=eye_mm.z),
                "plan_target": PlanPointMm(x=target_mm.x, y=target_mm.z),
                "source": ValueSource.USER_OVERRIDE,
            }
        )
        presentation = presentation.model_copy(update={"camera": cam})
    design = spec.design
    if asset_ids_by_slot:
        design = design.model_copy(
            update={
                "furniture_instances": [
                    instance.model_copy(
                        update={"asset_id": asset_ids_by_slot.get(instance.slot_id)}
                    )
                    for instance in design.furniture_instances
                ]
            }
        )
    spec = spec.model_copy(
        update={
            "design": design.model_copy(update={"style_kit": STYLE_KIT}),
            "presentation": presentation,
            "metadata": spec.metadata.model_copy(
                update={
                    "style_kit_revision": 1,
                    "style_kit_content_hash": style_hash,
                }
            ),
        }
    )
    return with_content_hash(spec)


def _ensure_local_bytes(
    *,
    uri: str,
    expected_hash: str,
    cache_root: Path,
    seed_dirs: list[Path],
    relative_to: Path | None = None,
) -> Path:
    """Resolve URI/hash into content-addressed cache file; download if needed."""
    dest = cache_root / "by-hash" / expected_hash
    if dest.exists() and sha256_hex(dest.read_bytes()) == expected_hash:
        return dest

    # Prefer already-downloaded seed caches (furniture/pbr)
    for seed in seed_dirs:
        if not seed.exists():
            continue
        for path in seed.rglob("*"):
            if not path.is_file():
                continue
            if path.name == expected_hash or path.stem == expected_hash:
                data = path.read_bytes()
                if sha256_hex(data) == expected_hash:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)
                    return dest
        # scan by content for small trees
        for path in seed.rglob("*"):
            if not path.is_file() or path.stat().st_size > 80_000_000:
                continue
            data = path.read_bytes()
            if sha256_hex(data) == expected_hash:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                return dest

    parsed = urlparse(uri)
    if parsed.scheme == "file":
        src = Path(parsed.path)
        data = src.read_bytes()
    elif parsed.scheme in {"http", "https"}:
        with urllib.request.urlopen(uri, timeout=120) as resp:  # noqa: S310
            data = resp.read()
    else:
        # Bare local path. Fixture manifests deliberately use paths relative to
        # their fixture directory so they remain portable across worktrees.
        src = Path(uri)
        if not src.is_absolute() and relative_to is not None:
            src = (relative_to / src).resolve()
        if not src.exists():
            raise SpikeError(
                SpikeErrorCode.SPIKE_ASSET_HASH_MISMATCH,
                f"cannot resolve asset uri={uri!r} hash={expected_hash[:12]}",
            )
        data = src.read_bytes()

    digest = sha256_hex(data)
    if digest != expected_hash:
        raise SpikeError(
            SpikeErrorCode.SPIKE_ASSET_HASH_MISMATCH,
            f"hash mismatch for {uri}: expected {expected_hash[:12]} got {digest[:12]}",
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest


def _portable_ready_materials(
    ready_materials: list[ReadyPbrMaterial],
    *,
    cache_root: Path,
) -> list[ReadyPbrMaterial]:
    """Copy local PBR inputs to a fixture-relative, content-addressed cache."""

    portable: list[ReadyPbrMaterial] = []
    cache_dir = cache_root / "pbr-by-hash"

    def normalize(uri: str | None) -> str | None:
        if not uri:
            return None
        parsed = urlparse(uri)
        if parsed.scheme == "file":
            source = Path(parsed.path)
        elif parsed.scheme:
            return uri
        else:
            source = Path(uri)
        if not source.is_file():
            return uri
        data = source.read_bytes()
        digest = sha256_hex(data)
        suffix = source.suffix.lower() or ".bin"
        destination = cache_dir / f"{digest}{suffix}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists() or sha256_hex(destination.read_bytes()) != digest:
            destination.write_bytes(data)
        return f"../_asset-cache/pbr-by-hash/{destination.name}"

    for material in ready_materials:
        portable.append(
            replace(
                material,
                base_color_uri=normalize(material.base_color_uri),
                normal_uri=normalize(material.normal_uri),
                roughness_uri=normalize(material.roughness_uri),
                metallic_uri=normalize(material.metallic_uri),
                ao_uri=normalize(material.ao_uri),
            )
        )
    return portable


def _fixture_asset_and_calibration(
    *,
    item: FurnitureItem,
    ready_by_code: dict[str, ReadyDesignAsset],
    cache_root: Path,
    seed_dirs: list[Path],
) -> tuple[ReadyDesignAsset, CanonicalFurnitureAsset]:
    code = PREFERRED_ASSET_CODE_BY_NAME.get(item.name)
    if code is None:
        raise SpikeError(
            SpikeErrorCode.SPIKE_PACKAGE_INVALID,
            f"no authoritative furniture asset mapping for {item.name!r}",
        )
    asset = ready_by_code.get(code)
    if asset is None:
        raise SpikeError(
            SpikeErrorCode.SPIKE_ASSET_NOT_PRODUCTION_READY,
            f"required authoritative asset {code!r} is not ready",
        )
    local = _ensure_local_bytes(
        uri=asset.render_lod.uri,
        expected_hash=asset.render_lod.content_hash,
        cache_root=cache_root,
        seed_dirs=seed_dirs,
    )
    try:
        calibration = calibrate_asset(
            code=code,
            glb_path=local,
            declared_width_mm=asset.width_mm,
            declared_depth_mm=asset.depth_mm,
            native_yaw_deg=AUDITED_CANONICAL_YAW_DEG[code],
            max_height_mm=AUDITED_MAX_HEIGHT_MM.get(code),
        )
    except (KeyError, OSError, ValueError) as exc:
        raise SpikeError(
            SpikeErrorCode.SPIKE_PACKAGE_INVALID,
            f"canonical calibration failed for {code}: {exc}",
        ) from exc
    return asset, calibration


def _layout_orientation_deg(forward: tuple[float, float, float]) -> float:
    """Legacy SceneSpec display angle only; frozen matrices remain authoritative."""

    return math.degrees(math.atan2(forward[2], forward[0])) % 360.0


def _authority_item(
    template: FurnitureItem,
    calibration: CanonicalFurnitureAsset,
    origin_m: tuple[float, float, float],
    forward: tuple[float, float, float],
) -> FurnitureItem:
    return FurnitureItem(
        slot_id=template.slot_id,
        name=template.name,
        role=template.role,
        x_mm=origin_m[0] * 1000.0,
        y_mm=origin_m[2] * 1000.0,
        width_mm=calibration.width_m * 1000.0,
        depth_mm=calibration.depth_m * 1000.0,
        height_mm=calibration.height_m * 1000.0,
        orientation_deg=_layout_orientation_deg(forward),
    )


def _solve_authoritative_furniture(
    *,
    defn: FixtureDefinition,
    ready_assets: list[ReadyDesignAsset],
    cache_root: Path,
    seed_dirs: list[Path],
) -> list[AuthoritativeFurniturePlacement]:
    """Resolve real assets first, then derive relation-bound fixture placements."""

    ready_by_code = {asset.code: asset for asset in ready_assets}
    templates = {item.name: item for item in defn.furniture}
    calibrated: dict[str, tuple[ReadyDesignAsset, CanonicalFurnitureAsset]] = {}
    for name, item in templates.items():
        calibrated[name] = _fixture_asset_and_calibration(
            item=item,
            ready_by_code=ready_by_code,
            cache_root=cache_root,
            seed_dirs=seed_dirs,
        )

    placements: list[AuthoritativeFurniturePlacement] = []

    def add(
        name: str,
        *,
        origin_m: tuple[float, float, float],
        forward: tuple[float, float, float],
        relations: list[tuple[str, str, dict[str, Any]]],
    ) -> AuthoritativeFurniturePlacement:
        template = templates[name]
        asset, calibration = calibrated[name]
        item = _authority_item(template, calibration, origin_m, forward)
        instance_id = f"furniture:{item.slot_id}"
        relation_models = tuple(
            SpikeFurnitureRelationV1(
                relation_id=f"{instance_id}:{kind}:{index}",
                kind=kind,
                subject_instance_id=instance_id,
                target_id=target_id,
                parameters=params,
            )
            for index, (kind, target_id, params) in enumerate(relations)
        )
        canonical_to_world = canonical_world_matrix(
            origin_m=origin_m,
            forward_world=forward,
        )
        source_to_world = source_world_matrix(
            canonical_to_world,
            list(calibration.source_to_canonical_matrix),
        )
        placement = AuthoritativeFurniturePlacement(
            item=item,
            asset=asset,
            calibration=calibration,
            origin_m=origin_m,
            forward_world=forward,
            canonical_to_world_matrix=tuple(canonical_to_world),
            source_to_world_matrix=tuple(source_to_world),
            relations=relation_models,
        )
        placements.append(placement)
        return placement

    if defn.fixture_id in {"living-rect-openings", "living-l-shape"}:
        sofa_asset = calibrated["沙发"][1]
        table_asset = calibrated["茶几"][1]
        if defn.fixture_id == "living-rect-openings":
            sofa_forward = (0.0, 0.0, 1.0)
            sofa_origin = (2.5, 0.0, sofa_asset.depth_m * 0.5 + 0.12)
            back_wall = f"{defn.room.id}:wall-0"
            back_wall_params = {
                "gap_m": 0.12,
                "tolerance_m": 0.02,
                "wall_axis": "z",
                "wall_coordinate_m": 0.0,
                "inward_normal": [0.0, 0.0, 1.0],
            }
        else:
            sofa_forward = (1.0, 0.0, 0.0)
            sofa_origin = (sofa_asset.depth_m * 0.5 + 0.12, 0.0, 2.0)
            back_wall = f"{defn.room.id}:wall-5"
            back_wall_params = {
                "gap_m": 0.12,
                "tolerance_m": 0.02,
                "wall_axis": "x",
                "wall_coordinate_m": 0.0,
                "inward_normal": [1.0, 0.0, 0.0],
            }
        sofa_instance = f"furniture:{templates['沙发'].slot_id}"
        table_instance = f"furniture:{templates['茶几'].slot_id}"
        table_distance = (
            sofa_asset.depth_m * 0.5 + table_asset.depth_m * 0.5 + 0.45
        )
        table_origin = (
            sofa_origin[0] + sofa_forward[0] * table_distance,
            0.0,
            sofa_origin[2] + sofa_forward[2] * table_distance,
        )
        add(
            "沙发",
            origin_m=sofa_origin,
            forward=sofa_forward,
            relations=[
                ("back_to", back_wall, back_wall_params),
                ("faces", table_instance, {"min_dot": 0.98}),
            ],
        )
        add(
            "茶几",
            origin_m=table_origin,
            forward=sofa_forward,
            relations=[
                (
                    "in_front_of",
                    sofa_instance,
                    {
                        "edge_gap_m": 0.45,
                        "lateral_tolerance_m": 0.15,
                        "tolerance_m": 0.02,
                    },
                )
            ],
        )
    else:
        bed_asset = calibrated["双人床"][1]
        night_asset = calibrated["床头柜"][1]
        wardrobe_asset = calibrated["衣柜"][1]
        room_max_x = max(point.x for point in defn.room.polygon) / 1000.0
        room_max_z = max(point.y for point in defn.room.polygon) / 1000.0
        bed_forward = (-1.0, 0.0, 0.0)
        bed_center_z = 2.0 if defn.fixture_id == "bedroom-rect-pbr" else 1.70
        back_gap = 0.05
        bed_origin = (
            room_max_x - bed_asset.depth_m * 0.5 - back_gap,
            0.0,
            bed_center_z,
        )
        right = right_from_forward(bed_forward)
        side_gap = 0.10
        night_side_offset = bed_asset.width_m * 0.5 + night_asset.width_m * 0.5 + side_gap
        night_origin = (
            room_max_x - night_asset.depth_m * 0.5 - back_gap,
            0.0,
            bed_origin[2] + right[2] * night_side_offset,
        )
        wardrobe_forward = (0.0, 0.0, -1.0)
        wardrobe_origin = (
            wardrobe_asset.width_m * 0.5 + 0.05,
            0.0,
            room_max_z - wardrobe_asset.depth_m * 0.5 - back_gap,
        )
        bed_instance = f"furniture:{templates['双人床'].slot_id}"
        add(
            "双人床",
            origin_m=bed_origin,
            forward=bed_forward,
            relations=[
                (
                    "back_to",
                    f"{defn.room.id}:wall-1",
                    {
                        "gap_m": back_gap,
                        "tolerance_m": 0.02,
                        "wall_axis": "x",
                        "wall_coordinate_m": room_max_x,
                        "inward_normal": [-1.0, 0.0, 0.0],
                    },
                )
            ],
        )
        add(
            "床头柜",
            origin_m=night_origin,
            forward=bed_forward,
            relations=[
                (
                    "beside",
                    bed_instance,
                    {
                        "side": "right",
                        "edge_gap_m": side_gap,
                        "back_alignment_tolerance_m": 0.02,
                        "tolerance_m": 0.02,
                    },
                )
            ],
        )
        add(
            "衣柜",
            origin_m=wardrobe_origin,
            forward=wardrobe_forward,
            relations=[
                (
                    "back_to",
                    f"{defn.room.id}:wall-2",
                    {
                        "gap_m": back_gap,
                        "tolerance_m": 0.02,
                        "wall_axis": "z",
                        "wall_coordinate_m": room_max_z,
                        "inward_normal": [0.0, 0.0, -1.0],
                    },
                ),
                (
                    "clearance",
                    "wardrobe_front",
                    {"min_front_clearance_m": 0.60},
                ),
            ],
        )

    return placements


def _mm_to_m(value: float) -> float:
    return value / 1000.0


def _point_in_frame(
    package: SpikeScenePackageV1,
    point_m: tuple[float, float, float],
    *,
    margin_px: float = 4.0,
) -> bool:  # noqa: D401 — helper kept next to visibility predicates
    pix = project_world_point_px(package, point_m)
    if pix is None:
        return False
    w = package.camera.width_px
    h = package.camera.height_px
    return margin_px <= pix[0] < w - margin_px and margin_px <= pix[1] < h - margin_px


def _furniture_xz_aabbs(
    spec: SceneSpecV1, *, margin_m: float = 0.05
) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Axis-aligned footprints keyed by furniture slot_id.

    Uses half-extents (not circumradius) so near-camera floor samples remain
    available beside beds/sofas; yaw is ignored as a conservative pad via margin.
    """
    boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    for inst in spec.design.furniture_instances:
        cx = _mm_to_m(float(inst.world_x_mm))
        cz = _mm_to_m(float(inst.world_z_mm))
        width_m = _mm_to_m(float(inst.width_mm))
        depth_m = _mm_to_m(float(inst.depth_mm))
        if width_m <= 0.0 or depth_m <= 0.0:
            width_m, depth_m = 1.6, 1.2
        hw = 0.5 * width_m + margin_m
        hd = 0.5 * depth_m + margin_m
        boxes.append((inst.slot_id, (cx - hw, cz - hd, cx + hw, cz + hd)))
    return boxes


def _furniture_box_values(
    boxes: list[tuple[str, tuple[float, float, float, float]]],
    *,
    exclude_slot: str | None = None,
) -> list[tuple[float, float, float, float]]:
    return [box for slot_id, box in boxes if exclude_slot is None or slot_id != exclude_slot]


def _xz_clear_of_boxes(
    x: float, z: float, boxes: list[tuple[float, float, float, float]]
) -> bool:
    for x0, z0, x1, z1 in boxes:
        if x0 <= x <= x1 and z0 <= z <= z1:
            return False
    return True


def _segment_hits_xz_box(
    x0: float,
    z0: float,
    x1: float,
    z1: float,
    box: tuple[float, float, float, float],
) -> bool:
    """True if open segment (x0,z0)->(x1,z1) intersects axis-aligned box (excluding endpoint)."""
    bx0, bz0, bx1, bz1 = box
    dx = x1 - x0
    dz = z1 - z0
    t0, t1 = 0.0, 1.0 - 1e-4
    for p, d, mn, mx in ((x0, dx, bx0, bx1), (z0, dz, bz0, bz1)):
        if abs(d) < 1e-12:
            if p < mn or p > mx:
                return False
            continue
        inv = 1.0 / d
        ta = (mn - p) * inv
        tb = (mx - p) * inv
        if ta > tb:
            ta, tb = tb, ta
        t0 = max(t0, ta)
        t1 = min(t1, tb)
        if t0 > t1:
            return False
    return True


def _occluded_by_furniture(
    eye: SpikeVec3V1,
    point_m: tuple[float, float, float],
    boxes: list[tuple[float, float, float, float]],
) -> bool:
    for box in boxes:
        if _segment_hits_xz_box(eye.x, eye.z, point_m[0], point_m[2], box):
            return True
    return False


def _node_may_be_visible(
    package: SpikeScenePackageV1,
    node: Any,
    *,
    furniture_boxes: list[tuple[str, tuple[float, float, float, float]]] | None = None,
) -> bool:
    """Require the instance center (or floor probes) to project in-frame.

    Corner-only hits are too optimistic for walls behind the camera.
    Furniture/walls that only graze the frustum are excluded — they often
    fail the full-frame ID coverage hard gate even when a center projects.
    """
    cx = _mm_to_m(node.world_x_mm)
    cy = _mm_to_m(node.world_y_mm)
    cz = _mm_to_m(node.world_z_mm)
    if node.kind == "floor":
        target = package.camera.target
        probes = [
            (target.x, 0.0, target.z),
            ((cx + target.x) * 0.5 if cx or cz else target.x, 0.0, (cz + target.z) * 0.5),
            (2.5, 0.0, 2.0),
        ]
        return any(_point_in_frame(package, p, margin_px=8.0) for p in probes)
    if node.kind in {"wall_solid", "wall_opening", "ceiling"}:
        # Wall/ceiling centers are unreliable (long segments / occlusion).
        # Visibility for these kinds is sourced from confirmed samples/openings.
        return False
    point = (cx, cy, cz)
    if not _point_in_frame(package, point, margin_px=32.0):
        return False
    depth = camera_depth_m(package, point)
    if depth is None or not (0.2 < depth < 12.0):
        return False
    boxes = furniture_boxes or []
    if node.kind == "furniture_proxy" and boxes:
        others = _furniture_box_values(boxes, exclude_slot=str(node.semantic_id))
        if _occluded_by_furniture(package.camera.eye, point, others):
            return False
    return True


def freeze_analytical_expected(
    package: SpikeScenePackageV1,
    spec: SceneSpecV1,
    nodes: list[Any],
    *,
    floor_sample_m: tuple[float, float, float] | None = None,
    sample_overrides: tuple[FixtureSampleOverride, ...] = (),
) -> tuple[list[SpikeOpeningProjectionV1], list[SpikeSamplePointV1]]:
    """Freeze opening bboxes + structure sample points from analytical projection.

    Only keeps openings/samples that project inside the frame so expected goldens
    match what both renderer candidates can actually rasterize.
    """
    openings: list[SpikeOpeningProjectionV1] = []
    for opening in spec.structure.openings:
        pts = opening.points
        if len(pts) < 2:
            continue
        sill = float(opening.vertical_range.sill_mm.value)
        head = float(opening.vertical_range.head_mm.value)
        corners = [
            (_mm_to_m(pts[0].x), _mm_to_m(sill), _mm_to_m(pts[0].y)),
            (_mm_to_m(pts[-1].x), _mm_to_m(sill), _mm_to_m(pts[-1].y)),
            (_mm_to_m(pts[0].x), _mm_to_m(head), _mm_to_m(pts[0].y)),
            (_mm_to_m(pts[-1].x), _mm_to_m(head), _mm_to_m(pts[-1].y)),
        ]
        proj = build_opening_projection(
            package,
            opening_id=opening.id,
            semantic_id=opening.id,
            corners_m=corners,
        )
        if proj is not None:
            openings.append(proj)

    samples: list[SpikeSamplePointV1] = []
    if sample_overrides:
        # Prefer the wall solid whose center is nearest the override point.
        for ov in sample_overrides:
            if not _point_in_frame(package, ov.point_m, margin_px=6.0):
                continue
            candidates = [n for n in nodes if n.semantic_id == ov.semantic_id]
            if not candidates:
                continue
            node = min(
                candidates,
                key=lambda n: (
                    (_mm_to_m(n.world_x_mm) - ov.point_m[0]) ** 2
                    + (_mm_to_m(n.world_y_mm) - ov.point_m[1]) ** 2
                    + (_mm_to_m(n.world_z_mm) - ov.point_m[2]) ** 2
                ),
            )
            sample = build_sample_point(
                package,
                sample_id=ov.sample_id,
                point_m=ov.point_m,
                expected_semantic_id=ov.semantic_id,
                expected_instance_id=node.glb_node_name,
                expected_normal=ov.normal,
            )
            if sample is not None:
                samples.append(sample)
        if samples:
            return openings, samples

    # Floor sample: prefer near-camera probes clear of furniture footprints
    # (room center is often occluded by beds/sofas).
    # Visibility/occlusion uses modest pads; floor clear needs a larger pad because
    # preview GLB meshes often overhang the authored layout footprint.
    furniture_boxes = _furniture_xz_aabbs(spec, margin_m=0.05)
    furniture_box_vals = _furniture_box_values(furniture_boxes)
    floor_clear_boxes = _furniture_box_values(_furniture_xz_aabbs(spec, margin_m=0.28))
    floor_nodes = [n for n in nodes if n.kind == "floor"]
    if floor_nodes:
        eye = package.camera.eye
        tgt = package.camera.target
        dx = tgt.x - eye.x
        dz = tgt.z - eye.z
        # Normalize look-dir on XZ so near-camera steps are metric, not target-length.
        look_len = math.hypot(dx, dz) or 1.0
        ux, uz = dx / look_len, dz / look_len
        px, pz = -uz, ux
        # Near-camera floor often falls below the vertical FOV; start ~1.4 m out.
        floor_probes: list[tuple[float, float, float]] = []
        if floor_sample_m is not None:
            floor_probes.append(floor_sample_m)
        for dist in (1.4, 1.6, 1.8, 2.0, 2.3, 2.6, 3.0):
            for side in (0.0, 0.3, -0.3, 0.5, -0.5):
                floor_probes.append(
                    (eye.x + dist * ux + side * px, 0.0, eye.z + dist * uz + side * pz)
                )
        for floor_pt in floor_probes:
            explicit_floor_sample = floor_sample_m is not None and floor_pt == floor_sample_m
            if not _point_in_frame(package, floor_pt, margin_px=6.0):
                continue
            # Only require the sample point itself to sit outside furniture
            # footprints, and conservatively skip rays whose XZ segment crosses
            # furniture. Once RENDER-001 G-buffer uses real LODs, these points can
            # otherwise land under a bed/table even when the floor point itself is
            # clear in plan view.
            if not explicit_floor_sample:
                if not _xz_clear_of_boxes(floor_pt[0], floor_pt[2], floor_clear_boxes):
                    continue
                if _occluded_by_furniture(package.camera.eye, floor_pt, furniture_box_vals):
                    continue
            sample = build_sample_point(
                package,
                sample_id="floor-center",
                point_m=floor_pt,
                expected_semantic_id=floor_nodes[0].semantic_id,
                expected_instance_id=floor_nodes[0].glb_node_name,
                expected_normal=(0.0, 1.0, 0.0),
            )
            if sample is not None:
                samples.append(sample)
                break

    # Prefer floor samples; only add a wall sample when floor probing failed.
    # Extra wall samples frequently project onto nearer walls/furniture.
    if samples:
        return openings, samples

    # one wall solid sample per unique wall semantic (nearest in-frame walls)
    wall_nodes = [n for n in nodes if n.kind == "wall_solid"]
    seen_walls: set[str] = set()
    for node in sorted(
        wall_nodes,
        key=lambda n: (
            (n.world_x_mm - package.camera.eye.x * 1000) ** 2
            + (n.world_z_mm - package.camera.eye.z * 1000) ** 2
        ),
    ):
        if node.semantic_id in seen_walls:
            continue
        point_m = (
            _mm_to_m(node.world_x_mm),
            _mm_to_m(node.world_y_mm),
            _mm_to_m(node.world_z_mm),
        )
        if not _point_in_frame(package, point_m):
            continue
        # approximate wall normal from orientation_deg; flip to face the camera
        yaw = math.radians(float(node.orientation_deg or 0.0))
        normal = (math.sin(yaw), 0.0, math.cos(yaw))
        to_eye = (
            package.camera.eye.x - point_m[0],
            package.camera.eye.y - point_m[1],
            package.camera.eye.z - point_m[2],
        )
        if normal[0] * to_eye[0] + normal[2] * to_eye[2] < 0.0:
            normal = (-normal[0], -normal[1], -normal[2])
        # offset to the visible face (half wall thickness + 2 mm)
        half_t = _mm_to_m(float(node.depth_mm or 120.0)) * 0.5 + 0.002
        point_m = (
            point_m[0] + normal[0] * half_t,
            point_m[1],
            point_m[2] + normal[2] * half_t,
        )
        if not _point_in_frame(package, point_m, margin_px=12.0):
            continue
        depth = camera_depth_m(package, point_m)
        if depth is None or depth > 3.0:
            # Far notch/back walls often project onto nearer wall pixels.
            continue
        facing = normal[0] * to_eye[0] + normal[2] * to_eye[2]
        view_len = math.hypot(to_eye[0], to_eye[2])
        if view_len < 1e-6 or facing / view_len < 0.55:
            continue
        # Prefer wall points whose layout position is not inside a furniture
        # footprint (pixel may still be wall above the piece).
        if not _xz_clear_of_boxes(point_m[0], point_m[2], furniture_box_vals):
            continue
        sample = build_sample_point(
            package,
            sample_id=f"wall-{node.semantic_id}",
            point_m=point_m,
            expected_semantic_id=node.semantic_id,
            expected_instance_id=node.glb_node_name,
            expected_normal=normal,
        )
        if sample is not None:
            seen_walls.add(node.semantic_id)
            samples.append(sample)
        # One reliable near wall + floor is enough for hard-gate samples.
        if len(seen_walls) >= 1:
            break

    # Furniture proxies are coarse AABBs; ID coverage is asserted via visible_* sets
    # instead of depth/normal sample points on box centers.
    return openings, samples


def build_spike_package(
    *,
    defn: FixtureDefinition,
    ready_assets: list[ReadyDesignAsset],
    ready_materials: list[ReadyPbrMaterial],
    cache_root: Path,
    seed_dirs: list[Path],
    git_commit: str = "local",
) -> tuple[SpikeScenePackageV1, dict[str, bytes]]:
    fixture_dir = cache_root.parent / defn.fixture_id
    portable_materials = _portable_ready_materials(
        ready_materials,
        cache_root=cache_root,
    )
    authority = _solve_authoritative_furniture(
        defn=defn,
        ready_assets=ready_assets,
        cache_root=cache_root,
        seed_dirs=seed_dirs,
    )
    spec = build_scene_spec_for_fixture(
        defn,
        furniture=[placement.item for placement in authority],
        asset_ids_by_slot={
            placement.item.slot_id: placement.asset.id for placement in authority
        },
    )
    compiled = compile_preview_scene(
        spec, ready_assets=ready_assets, ready_materials=portable_materials
    )
    unresolved_f = [b for b in compiled.manifest.furniture_bindings if b.status != "resolved"]
    unresolved_m = [b for b in compiled.manifest.material_bindings if b.status != "resolved"]
    if unresolved_f or unresolved_m:
        raise SpikeError(
            SpikeErrorCode.SPIKE_ASSET_NOT_PRODUCTION_READY,
            "compile left unresolved bindings: "
            f"furniture={[b.slot_id for b in unresolved_f]} "
            f"materials={[b.slot for b in unresolved_m]}",
        )

    # 小文件写入夹具目录；大体积 LOD/纹理只落内容寻址缓存，package 用相对路径引用
    blobs: dict[str, bytes] = {}
    assets: list[SpikeFileRefV1] = []

    preview_rel = "artifacts/preview.glb"
    blobs[preview_rel] = compiled.glb_bytes
    assets.append(
        SpikeFileRefV1(
            path=preview_rel,
            sha256=compiled.glb_content_hash,
            kind="preview_glb",
            byte_size=len(compiled.glb_bytes),
        )
    )

    def _cache_ref(
        uri: str,
        expected_hash: str,
        kind: Literal["render_lod", "pbr_texture"],
    ) -> SpikeFileRefV1:
        local = _ensure_local_bytes(
            uri=uri,
            expected_hash=expected_hash,
            cache_root=cache_root,
            seed_dirs=seed_dirs,
            relative_to=fixture_dir,
        )
        data = local.read_bytes()
        return SpikeFileRefV1(
            path=f"../_asset-cache/by-hash/{expected_hash}",
            sha256=expected_hash,
            kind=kind,
            byte_size=len(data),
        )

    seen_hashes: set[str] = {compiled.glb_content_hash}

    # Furniture render LODs
    for binding in compiled.manifest.furniture_bindings:
        lod = binding.render_lod
        assert lod is not None
        if lod.content_hash in seen_hashes:
            continue
        seen_hashes.add(lod.content_hash)
        assets.append(_cache_ref(lod.uri, lod.content_hash, "render_lod"))

    # PBR textures
    for binding in compiled.manifest.material_bindings:
        for uri in (
            binding.base_color_uri,
            binding.normal_uri,
            binding.roughness_uri,
            binding.metallic_uri,
            binding.ao_uri,
        ):
            if not uri:
                continue
            parsed = urlparse(uri)
            path = Path(parsed.path) if parsed.scheme == "file" else Path(uri)
            if not path.is_absolute():
                path = (fixture_dir / path).resolve()
            digest = sha256_hex(path.read_bytes())
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            assets.append(_cache_ref(uri, digest, "pbr_texture"))

    cam = spec.presentation.camera
    camera = SpikeCameraV1(
        eye=SpikeVec3V1(
            x=_mm_to_m(cam.eye_mm.x),
            y=_mm_to_m(cam.eye_mm.y),
            z=_mm_to_m(cam.eye_mm.z),
        ),
        target=SpikeVec3V1(
            x=_mm_to_m(cam.target_mm.x),
            y=_mm_to_m(cam.target_mm.y),
            z=_mm_to_m(cam.target_mm.z),
        ),
        up=SpikeVec3V1(x=cam.up.x, y=cam.up.y, z=cam.up.z),
        horizontal_fov_deg=float(cam.fov_horizontal_deg.value),
        near_m=_mm_to_m(float(cam.near_mm.value)),
        far_m=_mm_to_m(float(cam.far_mm.value)),
        width_px=FIXTURE_OUTPUT_PX,
        height_px=FIXTURE_OUTPUT_PX,
    )
    rig = STYLE_KIT["lighting_rig"]
    lighting = SpikeLightingV1(
        rig_id="stylekit-light-v1",
        exposure=float(rig.get("exposure") or 1.0),
        color_space=str(rig.get("color_space") or "srgb"),
        tone_mapping=str(rig.get("tone_mapping") or "aces"),
        environment={"intensity": 1.0},
        lights=[
            {
                "id": "key",
                "type": str(rig.get("primary_type") or "area"),
                "intensity": float(rig.get("intensity") or 1.0),
                "color_temperature_k": rig.get("color_temperature_k"),
                "placement": rig.get("placement"),
            }
        ],
    )

    slot_to_lod_path: dict[str, str] = {}
    for binding in compiled.manifest.furniture_bindings:
        lod = binding.render_lod
        if lod is not None and lod.content_hash:
            slot_to_lod_path[binding.slot_id] = f"../_asset-cache/by-hash/{lod.content_hash}"

    authority_by_slot = {placement.item.slot_id: placement for placement in authority}
    instances: list[SpikeInstanceV1] = []
    for node in compiled.manifest.nodes:
        asset_path = (
            slot_to_lod_path.get(node.semantic_id)
            if node.kind == "furniture_proxy"
            else None
        )
        extras: dict[str, Any] = {"kind": node.kind, "glb_node_name": node.glb_node_name}
        placement = authority_by_slot.get(node.semantic_id)
        if node.kind == "furniture_proxy":
            for binding in compiled.manifest.furniture_bindings:
                if binding.slot_id == node.semantic_id:
                    extras["design_asset_code"] = binding.design_asset_code
                    extras["render_lod_hash"] = (
                        binding.render_lod.content_hash if binding.render_lod else None
                    )
                    extras["matrix_rule_version"] = MATRIX_RULE_VERSION
                    break
            if placement is None:
                raise SpikeError(
                    SpikeErrorCode.SPIKE_PACKAGE_INVALID,
                    f"missing furniture authority for {node.semantic_id}",
                )
        instances.append(
            SpikeInstanceV1(
                semantic_id=node.semantic_id,
                instance_id=node.glb_node_name,
                kind=(
                    "furniture"
                    if node.kind == "furniture_proxy"
                    else "opening"
                    if node.kind == "opening_proxy"
                    else "structure"
                ),
                translation_m=(
                    SpikeVec3V1(
                        x=placement.origin_m[0],
                        y=placement.origin_m[1],
                        z=placement.origin_m[2],
                    )
                    if placement is not None
                    else SpikeVec3V1(
                        x=_mm_to_m(node.world_x_mm),
                        y=_mm_to_m(node.world_y_mm),
                        z=_mm_to_m(node.world_z_mm),
                    )
                ),
                rotation_deg=SpikeVec3V1(
                    x=0.0,
                    y=(
                        math.degrees(
                            math.atan2(
                                placement.forward_world[0],
                                placement.forward_world[2],
                            )
                        )
                        if placement is not None
                        else float(node.orientation_deg or 0.0)
                    ),
                    z=0.0,
                ),
                scale=SpikeVec3V1(x=1.0, y=1.0, z=1.0),
                binding_version=compiled.manifest.compiler_version,
                asset_path=asset_path,
                required=placement is not None,
                canonical_frame_version=(
                    CANONICAL_FRAME_VERSION if placement is not None else None
                ),
                source_to_canonical_matrix=(
                    list(placement.calibration.source_to_canonical_matrix)
                    if placement is not None
                    else None
                ),
                world_matrix=(
                    list(placement.canonical_to_world_matrix)
                    if placement is not None
                    else None
                ),
                source_to_world_matrix=(
                    list(placement.source_to_world_matrix)
                    if placement is not None
                    else None
                ),
                forward_world=(
                    SpikeVec3V1(
                        x=placement.forward_world[0],
                        y=placement.forward_world[1],
                        z=placement.forward_world[2],
                    )
                    if placement is not None
                    else None
                ),
                canonical_bounds_min_m=(
                    SpikeVec3V1(
                        x=placement.calibration.canonical_bounds_min[0],
                        y=placement.calibration.canonical_bounds_min[1],
                        z=placement.calibration.canonical_bounds_min[2],
                    )
                    if placement is not None
                    else None
                ),
                canonical_bounds_max_m=(
                    SpikeVec3V1(
                        x=placement.calibration.canonical_bounds_max[0],
                        y=placement.calibration.canonical_bounds_max[1],
                        z=placement.calibration.canonical_bounds_max[2],
                    )
                    if placement is not None
                    else None
                ),
                relation_ids=(
                    [relation.relation_id for relation in placement.relations]
                    if placement is not None
                    else []
                ),
                extras=extras,
            )
        )

    # temporary package shell for projection helpers (hash filled later)
    package_for_proj = SpikeScenePackageV1(
        schema_version=SPIKE_SCHEMA_VERSION,
        fixture_id=defn.fixture_id,
        target_room_id=defn.room.id,
        scene_spec_snapshot_id=f"fixture-{defn.fixture_id}",
        scene_spec_content_hash=spec.metadata.content_hash or ("0" * 64),
        compiler_version=compiled.manifest.compiler_version,
        geometry_rules_version=compiled.manifest.geometry_rules_version,
        asset_match_rules_version=compiled.manifest.asset_match_rules_version,
        compiler_manifest_hash=compiled.manifest_content_hash,
        compiler_manifest_canonical_json=compiled.manifest_canonical_json,
        preview_glb_hash=compiled.glb_content_hash,
        coordinate_system=CoordinateSystemV1(),
        camera=camera,
        lighting=lighting,
        assets=assets,
        instances=instances,
        expected=SpikeExpectedV1(
            visible_semantic_ids=[],
            visible_instance_ids=[],
        ),
        package_tool_version=PACKAGE_TOOL_VERSION,
        git_commit=git_commit,
    )
    opening_projections, sample_points = freeze_analytical_expected(
        package_for_proj,
        spec,
        compiled.manifest.nodes,
        floor_sample_m=defn.floor_sample_m,
        sample_overrides=defn.sample_overrides,
    )

    # Visible expected IDs: only nodes that project into the main camera frustum.
    furniture_boxes = _furniture_xz_aabbs(spec)
    visible_semantic: set[str] = set()
    visible_instance: set[str] = set()
    for node in compiled.manifest.nodes:
        if node.kind == "camera":
            continue
        if node.kind in {"wall_solid", "opening_proxy"}:
            continue
        if not _node_may_be_visible(
            package_for_proj, node, furniture_boxes=furniture_boxes
        ):
            continue
        visible_semantic.add(node.semantic_id)
        visible_instance.add(node.glb_node_name)
    for sample in sample_points:
        visible_semantic.add(sample.expected_semantic_id)
        visible_instance.add(sample.expected_instance_id)
    for proj in opening_projections:
        visible_semantic.add(proj.semantic_id)
        visible_instance.add(f"opening:{proj.opening_id}")

    required_furniture_ids = sorted(placement.instance_id for placement in authority)
    for placement in authority:
        visible_semantic.add(placement.item.slot_id)
        visible_instance.add(placement.instance_id)
    furniture_relations = [
        relation for placement in authority for relation in placement.relations
    ]

    package = package_for_proj.model_copy(
        update={
            "expected": SpikeExpectedV1(
                visible_semantic_ids=sorted(visible_semantic),
                visible_instance_ids=sorted(visible_instance),
                opening_projections=opening_projections,
                structure_sample_points=sample_points,
                required_furniture_instance_ids=required_furniture_ids,
                visible_instance_min_pixels={
                    instance_id: FURNITURE_MIN_VISIBLE_PIXELS
                    for instance_id in required_furniture_ids
                },
                furniture_relations=furniture_relations,
            )
        }
    )
    # attach content hash
    package = package.model_copy(update={"package_content_hash": package_content_hash(package)})

    # sidecar scene_spec for audit (not part of package hash fields beyond content_hash)
    blobs["scene_spec.json"] = json.dumps(
        spec.model_dump(mode="json"), ensure_ascii=False, indent=2
    ).encode()
    blobs["compiler_manifest.json"] = compiled.manifest_canonical_json.encode()
    blobs["package.json"] = json.dumps(
        package.model_dump(mode="json"), ensure_ascii=False, indent=2
    ).encode()
    return package, blobs


def write_fixture_package(
    *,
    out_dir: Path,
    package: SpikeScenePackageV1,
    blobs: dict[str, bytes],
) -> Path:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, data in blobs.items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    # license notice stub
    (out_dir / "LICENSE_NOTICE.md").write_text(
        "# RENDER-001 fixture attribution\n\n"
        "Furniture: miniapp COS pack (see `_asset-cache/furniture-notices.json`).\n"
        "PBR: Sketchfab CC-BY-4.0 (see `_asset-cache/pbr-notices.json`).\n"
        f"package_content_hash: `{package.package_content_hash}`\n",
        encoding="utf-8",
    )
    return out_dir


def build_all_fixtures(
    *,
    db: Session,
    fixtures_root: Path,
    cache_root: Path | None = None,
    seed_dirs: list[Path] | None = None,
    git_commit: str = "local",
) -> list[SpikeScenePackageV1]:
    # package.json 中大文件路径固定为 ../_asset-cache/by-hash/...，故 cache 必须在 fixtures_root 下
    cache_root = cache_root or (fixtures_root / "_asset-cache")
    if cache_root.resolve() != (fixtures_root / "_asset-cache").resolve():
        raise ValueError("cache_root must be fixtures_root/_asset-cache for relative package paths")
    resolved_seeds = seed_dirs or [
        cache_root / "furniture",
        cache_root / "pbr",
    ]
    ready_assets, ready_materials = load_ready_catalog(db)
    packages: list[SpikeScenePackageV1] = []
    for defn in fixture_definitions():
        package, blobs = build_spike_package(
            defn=defn,
            ready_assets=ready_assets,
            ready_materials=ready_materials,
            cache_root=cache_root,
            seed_dirs=resolved_seeds,
            git_commit=git_commit,
        )
        write_fixture_package(
            out_dir=fixtures_root / defn.fixture_id,
            package=package,
            blobs=blobs,
        )
        packages.append(package)
    # index
    index = {
        "fixtures": [
            {
                "fixture_id": p.fixture_id,
                "package_content_hash": p.package_content_hash,
                "scene_spec_content_hash": p.scene_spec_content_hash,
                "preview_glb_hash": p.preview_glb_hash,
                "compiler_manifest_hash": p.compiler_manifest_hash,
            }
            for p in packages
        ]
    }
    (fixtures_root / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return packages
