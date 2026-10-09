"""历史冻结输入夹具；只修改测试明确给出的字段，不求解、不绑定资产。"""

import json
from pathlib import Path

from app.domains.scenes.canonical import content_hash
from app.domains.scenes.schemas import SceneSpecV1
from app.domains.scenes.schemas_v2 import SceneSpecV2

GOLDEN = Path(__file__).parents[1] / "domains/scenes/golden"


def frozen_scene(name="rect_room_v2"):
    suffix = ".scene.json" if name.endswith("v2") else ".canonical.json"
    data = json.loads((GOLDEN / (name + suffix)).read_text())
    cls = SceneSpecV2 if name.endswith("v2") else SceneSpecV1
    return rehash(cls.model_validate(data))


def rehash(spec):
    normalized = type(spec).model_validate(spec.model_dump(mode="python"))
    for field in type(spec).model_fields:
        setattr(spec, field, getattr(normalized, field))
    spec.metadata.content_hash = content_hash(spec)
    return spec


def set_layout(spec, layout):
    from dataclasses import asdict

    from app.domains.scenes.schemas import FurnitureInstance

    instances = []
    for item in layout.items:
        data = asdict(item)
        data = {k: v for k, v in data.items() if k in FurnitureInstance.model_fields}
        data.update(
            world_x_mm=item.x_mm + layout.origin_world_x,
            world_z_mm=item.y_mm + layout.origin_world_y,
            source="layout_solver",
        )
        instances.append(FurnitureInstance.model_validate(data))
    spec.design.furniture_instances = instances
    spec.design.layout_structure_hash = spec.metadata.structure_hash = layout.structure_hash
    spec.design.layout_revision = spec.metadata.layout_revision = layout.layout_revision
    spec.design.layout_origin_world_x_mm = layout.origin_world_x
    spec.design.layout_origin_world_y_mm = layout.origin_world_y
    for field in ("schema_version", "catalog_version", "ruleset_version"):
        setattr(spec.design, "layout_" + field, getattr(layout, field))
        setattr(spec.metadata.input_contract, "layout_" + field, getattr(layout, field))


def set_camera(spec, viewport):
    from app.domains.scenes.schemas import PlanPointMm, Vec3Mm

    spec.presentation.viewport_contract = viewport
    camera = spec.presentation.camera
    camera.eye_mm = Vec3Mm(**viewport.eye_mm.model_dump())
    camera.target_mm = Vec3Mm(**viewport.target_mm.model_dump())
    camera.plan_eye = PlanPointMm(x=viewport.eye_mm.x, y=viewport.eye_mm.z)
    camera.plan_target = PlanPointMm(x=viewport.target_mm.x, y=viewport.target_mm.z)
    camera.eye_height_mm.value = viewport.eye_mm.y
    camera.target_height_mm.value = viewport.target_mm.y
    camera.fov_horizontal_deg.value = viewport.fov_horizontal_deg
