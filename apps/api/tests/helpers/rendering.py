"""渲染测试的当前 SceneSpec V2 冻结夹具。

仅供测试使用：直接构造 ORM job/scene 的单元测试也必须满足生产的完整用户相机
与冻结输入契约，禁止借测试恢复已经删除的运行时相机推导分支。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.floorplans.openings import KUJIALE_OPENING_PARSER_VERSION
from app.domains.rendering.config_freeze import (
    RENDER_CONFIG_SNAPSHOT_V1,
)
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    CONTROL_RENDERER_VERSION,
)
from app.domains.rendering.control_maps import SpatialModel, SpatialModelBuilder
from app.domains.rendering.layout_model import (
    FurnitureLayout,
    layout_structure_hash,
)
from app.domains.rendering.perspective import (
    CAMERA_CONTRACT_VERSION,
    CameraXY,
)
from app.domains.rendering.prompt import (
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
)
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_VERSION
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
    build_camera_viewport_contract,
    render_size_contract,
)
from app.domains.scenes.schemas_v2 import FrozenInputContractV2
from app.domains.scenes.service import SceneSpecSnapshotService


def frozen_pipeline_kwargs(job: db_models.RenderJob) -> dict[str, Any]:
    snapshot = job.renderer_config_snapshot_json
    if not isinstance(snapshot, dict):
        raise AssertionError("测试 job 缺少 renderer_config_snapshot_json")
    return {
        "model_snapshot": snapshot.get("model") or {},
        "control_map_style": str(snapshot["control_map_style"]),
        "furniture_control_style": str(snapshot["furniture_control_style"]),
        "render_mode": str(snapshot["render_mode"]),
    }


def freeze_scene_for_test(
    db_session: Session,
    job: db_models.RenderJob,
    scene: db_models.RenderScene,
    *,
    camera_xy: CameraXY | None,
    camera_eye_height_mm: float = 1600.0,
    camera_target_height_mm: float = 1000.0,
    camera_fov_horizontal_deg: float = 65.0,
    control_map_style: str = "solid",
    furniture_control_style: str = "semantic_footprint_v1",
    render_mode: str = "edit",
    model_snapshot: dict[str, Any] | None = None,
) -> None:
    structure = job.structure_snapshot
    if structure is None:
        raise AssertionError("测试 job 缺少 structure_snapshot")
    model: SpatialModel = SpatialModelBuilder().build(structure_snapshot_source(structure))
    room = next(
        (item for item in model.rooms if item.id == scene.structure_room_id),
        None,
    )
    if room is None:
        raise AssertionError("测试 scene 的 structure_room_id 不存在")

    structure_hash = layout_structure_hash(structure_snapshot_source(structure))
    # 管线状态机测试只消费显式冻结输入，不再运行布局求解。
    layout = FurnitureLayout(
        room_id=room.id, items=[], structure_hash=structure_hash, origin_world_x=0, origin_world_y=0
    )
    size_contract = render_size_contract()
    if camera_xy is None:
        camera_xy = (
            (room.polygon[0].x + 500, room.polygon[0].y + 500),
            (room.polygon[0].x + 1500, room.polygon[0].y + 1500),
        )
    size_payload = size_contract.to_dict()
    size_hash = hashlib.sha256(
        json.dumps(
            size_payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    contract = FrozenInputContractV2(
        structure_parser_version=KUJIALE_OPENING_PARSER_VERSION,
        layout_schema_version=layout.schema_version,
        layout_catalog_version=layout.catalog_version,
        layout_ruleset_version=layout.ruleset_version,
        camera_contract_version=CAMERA_CONTRACT_VERSION,
        viewport_contract_version=CAMERA_VIEWPORT_CONTRACT_VERSION,
        control_bundle_schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        control_renderer_version=CONTROL_RENDERER_VERSION,
        semantic_palette_version=SEMANTIC_PALETTE_VERSION,
        control_map_style=control_map_style,
        furniture_control_style=furniture_control_style,
        render_mode=render_mode,
        prompt_template_version=RENDER_PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=RENDER_PROMPT_TEMPLATE_HASH,
        size_contract=size_payload,
        size_contract_hash=size_hash,
    )
    viewport = build_camera_viewport_contract(
        room=room,
        spatial_model=model,
        layout=layout,
        structure_hash=structure_hash,
        layout_revision=layout.layout_revision,
        camera_preset_id="user-selected",
        camera_xy=camera_xy,
        eye_height_mm=camera_eye_height_mm,
        target_height_mm=camera_target_height_mm,
        fov_horizontal_deg=camera_fov_horizontal_deg,
    )
    style = job.style_template
    from app.domains.scenes.schemas import SceneRoom
    from tests.helpers.frozen_scene import frozen_scene, rehash, set_camera, set_layout

    spec = frozen_scene()
    spec.metadata.structure_snapshot_id = structure.id
    spec.metadata.style_template_id = job.style_template_id
    spec.metadata.style_template_code = style.code if style is not None else "modern_minimal"
    spec.metadata.input_contract = contract
    spec.structure.rooms = [
        SceneRoom(
            id=room.id,
            name=room.name,
            room_type=room.room_type,
            area_m2=room.area,
            polygon=[{"x": p.x, "y": p.y} for p in room.polygon],
            is_target=True,
        )
    ]
    spec.structure.walls = []
    spec.structure.openings = []
    spec.structure.structural_elements = []
    set_layout(spec, layout)
    set_camera(spec, viewport)
    from app.domains.rendering.prompt_preview import build_frozen_scene_prompt_preview
    from app.domains.scenes.schemas import PlanPointMm

    templates = frozen_scene().structure.openings
    spec.structure.openings = [
        next(t for t in templates if t.kind == opening.kind).model_copy(
            update={
                "id": opening.id,
                "host_wall_ids": [],
                "segment_xy": [PlanPointMm(x=p.x, y=p.y) for p in opening.points],
                "source_snapshot_hash": structure_hash,
            }
        )
        for opening in model.openings
        if opening.kind in ("door", "window")
    ]
    preview = build_frozen_scene_prompt_preview(
        spec,
        style_name=spec.design.style_name,
        style_prompt_config=spec.design.style_prompt_config,
        style_kit_config=None,
    )
    spec.design.frozen_prompt = preview.prompt
    spec.design.frozen_negative_prompt = preview.negative_prompt
    rehash(spec)
    row = SceneSpecSnapshotService(db_session).create(
        tenant_id=job.tenant_id,
        spec=spec,
    )
    scene.scene_spec_snapshot_id = row.id
    scene.camera_params = {
        "v": 3,
        "eye": [camera_xy[0][0], camera_xy[0][1]],
        "target": [camera_xy[1][0], camera_xy[1][1]],
        "eye_height_mm": camera_eye_height_mm,
        "target_height_mm": camera_target_height_mm,
        "fov_horizontal_deg": camera_fov_horizontal_deg,
        "selection_mode": "user",
    }
    existing = (
        dict(job.renderer_config_snapshot_json)
        if isinstance(job.renderer_config_snapshot_json, dict)
        else {}
    )
    job.renderer_config_snapshot_json = {
        **existing,
        "version": RENDER_CONFIG_SNAPSHOT_V1,
        "control_map_style": control_map_style,
        "furniture_control_style": furniture_control_style,
        "render_mode": render_mode,
        "model": (model_snapshot if model_snapshot is not None else existing.get("model") or {}),
        "size_contract": size_payload,
        "input_contract": contract.model_dump(mode="json"),
    }
    db_session.commit()


def seed_history_job(db, user, *, tenant_id, room_types=("living_room",)):
    """建立历史任务测试数据；冻结场景来自 M2 夹具，没有建单/求解入口。"""
    from uuid import uuid4

    from app.domains.floorplans.service import FloorPlanService
    from app.domains.quotas.service import QuotaService
    from app.domains.rendering.config_freeze import build_renderer_config_snapshot
    from app.integrations.kujiale.cache import KujialeCache
    from app.integrations.kujiale.mock import MockKujialeAdapter
    from tests.helpers.frozen_scene import frozen_scene, rehash

    floorplans = FloorPlanService(db, MockKujialeAdapter(), KujialeCache(db))
    snapshot = floorplans.create_snapshots("kjl-sz-sunshine-a2")
    from app.domains.styles.seed import seed_default_style_templates

    seed_default_style_templates(db)
    db.flush()
    config = build_renderer_config_snapshot(db, tenant_id)
    config["input_contract"] = frozen_scene().metadata.input_contract.model_dump(mode="json")
    job = db_models.RenderJob(
        id=str(uuid4()),
        tenant_id=tenant_id,
        user_id=user.id,
        floor_plan_snapshot_id=snapshot.floor_plan_snapshot.id,
        structure_snapshot_id=snapshot.structure_snapshot.id,
        style_template_id="style-modern-minimal",
        status="QUEUED",
        renderer_config_snapshot_json=config,
    )
    db.add(job)
    db.flush()
    for room_type in room_types:
        spec = frozen_scene()
        spec.metadata.structure_snapshot_id = snapshot.structure_snapshot.id
        # 保留样本的全部几何、相机、家具和冻结提示词；仅替换数据库身份与输入配方。
        spec.metadata.input_contract = FrozenInputContractV2.model_validate(
            config["input_contract"]
        )
        rehash(spec)
        row = SceneSpecSnapshotService(db).create(tenant_id=tenant_id, spec=spec)
        db.add(
            db_models.RenderScene(
                id=str(uuid4()),
                render_job_id=job.id,
                structure_room_id=spec.structure.rooms[0].id,
                room_type=room_type,
                scene_spec_snapshot_id=row.id,
                status="PENDING",
                camera_params={
                    "v": 3,
                    "eye": [4500, 3500],
                    "target": [3000, 2500],
                    "eye_height_mm": 1600,
                    "target_height_mm": 1000,
                    "fov_horizontal_deg": 65,
                    "selection_mode": "user",
                },
            )
        )
    db.flush()
    QuotaService(db, 10).deduct_for_render_job(user.id, job.id)
    db.commit()
    return job
