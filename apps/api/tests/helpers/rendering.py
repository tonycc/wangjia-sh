"""渲染测试的当前 SceneSpec V2 冻结夹具。

仅供测试使用：直接构造 ORM job/scene 的单元测试也必须满足生产的完整用户相机
与冻结输入契约，禁止借测试恢复已经删除的运行时相机推导分支。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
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
from app.domains.rendering.furniture_layout import (
    FurnitureLayout,
    layout_structure_hash,
    solve_room_layout,
)
from app.domains.rendering.perspective import (
    CAMERA_CONTRACT_VERSION,
    CameraXY,
    camera_for_room,
    camera_obstacles_for_layout,
    structural_camera_obstacles,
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
from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.builder_v2 import build_scene_spec_v2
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
    model: SpatialModel = SpatialModelBuilder().build(
        structure_snapshot_source(structure)
    )
    room = next(
        (item for item in model.rooms if item.id == scene.structure_room_id),
        None,
    )
    if room is None:
        raise AssertionError("测试 scene 的 structure_room_id 不存在")

    structure_hash = layout_structure_hash(structure_snapshot_source(structure))
    layout: FurnitureLayout = solve_room_layout(
        room,
        structure_hash,
        room_label=scene.room_type or room.name,
    )
    size_contract = render_size_contract()
    if camera_xy is None:
        # 与生产相机选择共用避障逻辑。家具目录放大后固定测试坐标可能落入家具，
        # 管线测试关注状态机而非某个历史坐标，因此自动选取并继续严格校验安全点。
        camera = camera_for_room(
            room,
            size_contract.logical_viewport[0],
            size_contract.logical_viewport[1],
            eye_height=camera_eye_height_mm / 1000.0,
            fov_deg=camera_fov_horizontal_deg,
            obstacles=[
                *camera_obstacles_for_layout(layout),
                *structural_camera_obstacles(model, room),
            ],
        )
        camera_xy = (
            (camera.eye[0] * 1000.0, camera.eye[2] * 1000.0),
            (camera.target[0] * 1000.0, camera.target[2] * 1000.0),
        )
        camera_target_height_mm = camera_eye_height_mm * 0.8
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
    build_input = SceneSpecBuildInput(
        structure_snapshot_id=structure.id,
        structure_hash=structure_hash,
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        style_template_id=job.style_template_id,
        style_template_code=style.code if style is not None else "modern_minimal",
        style_prompt_config=style.prompt_config if style is not None else {},
        camera_xy=camera_xy,
    )
    spec = build_scene_spec_v2(
        replace(build_input, viewport_contract=viewport),
        input_contract=contract,
        style_name=style.name if style is not None else "现代简约",
        room_type=scene.room_type,
    )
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
        "model": (
            model_snapshot
            if model_snapshot is not None
            else existing.get("model") or {}
        ),
        "size_contract": size_payload,
        "input_contract": contract.model_dump(mode="json"),
    }
    db_session.commit()
