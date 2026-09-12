import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.logging import log_event
from app.core.storage import Storage, StorageObjectNotFoundError
from app.db import models as db_models
from app.domains.outbox.service import OutboxService
from app.domains.quotas.service import QuotaReversalError, QuotaService
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import RENDER_CONFIG_SNAPSHOT_V1
from app.domains.rendering.control_bundle import (
    DELIVERY_MODEL_INPUT,
    SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS,
    SUPPORTED_CONTROL_RENDERER_VERSIONS,
    ControlMapAsset,
    ControlMapBuildError,
    _derive_bundle_hash,
    build_control_bundle,
    bundle_for_delivery,
    load_style_reference_input,
    uses_geometry_control_maps,
)
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    StructuralElementGeometry,
    WallGeometry,
    select_target_room,
)
from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    FurnitureLayout,
    layout_structure_hash,
)
from app.domains.rendering.glb_rasterizer import (
    GeometryControlMaps,
    GlbMesh,
    GlbRasterizeError,
    parse_glb_mesh,
    rasterize_geometry_control_maps,
)
from app.domains.rendering.materialized_input import (
    CONTROL_MAPS_SENT_SCHEMA_V3,
    CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY,
    MaterializedRenderInput,
)
from app.domains.rendering.perspective import (
    SUPPORTED_CAMERA_CONTRACT_VERSIONS,
    CameraXY,
)
from app.domains.rendering.preflight import check_camera, run_preflight
from app.domains.rendering.prompt import (
    RenderPrompt,
    planned_model_input_map_ids_from_spec,
    sent_prompt_with_appearance_regions,
)
from app.domains.rendering.quality import (
    QualityChecker,
    QualityCheckError,
)
from app.domains.rendering.quality_gate import (
    QUALITY_MODE_ENFORCE,
    QUALITY_MODE_OFF,
    QualityGateConfigError,
    quality_gate_modes_from_renderer_snapshot,
)
from app.domains.rendering.quality_report import canonical_json_sha256 as _canonical_json_sha256
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.semantic_map import SUPPORTED_SEMANTIC_PALETTE_VERSIONS
from app.domains.rendering.service import RenderJobNotFoundError
from app.domains.rendering.size_contract import SizeContract
from app.domains.rendering.state_machine import (
    TERMINAL_RENDER_JOB_STATUSES,
    ensure_render_job_transition_allowed,
)
from app.domains.rendering.structure_validation import (
    STRUCTURE_EMPTY,
    STRUCTURE_ROOM_INVALID,
    STRUCTURE_ROOM_MISSING,
    validate_room,
)
from app.domains.rendering.viewport_contract import (
    CAMERA_VIEWPORT_CONTRACT_VERSION,
)
from app.domains.scenes.schemas_v2 import FrozenInputContractV2, SceneSpecV2
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderControlMap,
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
)
from app.integrations.ai_render.capabilities import get_capabilities

ASSET_EXTENSIONS_BY_MIME_TYPE = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

# 异步 shadow 质量评测事件(阶段 B1 / Task B1.6,设计 §4 顺序 1-2):资产完成
# 既有选择流程时,与资产落库同一事务写入 outbox;独立 quality worker 消费。
# 覆盖范围决策(冻结):只对**完成选择流程的 selected 终态资产**发事件——
# 中间 candidate 与质检 rejected 资产同样补齐留痕列(供审计/离线评测),
# 但不发在线评测事件:rejected 字节已被既有 hard gate 裁决(失败码落 scene);
# 它们的 shadow 评测属 B1.7 离线评测集范畴,不在线补发。
QUALITY_REQUESTED_EVENT_TYPE = "render_asset.quality_requested"


class InputSnapshotInvalidError(Exception):
    """当前冻结输入缺失、损坏或版本不受支持时稳定失败。"""


def renderer_config_snapshot_hash(snapshot: object) -> str | None:
    """job 冻结 renderer_config 快照的 canonical SHA-256(Q0 对账基准)。

    与 quality_report.canonical_json_sha256 同一序列化语义(UTF-8 原文、
    递归键字典序、紧凑分隔符)——attempt.renderer_config_hash 与
    asset.renderer_config_hash 的留痕值、Q0 对 job 快照的重算值必须三方
    同源,唯一事实源就是这个函数。快照非 dict(未冻结)→ None。
    """
    if not isinstance(snapshot, dict):
        return None
    return _canonical_json_sha256(snapshot)


def _size_pair(value: object) -> tuple[int, int]:
    """冻结 size_contract 的宽高字段 → (width, height)。只接受恰两个数值——
    tuple() 直转会把字符串拆成逐字符元组(残缺快照静默通过),故显式校验。"""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"size pair expected, got {value!r}")
    width, height = value
    if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
        raise TypeError(f"numeric size pair expected, got {value!r}")
    return int(width), int(height)


def _spec_camera_xy(spec: SceneSpecV2) -> CameraXY:
    """读取冻结的完整用户相机。"""
    viewport = spec.presentation.viewport_contract
    return (
        (viewport.eye_mm.x, viewport.eye_mm.z),
        (viewport.target_mm.x, viewport.target_mm.z),
    )


def _spec_camera_render_parameters(
    spec: SceneSpecV2,
) -> tuple[float, float, float]:
    """返回控制图消费的冻结眼高、注视高度与水平 FOV。"""
    viewport = spec.presentation.viewport_contract
    return (
        viewport.eye_mm.y / 1000,
        viewport.target_mm.y / 1000,
        viewport.fov_horizontal_deg,
    )


def _camera_hash(camera_xy: CameraXY | None) -> str:
    """机位 hash(参与 bundle_hash):取整后序列化——冻结 spec 经 canonical 3 位小数
    往返与运行时相机可能在末位浮点抖动(1e-13 mm 量级),取整抹平,保同源性。"""
    if camera_xy is None:
        canonical = "none"
    else:
        (eye_x, eye_y), (target_x, target_y) = camera_xy
        canonical = repr((round(eye_x), round(eye_y), round(target_x), round(target_y)))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _camera_hash_for_spec(
    spec: SceneSpecV2 | None,
    camera_xy: CameraXY | None,
) -> str:
    if spec is not None:
        return spec.presentation.viewport_contract.camera_hash
    return _camera_hash(camera_xy)


def _layout_from_spec(spec: SceneSpecV2) -> FurnitureLayout | None:
    """从冻结 SceneSpec 的 design 层重建 FurnitureLayout(用户确认的摆位固化于此)。

    重建是**纯数据搬运**(不再求解):房间局部坐标/朝向/尺寸逐字段拷贝,
    layout_revision/structure_hash/origin/版本号原样回填——与 freeze 时
    solve_room_layout 的产出结构一致,供控制图块/prompt/spots 消费。
    """
    target = next((room for room in spec.structure.rooms if room.is_target), None)
    if target is None:
        return None
    design = spec.design
    items = [
        FurnitureItem(
            slot_id=instance.slot_id,
            name=instance.name,
            role=instance.role,
            x_mm=instance.x_mm,
            y_mm=instance.y_mm,
            width_mm=round(instance.width_mm),
            depth_mm=round(instance.depth_mm),
            height_mm=round(instance.height_mm),
            orientation_deg=instance.orientation_deg,
            asset_id=instance.asset_id,
            default_orientation_deg=float(
                getattr(instance, "default_orientation_deg", 0.0) or 0.0
            ),
            required_category=getattr(instance, "required_category", None),
            room_type_code=getattr(instance, "room_type_code", None),
            zone_id=getattr(instance, "zone_id", None),
            zone_type_code=getattr(instance, "zone_type_code", None),
            spatial_context_hash=getattr(instance, "spatial_context_hash", None),
            mounting_mode=getattr(instance, "mounting_mode", None),
            base_elevation_mm=getattr(instance, "base_elevation_mm", None),
            support_slot_id=getattr(instance, "support_slot_id", None),
            placement_profile=getattr(instance, "placement_profile", None),
            placement_rule_version=getattr(instance, "placement_rule_version", None),
            group_id=getattr(instance, "group_id", None),
            parent_slot_id=getattr(instance, "parent_slot_id", None),
            seat_index=getattr(instance, "seat_index", None),
            dining_rule_version=getattr(instance, "dining_rule_version", None),
            sofa_geometry=getattr(instance, "sofa_geometry", None),
        )
        for instance in design.furniture_instances
    ]
    return FurnitureLayout(
        room_id=target.id,
        items=items,
        structure_hash=design.layout_structure_hash,
        origin_world_x=design.layout_origin_world_x_mm,
        origin_world_y=design.layout_origin_world_y_mm,
        schema_version=design.layout_schema_version,
        catalog_version=design.layout_catalog_version,
        ruleset_version=design.layout_ruleset_version,
        layout_revision=design.layout_revision,
        skipped=[],
    )


def _spec_uses_ai_control_renderer(spec: SceneSpecV2) -> bool:
    """冻结版本为 v6 才装载 ai_control / appearance_ref；缺 metadata 时保持显式装载（单测）。"""
    from app.domains.rendering.control_bundle import uses_ai_control_renderer

    version = getattr(
        getattr(getattr(spec, "metadata", None), "input_contract", None),
        "control_renderer_version",
        None,
    )
    if version is None:
        return True
    return uses_ai_control_renderer(version)


def _rasterize_geometry_maps_for_bundle(
    *,
    control_renderer_version: str,
    spatial_model: SpatialModel,
    room_type: str,
    size_contract: SizeContract,
    room_id: str | None,
    camera_xy: CameraXY | None,
    furniture_layout: FurnitureLayout | None,
    camera_eye_height_m: float | None,
    camera_target_height_m: float | None,
    camera_fov_horizontal_deg: float | None,
    furniture_meshes: dict[str, GlbMesh] | None,
) -> GeometryControlMaps | None:
    """v7 且 layout/相机齐全时栅格化几何控制图；v5/v6 不调用。缺图 fail-closed。"""
    if not uses_geometry_control_maps(control_renderer_version):
        return None
    if furniture_layout is None or camera_xy is None:
        return None
    width, height = size_contract.provider_input
    geometry_maps = rasterize_geometry_control_maps(
        spatial_model,
        room_type,
        width,
        height,
        room_id=room_id,
        camera_xy=camera_xy,
        furniture_layout=furniture_layout,
        camera_eye_height_m=camera_eye_height_m,
        camera_target_height_m=camera_target_height_m,
        camera_fov_horizontal_deg=camera_fov_horizontal_deg,
        furniture_meshes=furniture_meshes,
    )
    if geometry_maps is None:
        raise ControlMapBuildError(
            "v7 几何控制图栅格化失败: "
            f"room_id={room_id!r} room_type={room_type!r}"
        )
    return geometry_maps


def _load_furniture_meshes_from_storage(
    storage: Storage | None, spec: SceneSpecV2
) -> dict[str, GlbMesh]:
    """按冻结 spec 的 furniture_artifacts 钉定（content_hash）装载 ai_control GLB 网格。

    M4-2/B1：只取 purpose=ai_control 的 artifact；字节必须按钉定的 object_path 读取
    （同一冻结场景重复渲染取到相同字节），不得实时 re-resolve。hash 不符、404、
    GLB 解析失败一律 fail-closed（禁止静默回退 footprint，以免与冻结 Prompt 矛盾）。
    StorageBackendError（5xx/超时）不捕获，上抛触发 worker 重试。

    ai_control.glb 顶点已是 canonical（派生 _canonicalize 已把 scale/offset 烘焙进
    顶点、导出 export_apply=True），此处直接使用解析结果，不做源→canonical 二次归一。
    摆放时按布局 footprint 分轴缩放（见 furniture_fit_scale）。

    模块级（storage 参数化）：生产（pipeline 实例方法薄包装）与 Q0 回放
    （workers/quality_tasks）共用同一口径。
    """
    if not _spec_uses_ai_control_renderer(spec):
        return {}
    furniture_artifacts = getattr(spec.design, "furniture_artifacts", None) or {}
    has_ai_control = any(
        snapshot.purpose == "ai_control" and snapshot.object_path
        for snapshots in furniture_artifacts.values()
        for snapshot in snapshots
    )
    if not has_ai_control:
        return {}
    open_object = getattr(storage, "open_object", None) if storage else None
    if not callable(open_object):
        raise ControlMapBuildError(
            "冻结 ai_control 存在但对象存储不可用",
            error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
        )
    meshes: dict[str, GlbMesh] = {}
    for slot_id, snapshots in furniture_artifacts.items():
        ai_control = next(
            (s for s in snapshots if s.purpose == "ai_control"), None
        )
        if ai_control is None or not ai_control.object_path:
            continue
        try:
            data = read_frozen_artifact(
                storage,
                ai_control.object_path,
                ai_control.content_hash,
                expected_byte_size=getattr(ai_control, "byte_size", None),
            )
            meshes[slot_id] = parse_glb_mesh(data)
        except FrozenArtifactHashMismatchError as exc:
            raise ControlMapBuildError(
                f"ai_control 内容 hash 与冻结快照不一致: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
            ) from exc
        except FrozenArtifactTooLargeError as exc:
            raise ControlMapBuildError(
                f"ai_control 对象过大: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
            ) from exc
        except StorageObjectNotFoundError as exc:
            raise ControlMapBuildError(
                f"ai_control 对象不可读: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
            ) from exc
        except GlbRasterizeError as exc:
            raise ControlMapBuildError(
                f"ai_control GLB 解析失败: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_FAILED,
            ) from exc
    return meshes


def _load_appearance_refs_from_storage(
    storage: Storage | None, spec: SceneSpecV2, layout: FurnitureLayout | None
) -> tuple[list, list]:
    """按冻结 appearance_delivery_plan 严格物化 appearance_ref（M4-5/P1-6 fail-closed）。

    冻结时一次 top-K 落定 plan（顺序即投递顺序），运行时只完整执行：
    - 不重新排序、不重跑 top-K、不跳过失败项（禁压缩图序导致 prompt/实发错位）。
    - 对象 404 / hash 不符 / 解码失败 → ControlMapBuildError（付费模型调用前终止）。
    - 存储 5xx/超时（StorageBackendError）→ 原样上抛，交 worker 重试。
    - plan 为空（冻结时本无 appearance_ref）→ 返回空，prompt 不声明外观图。

    返回 (主推 primary 列表, contact sheet 源图列表)，元素 AppearanceRefInput。
    模块级（storage 参数化）：生产与 Q0 回放共用同一口径（M4-5）。
    """
    from app.domains.rendering.control_bundle import AppearanceRefInput

    if not _spec_uses_ai_control_renderer(spec):
        return [], []
    open_object = getattr(storage, "open_object", None) if storage else None
    plan = list(getattr(spec.design, "appearance_delivery_plan", None) or [])
    if not plan:
        # 冻结时本无 appearance_ref：合法，返回空，prompt 不声明外观图。
        return [], []
    # plan 非空就必须完整物化——缺 storage/layout 不能静默丢图（否则带声明外观图的
    # 冻结 prompt 调付费模型，图序错位）。fail-closed；StorageBackendError 由调用处上抛。
    if not callable(open_object) or layout is None:
        raise ControlMapBuildError(
            "冻结 appearance_delivery_plan 非空但存储/布局不可用，无法物化外观图",
            error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
        )
    furniture_artifacts = getattr(spec.design, "furniture_artifacts", None) or {}

    def _snapshot_for(slot_id: str):
        snapshots = furniture_artifacts.get(slot_id) or []
        return next((s for s in snapshots if s.purpose == "appearance_ref"), None)

    def _materialize(slot_id: str):
        snapshot = _snapshot_for(slot_id)
        if snapshot is None or not snapshot.object_path:
            raise ControlMapBuildError(
                f"冻结 appearance_ref 快照缺失: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
            )
        try:
            data = read_frozen_artifact(
                storage,
                snapshot.object_path,
                snapshot.content_hash,
                expected_byte_size=getattr(snapshot, "byte_size", None),
            )
        except StorageObjectNotFoundError as exc:
            # 对象 404：确定性失败（不调用模型）。
            raise ControlMapBuildError(
                f"冻结 appearance_ref 对象不存在: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
            ) from exc
        except FrozenArtifactTooLargeError as exc:
            raise ControlMapBuildError(
                f"冻结 appearance_ref 超过大小上限: slot_id={slot_id!r}",
                error_code=error_codes.INPUT_CONTROL_MAP_FAILED,
            ) from exc
        # FrozenArtifactHashMismatchError 由调用方按 slot 语境包装；
        # StorageBackendError（5xx/超时）不在此捕获——向上抛触发 worker 重试。
        return snapshot, data

    primary: list = []
    sheet: list = []
    for item in plan:
        if item.delivery_kind == "primary":
            slot_id = item.slot_ids[0]
            name = item.furniture_names[0] if item.furniture_names else slot_id
            try:
                snapshot, data = _materialize(slot_id)
            except FrozenArtifactHashMismatchError as exc:
                raise ControlMapBuildError(
                    f"appearance_ref hash 不一致: slot_id={slot_id!r}",
                    error_code=error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
                ) from exc
            primary.append(
                AppearanceRefInput(
                    png_bytes=data,
                    content_hash=snapshot.content_hash,
                    width=int(getattr(snapshot, "width", 0) or 0),
                    height=int(getattr(snapshot, "height", 0) or 0),
                    object_path=snapshot.object_path,
                    slot_id=slot_id,
                    furniture_name=name,
                )
            )
        else:  # contact_sheet：任一源图失败整张失败（禁缩水拼图）
            name_by_slot = dict(zip(item.slot_ids, item.furniture_names, strict=False))
            for slot_id in item.slot_ids:
                try:
                    snapshot, data = _materialize(slot_id)
                except FrozenArtifactHashMismatchError as exc:
                    raise ControlMapBuildError(
                        f"appearance_ref(sheet) hash 不一致: slot_id={slot_id!r}",
                        error_code=error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
                    ) from exc
                sheet.append(
                    AppearanceRefInput(
                        png_bytes=data,
                        content_hash=snapshot.content_hash,
                        width=int(getattr(snapshot, "width", 0) or 0),
                        height=int(getattr(snapshot, "height", 0) or 0),
                        object_path=snapshot.object_path,
                        slot_id=slot_id,
                        furniture_name=name_by_slot.get(slot_id, slot_id),
                    )
                )
    return primary, sheet


def _geometry_source_slots(
    layout: FurnitureLayout | None, furniture_meshes: dict[str, object]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """M4-5/D4：semantic 图逐实例来源——(真几何 slot 列表, footprint 回退 slot 列表)。

    真几何 = 有 ai_control mesh 且存在于 layout 的 slot；footprint = 其余 layout slot。
    排序确定性，供 provenance 区分（spec §10 红线）。模块级：生产与 Q0 回放共用。
    """
    if layout is None:
        return (), ()
    layout_slots = {item.slot_id for item in layout.items}
    real = tuple(sorted(s for s in furniture_meshes.keys() if s in layout_slots))
    footprint = tuple(sorted(layout_slots - set(real)))
    return real, footprint


def _control_map_path(
    job_id: str, scene_id: str, attempt_no: int, order: int, asset: ControlMapAsset
) -> str:
    """控制图对象存储路径（v3：按 order + role + map_id 摘要，同 role 多图不互覆）。

    M4-4 修复：appearance_ref 多张同 role，旧路径 {attempt}-{role}.png 互相覆盖只留
    最后一张。map_id 为 bundle 内唯一键，取其摘要入路径保证唯一且稳定（可复现）。
    主渲染与 Q0 回放共用同一推导。
    """
    map_hash = hashlib.sha256(asset.map_id.encode("utf-8")).hexdigest()[:12]
    return (
        f"render-jobs/{job_id}/control-maps/{scene_id}/"
        f"{attempt_no}-{order:02d}-{asset.role}-{map_hash}.png"
    )


def _materialized_sent_input(
    assets: tuple[ControlMapAsset, ...] | list[ControlMapAsset],
    *,
    object_path_by_map_id: dict[str, str] | None = None,
    real_geometry_slot_ids: tuple[str, ...] = (),
    footprint_slot_ids: tuple[str, ...] = (),
) -> MaterializedRenderInput:
    """由实发 ControlMapAsset 生成唯一输入清单（provenance / Q0 / 图序同源）。"""
    return MaterializedRenderInput.from_sent_assets(
        assets,
        object_path_by_map_id=object_path_by_map_id,
        real_geometry_slot_ids=real_geometry_slot_ids,
        footprint_slot_ids=footprint_slot_ids,
    )


def _asset_provenance_manifest(quality: dict) -> dict:
    """资产 provenance：schema_version + 类型化 control_maps_sent。"""
    manifest = {
        "generation_attempt_id": quality.get("generation_attempt_id"),
        "control_maps_sent": quality.get("control_maps_sent") or [],
    }
    schema = quality.get(CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY)
    if schema:
        manifest[CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY] = schema
    return manifest


def _inherited_generation_quality_context(
    source: db_models.RenderAsset, *, renderer_config_hash: str
) -> dict:
    """repair B 继承源 generation 的 Q0 事实源，含 schema_version。"""
    provenance = (
        source.provenance_manifest_json
        if isinstance(source.provenance_manifest_json, dict)
        else {}
    )
    context = {
        "render_input_hash": source.render_input_hash,
        "renderer_config_hash": renderer_config_hash,
        "generation_attempt_id": provenance.get("generation_attempt_id"),
        "control_maps_sent": list(provenance.get("control_maps_sent") or []),
    }
    schema = provenance.get(CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY)
    if isinstance(schema, str) and schema.strip():
        context[CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY] = schema.strip()
    return context


# --- M4-5/P2-7：统一冻结产物读取器（生产渲染与 Q0 回放共用） ---


class FrozenArtifactTooLargeError(RuntimeError):
    """冻结产物字节数超过上限（防无界内存读取）。"""


class FrozenArtifactHashMismatchError(RuntimeError):
    """冻结产物实际 SHA-256 与冻结 content_hash 不一致（对象被覆盖/损坏）。"""

    def __init__(self, object_path: str, expected: str, actual: str) -> None:
        super().__init__(object_path)
        self.object_path = object_path
        self.expected = expected
        self.actual = actual


def read_frozen_artifact(
    storage: Storage,
    object_path: str,
    expected_content_hash: str,
    *,
    expected_byte_size: int | None = None,
    max_bytes: int = 64 * 1024 * 1024,
) -> bytes:
    """按冻结 object_path 读取产物并核对 SHA-256（+ 可选 byte_size），不相信裸路径。

    异常分类（调用方据此区分瞬时/确定失败）：
    - StorageObjectNotFoundError：对象 404（确定性，由调用方决定回退/失败）。
    - StorageBackendError：5xx/超时（瞬时，向上抛触发 worker 重试）。
    - FrozenArtifactTooLargeError / FrozenArtifactHashMismatchError：确定性内容问题。
    禁止在 hash 不符后 re-resolve 当前 active artifact——冻结 path/hash 不得漂移。
    """
    import hmac

    download = storage.open_object(object_path)
    body = download.body
    hasher = hashlib.sha256()
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = body.read(1024 * 1024) if hasattr(body, "read") else bytes(body)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise FrozenArtifactTooLargeError(object_path)
            hasher.update(chunk)
            chunks.append(chunk)
            if not hasattr(body, "read"):
                break  # 非流式 body：一次性读完即退出
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()
    if expected_byte_size is not None and total != expected_byte_size:
        # 大小不符先快速失败（不必再比 hash）；仍按内容问题处理。
        raise FrozenArtifactHashMismatchError(
            object_path, f"byte_size={expected_byte_size}", f"byte_size={total}"
        )
    actual = hasher.hexdigest()
    if not hmac.compare_digest(actual, expected_content_hash or ""):
        raise FrozenArtifactHashMismatchError(object_path, expected_content_hash, actual)
    return b"".join(chunks)


def _spatial_model_from_v2(spec: SceneSpecV2) -> SpatialModel:
    """从 V2 冻结结构事实重建控制图输入，不再重新解释 StructureSnapshot。"""

    return SpatialModel(
        rooms=[
            RoomGeometry(
                id=room.id,
                name=room.name,
                room_type=room.room_type,
                area=room.area_m2,
                polygon=[Point2D(point.x, point.y) for point in room.polygon],
                ceiling=room.ceiling,
            )
            for room in spec.structure.rooms
        ],
        walls=[
            WallGeometry(
                id=wall.id,
                curve_type=wall.curve_type,
                points=[Point2D(point.x, point.y) for point in wall.points],
                bottom_mm=float(wall.bottom_mm.value) if wall.bottom_mm else None,
                top_mm=float(wall.top_mm.value) if wall.top_mm else None,
                vertical_source=wall.top_mm.source.value if wall.top_mm else None,
                thickness=(
                    float(wall.thickness_mm.value)
                    if wall.thickness_mm is not None
                    else None
                ),
            )
            for wall in spec.structure.walls
        ],
        openings=[
            OpeningGeometry(
                id=opening.id,
                kind=opening.kind,
                points=[
                    Point2D(point.x, point.y) for point in opening.segment_xy
                ],
                host_ids=list(opening.host_wall_ids),
                raw_type=opening.raw_type,
                subtype=opening.subtype,
                sill_mm=opening.bottom_z_m * 1000,
                head_mm=opening.top_z_m * 1000,
            )
            for opening in spec.structure.openings
        ],
        structural_elements=[
            StructuralElementGeometry(
                id=element.id,
                kind=element.kind,
                polygon=[
                    Point2D(point.x, point.y) for point in element.polygon
                ],
            )
            for element in spec.structure.structural_elements
        ],
    )


class RenderPipeline:
    def __init__(
        self,
        db_session: Session,
        renderer: AiRenderAdapter,
        storage: Storage | None = None,
        design_model_storage: Storage | None = None,
        quality_checker: QualityChecker | None = None,
        control_image_size: tuple[int, int] | None = None,
        scene_lease_seconds: int = 420,
        on_scene_progress: Callable[[], None] | None = None,
        on_scene_heartbeat: Callable[[str, str], bool] | None = None,
        model_snapshot: dict | None = None,
        control_map_style: str = "solid",
        furniture_control_style: str = "semantic_footprint_v1",
        render_mode: str = "edit",
        control_url_expire_seconds: int = 1800,
        repairer: AiRenderAdapter | None = None,
        repairer_snapshot: dict | None = None,
        backup_renderer: AiRenderAdapter | None = None,
        backup_snapshot: dict | None = None,
    ) -> None:
        self.db_session = db_session
        self.renderer = renderer
        self.storage = storage
        # 渲染控制图/结果图继续落通用存储；ai_control、appearance_ref 等
        # 设计模型派生产物必须从独立模型存储读取。未配置独立桶时兼容复用
        # 通用存储，保持本地环境与历史调用方行为不变。
        self.design_model_storage = design_model_storage or storage
        self.quality_checker = quality_checker
        # 控制图画布尺寸(纵横比跟随输出 image_size, 问题 #4);None 沿用方图默认
        self.control_image_size = control_image_size
        # 场景租约时长(OPT1-5):抢占时写入 lease_expires_at = now + 该值
        self.scene_lease_seconds = scene_lease_seconds
        # 场景进度回调(OPT1-5):worker 注入以续租 per-job 锁。job 活跃时间的心跳(OPT1-6)
        # 由 pipeline 在 _claim_scene/_release_scene 内域直写,不经此回调。
        self.on_scene_progress = on_scene_progress
        # 外部模型长调用期间的续租回调。worker 使用独立 DB session 续约场景租约、
        # job.updated_at 与 Redis per-job 锁，避免 A→B→cleanup 串行调用被 watchdog 误回收。
        self.on_scene_heartbeat = on_scene_heartbeat
        # 模型配置快照(OPT1-13):protocol/model/params/unit_price,写入 RenderAttempt 留痕。
        # 只含非密钥字段(worker 从 AiModelConfig 提取时不复制 api_key_ciphertext)。
        self.model_snapshot = model_snapshot or {}
        # 当前控制图风格固定为 solid。
        self.control_map_style = control_map_style
        # 当前家具控制固定为 semantic_footprint_v1，让白模保持纯结构、只在语义图绘制家具
        # 平面落位轮廓，避免单跳模型把实体代理盒直接输出为方块家具。
        self.furniture_control_style = furniture_control_style
        # 当前三图渲染链固定使用 edit 指令式重绘。
        self.render_mode = render_mode
        # 控制图公网签名 URL 过期(OPT4-3 T3):托管硬约束的 controlImage
        # 只收公网 URL;默认 30min 覆盖并发排队窗口。仅公网 https storage 生效。
        self.control_url_expire_seconds = control_url_expire_seconds
        # 阶段 C execute 局部修复 / 备用模型适配器（可选；execute 准入校验保证配置，
        # 运行时缺失即确定性失败，绝不静默调用未准入供应商）。
        self.repairer = repairer
        self.repairer_snapshot = repairer_snapshot or {}
        self.backup_renderer = backup_renderer
        self.backup_snapshot = backup_snapshot or {}
        # 线框泄漏交付闸开关（默认 True=硬拒绝）。评测跑批期显式置 False 改为
        # shadow 记录，让 Q2/Q3 采到线框资产；生产默认保持 True 不变。

    def run(self, job_id: str) -> None:
        job = self._get_job(job_id)
        current_status = RenderJobStatus(job.status)
        if current_status in TERMINAL_RENDER_JOB_STATUSES:
            return

        self._advance_to_rendering(job)
        self.db_session.commit()
        self._render_scenes(job)
        self._summarize_job(job)
        self.db_session.commit()
        self._reverse_quota_if_pre_provider_input_failure(job)

    def _get_job(self, job_id: str) -> db_models.RenderJob:
        job = self.db_session.scalar(
            select(db_models.RenderJob)
            .where(db_models.RenderJob.id == job_id)
            .options(
                selectinload(db_models.RenderJob.structure_snapshot),
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes).selectinload(
                    db_models.RenderScene.assets
                ),
            )
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)
        return job

    def _advance_to_rendering(self, job: db_models.RenderJob) -> None:
        current_status = RenderJobStatus(job.status)
        if current_status == RenderJobStatus.CREATED:
            self._set_job_status(job, RenderJobStatus.PLAN_RESOLVED)
            current_status = RenderJobStatus.PLAN_RESOLVED
        if current_status == RenderJobStatus.PLAN_RESOLVED:
            self._set_job_status(job, RenderJobStatus.STRUCTURE_READY)
            current_status = RenderJobStatus.STRUCTURE_READY
        if current_status == RenderJobStatus.STRUCTURE_READY:
            self._set_job_status(job, RenderJobStatus.QUEUED)
            current_status = RenderJobStatus.QUEUED
        if current_status == RenderJobStatus.QUEUED:
            self._set_job_status(job, RenderJobStatus.RENDERING)

    def _render_scenes(self, job: db_models.RenderJob) -> None:
        # 新任务必须具备冻结尺寸合同；缺失或非法直接失败。
        size_contract = self._size_contract_for_job(job)
        size_contract_invalid = size_contract is None
        for scene in sorted(job.scenes, key=lambda render_scene: render_scene.room_type):
            if RenderSceneStatus(scene.status) == RenderSceneStatus.SUCCEEDED:
                continue

            token = str(uuid4())
            if not self._claim_scene(scene, token):
                # 未抢到(非 PENDING:已被他人抢占 / 仍 RENDERING / 已 FAILED——FAILED 须走
                # retry_failed_scene 显式重置)。跳过,不调模型不写资产。
                continue

            # 新任务只消费完整 SceneSpec V2：结构、布局、用户相机和输入合同均冻结；
            # 缺失、旧版本或损坏一律 input_snapshot_invalid，不存在运行时重解分支。
            try:
                frozen_spec = self._load_frozen_scene_spec(job, scene)
            except InputSnapshotInvalidError as error:
                self._finalize_scene_failed(
                    scene, token, str(error),
                    failure_code=error_codes.INPUT_SNAPSHOT_INVALID,
                    failure_origin="system",
                )
                self._notify_scene_progress()
                continue
            if size_contract_invalid:
                # job 冻结了 renderer_config 但 size_contract 残缺/非法 → 同样硬失败
                self._finalize_scene_failed(
                    scene, token,
                    "input_snapshot_invalid: 冻结 renderer_config.size_contract 残缺或非法",
                    failure_code=error_codes.INPUT_SNAPSHOT_INVALID,
                    failure_origin="system",
                )
                self._notify_scene_progress()
                continue
            frozen_camera_xy = _spec_camera_xy(frozen_spec)
            frozen_layout = _layout_from_spec(frozen_spec)
            scene_spatial_model = _spatial_model_from_v2(frozen_spec)

            # 结构闸只看冻结后的规范化结构。
            structure_failure = self._structure_scene_failure(
                scene_spatial_model,
                scene,
            )
            if structure_failure is not None:
                reason, code = structure_failure
                self._finalize_scene_failed(
                    scene,
                    token,
                    reason,
                    failure_code=error_codes.to_grouped_code(code),
                    failure_origin="system",
                )
                self._notify_scene_progress()
                continue

            attempt_no = self._next_attempt_no(scene.id)
            attempt: db_models.RenderAttempt | None = None
            try:
                control_width, control_height = size_contract.provider_input
                # 布局只取冻结结果，不在 worker 内重解。
                target_room = select_target_room(
                    scene_spatial_model.rooms,
                    scene.structure_room_id,
                    scene.room_type,
                )
                layout = frozen_layout
                # 机位只读取冻结的 v2 viewport。开发环境已干净切换，不再从
                # scene.camera_params 或房间几何推导历史机位。
                scene_camera_xy = frozen_camera_xy
                camera_override_invalid = (
                    scene_camera_xy is None
                    or not check_camera(scene_camera_xy, target_room).ok
                )
                # A8:ControlBundle 替换单图三分支——whitebox(含可选家具体块)+ semantic
                # 双图同源构建(同一 size_contract/room/camera),真实 role。
                try:
                    bundle_schema_version = (
                        frozen_spec.metadata.input_contract.control_bundle_schema_version
                    )
                    (
                        camera_eye_height_m,
                        camera_target_height_m,
                        camera_fov_horizontal_deg,
                    ) = _spec_camera_render_parameters(frozen_spec)
                    style_reference = load_style_reference_input(
                        (
                            frozen_spec.design.style_reference
                        ),
                        self.storage,
                    )
                    furniture_meshes = self._load_furniture_meshes(frozen_spec)
                    appearance_primary, appearance_sheet = self._load_appearance_refs(
                        frozen_spec, layout
                    )
                    real_geo_slots, footprint_slots = self._geometry_source_slots(
                        layout, furniture_meshes
                    )
                    control_renderer_version = (
                        frozen_spec.metadata.input_contract.control_renderer_version
                    )
                    geometry_maps = _rasterize_geometry_maps_for_bundle(
                        control_renderer_version=control_renderer_version,
                        spatial_model=scene_spatial_model,
                        room_type=scene.room_type,
                        size_contract=size_contract,
                        room_id=scene.structure_room_id,
                        camera_xy=scene_camera_xy,
                        furniture_layout=layout,
                        camera_eye_height_m=camera_eye_height_m,
                        camera_target_height_m=camera_target_height_m,
                        camera_fov_horizontal_deg=camera_fov_horizontal_deg,
                        furniture_meshes=furniture_meshes,
                    )
                    bundle = build_control_bundle(
                        scene_spatial_model,
                        scene.room_type,
                        size_contract,
                        room_id=scene.structure_room_id,
                        camera_xy=scene_camera_xy,
                        furniture_layout=layout,
                        furniture_style=self.furniture_control_style,
                        scene_spec_hash=(
                            frozen_spec.metadata.content_hash
                            or (
                                job.structure_snapshot.id
                                if job.structure_snapshot is not None else "runtime"
                            )
                        ),
                        camera_hash=_camera_hash_for_spec(
                            frozen_spec,
                            scene_camera_xy,
                        ),
                        layout_hash=(
                            layout_structure_hash(layout.to_dict())
                            if layout is not None else ""
                        ),
                        schema_version=bundle_schema_version,
                        style_reference=style_reference,
                        semantic_palette_version=(
                            frozen_spec.metadata.input_contract.semantic_palette_version
                        ),
                        control_renderer_version=control_renderer_version,
                        camera_eye_height_m=camera_eye_height_m,
                        camera_target_height_m=camera_target_height_m,
                        camera_fov_horizontal_deg=camera_fov_horizontal_deg,
                        furniture_meshes=furniture_meshes,
                        appearance_primary=tuple(appearance_primary),
                        appearance_sheet_refs=tuple(appearance_sheet),
                        real_geometry_slot_ids=real_geo_slots,
                        footprint_slot_ids=footprint_slots,
                        geometry_maps=geometry_maps,
                        geometry_control_recipe_version=(
                            frozen_spec.metadata.input_contract.geometry_control_recipe_version
                        ),
                    )
                except ControlMapBuildError as error:
                    # 理论不可达:结构闸已确认目标房间存在且有效。显式失败而非无控制图裸跑。
                    self._finalize_scene_failed(
                        scene, token, str(error),
                        failure_code=error.error_code, failure_origin="system",
                    )
                    self._notify_scene_progress()
                    continue
                # A8 preflight(§6.2):调模型前的确定性校验(结构/机位/尺寸契约/协议能力)。
                # 失败不调模型、不写 attempt(无 HTTP 调用),分组码(input_*/capability_*)
                # 直接落 scene。阶段 D:新链只走多图协议(ali_multimodal / wan2.7),
                # 消费完整 bundle 并接受 role/数量校验。
                preflight_protocol = str(
                    self.model_snapshot.get("protocol")
                    or getattr(self.renderer, "protocol", "")
                )
                capabilities = get_capabilities(preflight_protocol)
                # 阶段 D:新链只走多图协议(ali_multimodal)。协议未声明或不支持多图 →
                # fail-closed,不再做单图降级(单图兼容层已删除)。
                bundle_for_model = bundle_for_delivery(bundle)
                input_hash = bundle.bundle_hash  # 上传后按实发口径重算;置位仅为类型
                control_maps: list[AiRenderControlMap] = []
                delivery_failure: tuple[str, str, str] | None = None
                if camera_override_invalid:
                    preflight_failure = (
                        error_codes.INPUT_CAMERA_INVALID,
                        "用户选定机位非法(坐标越界或几何越出房间),请重新选定机位",
                    )
                else:
                    preflight = run_preflight(
                        scene_spatial_model,
                        scene.structure_room_id,
                        scene.room_type,
                        scene_camera_xy,
                        bundle_for_model,
                        size_contract,
                        preflight_protocol,
                        render_mode=self.render_mode,
                    )
                    preflight_failure = (
                        (preflight.failure_code, preflight.failure_reason)
                        if not preflight.ok else None
                    )
                if preflight_failure is not None:
                    failure_code, failure_reason = preflight_failure
                    self._finalize_scene_failed(
                        scene, token,
                        f"{failure_code}: {failure_reason}",
                        failure_code=failure_code or error_codes.SYSTEM_INTERNAL,
                        failure_origin="system",
                    )
                    self._notify_scene_progress()
                    continue
                # 上传 → AiRenderControlMap(§7.1:role/delivery/object_path/signed_url)。
                # R6 已删除供应商未消费的 strength 伪字段。
                # 留档上传(put_bytes)不依赖签名,无条件全量执行。
                # #2 实发口径:model_input 图签名 URL 失败则该图**发不出去**——继续
                # 渲染会让实发与 input_hash 不符(声称双图实发单图),故显式失败
                # (input_control_map_failed),不留假痕、不调模型。
                control_maps = []
                delivery_failure = None
                uploaded_path_by_map_id: dict[str, str] = {}
                url_delivery_required = (
                    self.storage is not None
                    and capabilities is not None
                    and capabilities.supports_multi_image
                )
                if self.storage is not None:
                    for order, asset in enumerate(bundle.control_maps):
                        control_path = _control_map_path(
                            job.id, scene.id, attempt_no, order, asset
                        )
                        # 留档上传(put_bytes)无条件全量执行——含 quality_only/
                        # archive_only 图;但**只有 DELIVERY_MODEL_INPUT 的图进
                        # 供应商请求**(control_maps)。阶段 C 的 instance 等质检/
                        # 留档图只上传留痕,误发会让供应商把质检图当成模型输入。
                        self.storage.put_bytes(control_path, "image/png", asset.png_bytes)
                        uploaded_path_by_map_id[asset.map_id] = control_path
                        if asset.delivery != DELIVERY_MODEL_INPUT:
                            continue
                        object_error = self._control_object_error(
                            control_path,
                            expected_bytes=asset.png_bytes,
                        )
                        if object_error is not None:
                            delivery_failure = (
                                asset.map_id,
                                object_error,
                                "控制图对象写入后不可读取或内容不一致",
                            )
                            break
                        control_url = self._control_signed_url(control_path)
                        if control_url is None:
                            if url_delivery_required:
                                delivery_failure = (
                                    asset.map_id,
                                    error_codes.INPUT_CONTROL_MAP_SIGNATURE_FAILED,
                                    "控制图签名 URL 失败，无法投递 model_input",
                                )
                                break
                            continue
                        control_maps.append(
                            AiRenderControlMap(
                                name=asset.map_id, url=control_url,
                                content_type="image/png",
                                size_bytes=len(asset.png_bytes), role=asset.role,
                                object_path=control_path,
                                delivery=asset.delivery,
                            )
                        )
                if delivery_failure is not None:
                    failed_map, failure_code, failure_message = delivery_failure
                    self._finalize_scene_failed(
                        scene, token,
                        f"{failure_message}: map_id={failed_map}",
                        failure_code=failure_code,
                        failure_origin="system",
                    )
                    self._notify_scene_progress()
                    continue
                # 实发口径只能来自已生成可投递 URL 的 control_maps。存在
                # model_input 却一张都发不出去（无 storage / 签名全失败）时，
                # 禁止把完整 bundle 或未上传路径记成实发。
                sent_by_id = {
                    asset.map_id: asset for asset in bundle_for_model.control_maps
                }
                expected_model_input = [
                    asset.map_id
                    for asset in bundle_for_model.control_maps
                    if asset.delivery == DELIVERY_MODEL_INPUT
                ]
                if expected_model_input and not control_maps:
                    self._finalize_scene_failed(
                        scene,
                        token,
                        "存在 model_input 控制图但无法生成可投递请求，禁止虚构实发清单",
                        failure_code=error_codes.INPUT_CONTROL_MAP_FAILED,
                        failure_origin="system",
                    )
                    self._notify_scene_progress()
                    continue
                sent_assets = tuple(
                    sent_by_id[control.name]
                    for control in control_maps
                    if control.name in sent_by_id
                )
                actual_map_ids = [control.name for control in control_maps]
                planned_map_ids = planned_model_input_map_ids_from_spec(frozen_spec)
                if planned_map_ids != actual_map_ids:
                    self._finalize_scene_failed(
                        scene,
                        token,
                        "冻结 Prompt 图序与实发 model_input 清单不一致",
                        failure_code=error_codes.INPUT_CONTROL_MAP_FAILED,
                        failure_origin="system",
                    )
                    self._notify_scene_progress()
                    continue
                input_hash = _derive_bundle_hash(
                    schema_version=bundle_for_model.schema_version,
                    scene_spec_hash=bundle_for_model.scene_spec_hash,
                    camera_hash=bundle_for_model.camera_hash,
                    layout_hash=bundle_for_model.layout_hash,
                    output_size=bundle_for_model.output_size,
                    control_maps=sent_assets,
                )
                render_prompt = RenderPrompt(
                    prompt=sent_prompt_with_appearance_regions(
                        frozen_spec.design.frozen_prompt,
                        sent_assets,
                        frozen_spec.metadata.input_contract.control_renderer_version,
                    ),
                    negative_prompt=frozen_spec.design.frozen_negative_prompt,
                )
                style_code = frozen_spec.metadata.style_template_code or ""
                # write-ahead:调 renderer 前先写 RUNNING 行并独立 commit(调用前崩溃亦有痕)。
                # A8:bundle_hash 参与 attempt.input_hash(重放/对账/缓存键)。
                # #2:input_hash 写实发口径(单图降级 = whitebox-only 子集 hash)。
                control_hash = bundle.control_maps[0].content_hash
                attempt = self._start_attempt(
                    scene.id,
                    attempt_no,
                    render_prompt.prompt,
                    render_prompt.negative_prompt,
                    control_hash,
                    input_hash=input_hash,
                )
                recovery_request_id = self._interrupted_provider_request_id(
                    scene.id, "generation"
                )
                with self._keep_scene_alive(scene.id, token):
                    result = self._render_or_resume(
                        self.renderer,
                        AiRenderRequest(
                            job_id=job.id,
                            scene_id=scene.id,
                            room_type=scene.room_type,
                            style_code=style_code,
                            prompt=render_prompt.prompt,
                            negative_prompt=render_prompt.negative_prompt,
                            control_maps=control_maps,
                            requested_output_size=size_contract.requested_output,
                            on_provider_request_prepared=lambda data, a=attempt: (
                                self._record_provider_request(a, data)
                            ),
                            on_provider_request_id=lambda request_id, current_attempt=attempt: (
                                self._record_provider_request_id(current_attempt, request_id)
                            ),
                        ),
                        attempt,
                        recovery_request_id,
                    )
            except AiRenderError as error:
                self._finalize_attempt(
                    attempt,
                    "FAILED",
                    error_code=error.__class__.__name__,
                    usage_json=getattr(error, "usage_json", None),
                )
                self._finalize_scene_failed(
                    scene, token, str(error),
                    failure_code=self._provider_failure_code(error),
                    failure_origin="provider",
                )
                self._notify_scene_progress()
                continue

            # 阶段 D:旧全图 Refiner 已删除,主渲染 result 即最终候选,无双模型精修跳。
            final = result
            refine_attempt = None
            base_asset_id = None
            # B1.6 质量留痕上下文(B1.3 移交约定,纯增量):实发控制图集合与实发
            # input hash 在此刻已最终确定,随资产落库写入 Q0/Q1 对账所需列;
            # 不改变任何选择/状态语义。
            # M4-5/D4：sent_map_entries 携带来源语义——appearance_ref 的 slot_id/
            # furniture_name/delivery_kind(primary/contact_sheet)、semantic 的
            # real_geometry_slot_ids/footprint_slot_ids。Q0 只读 role/delivery/
            # content_hash 三元组，新增来源字段向后兼容（不影响既有对账）。
            # 详情页 URL 必须读实际上传 object_path（v3 路径含 order+map_id），
            # 不得再按 {attempt}-{role}.png 反推。
            materialized = _materialized_sent_input(
                sent_assets,
                object_path_by_map_id=uploaded_path_by_map_id,
                real_geometry_slot_ids=real_geo_slots,
                footprint_slot_ids=footprint_slots,
            )
            sent_payload = materialized.to_provenance()
            asset_quality_context = {
                "render_input_hash": input_hash,
                "renderer_config_hash": renderer_config_snapshot_hash(
                    job.renderer_config_snapshot_json
                ),
                "generation_attempt_id": attempt.id,
                **sent_payload,
            }

            image_url: str | None = None
            try:
                self._check_render_result(scene.id, final)
                image_url = self._store_render_result(job.id, scene.id, attempt_no, final)
                # 资产对象路径与 _store_render_result 同源推导(纯函数,无 IO)——
                # 落库列,quality worker 据此从对象存储回放字节;storage 缺席时
                # 无对象路径(provider 内联 URL),如实留空(Q1 报 object_missing)。
                asset_quality_context["object_path"] = (
                    self._asset_path(job.id, scene.id, attempt_no, final)
                    if self.storage is not None
                    else None
                )
                self._check_asset(scene.id, image_url, final)
            except AiRenderError as error:
                # #11(OPT3-5):结果缺字节等 → 供应商归因、场景优雅失败(不崩溃、不写坏存储)
                self._finalize_attempt(
                    attempt,
                    "FAILED",
                    error_code=error.__class__.__name__,
                    usage_json=getattr(error, "usage_json", None),
                )
                self._finalize_scene_failed(
                    scene, token, str(error),
                    failure_code=self._provider_failure_code(error),
                    failure_origin="provider",
                )
                self._notify_scene_progress()
                continue
            except QualityCheckError as error:
                # 质检拒绝:图可能已上传(store 在 _check_asset 之前)——落 rejected 候选资产,
                # 而非留孤儿存储对象(S10)。_check_render_result 阶段失败则 image_url 仍为 None。
                rejected = (image_url, final) if image_url is not None else None
                asset_id = self._finalize_scene_failed(
                    scene, token, str(error),
                    failure_code=error_codes.to_grouped_code(
                        error.issues[0].code if error.issues else "quality_rejected"
                    ),
                    failure_origin="system",
                    rejected_image=rejected,
                    asset_quality_context=asset_quality_context,
                )
                self._finalize_attempt(
                    attempt, "QUALITY_REJECTED", error_code="quality_rejected", asset_id=asset_id
                )
                self._notify_scene_progress()
                continue

            self._finalize_scene_succeeded(
                scene,
                token,
                image_url,
                final,
                asset_quality_context=asset_quality_context,
                generation_attempt=attempt,
                generation_result=result,
                generation_base_asset_id=base_asset_id,
                refine_attempt=refine_attempt,
            )
            self._notify_scene_progress()

        # 场景渲染期间用外键新建 asset,预加载(_get_job selectinload)的 assets 集合不会自动
        # 纳入(expire_on_commit=False);check_job 前刷新,否则误判 succeeded scene 无资产。
        for scene in job.scenes:
            self.db_session.refresh(scene, ["assets"])
        try:
            self._check_job(job)
        except QualityCheckError as error:
            self._apply_job_quality_failure(job, error)

    def _control_signed_url(self, path: str) -> str | None:
        """控制图公网签名 URL(OPT4-3 T3):仅公网 https storage 生效;file:// 等本地存储
        或签名异常返回 None——调用方据此判该图发不出去:model_input 图显式失败(#2
        实发口径,不留"声称双图实发单图"的假痕),不发模型的图仅跳过。"""
        signed = getattr(self.storage, "signed_url", None)
        if not callable(signed):
            return None
        try:
            url = signed(path, self.control_url_expire_seconds)
        except Exception:  # noqa: BLE001 — 是否阻断由调用方按 delivery 语义决定
            return None
        return url if isinstance(url, str) and url.startswith("https://") else None

    def _control_object_error(
        self,
        path: str,
        *,
        expected_bytes: bytes,
    ) -> str | None:
        """上传后、付费调用前回读并核对控制图对象，不泄露对象 URL 或响应正文。"""
        open_object = getattr(self.storage, "open_object", None)
        # 历史本地替身没有读接口；真实生产 Storage 与 v2 三图链路均有 open_object。
        if not callable(open_object):
            return None
        try:
            download = open_object(path)
            body = download.body
            try:
                actual = body.read() if hasattr(body, "read") else bytes(body)
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()
        except Exception:  # noqa: BLE001 — 归一为稳定码
            return error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE
        if (
            len(actual) != len(expected_bytes)
            or hashlib.sha256(actual).digest()
            != hashlib.sha256(expected_bytes).digest()
        ):
            return error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH
        return None

    def _claim_scene(self, scene: db_models.RenderScene, token: str) -> bool:
        """原子抢占:仅 PENDING → RENDERING,写入租约。rowcount==0 表示未抢到。"""
        now = datetime.now(UTC)
        result = self.db_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene.id,
                db_models.RenderScene.status == RenderSceneStatus.PENDING.value,
            )
            .values(
                status=RenderSceneStatus.RENDERING.value,
                claim_token=token,
                claimed_at=now,
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=self.scene_lease_seconds),
            )
        )
        claimed = result.rowcount == 1
        if claimed:
            # 场景开始即进展:刷新 job 活跃时间(过期语义 = 无进展时长, OPT1-6)
            scene.render_job.updated_at = now
        self.db_session.commit()
        return claimed

    def _finalize_scene_succeeded(
        self,
        scene: db_models.RenderScene,
        token: str,
        image_url: str,
        result: AiRenderResult,
        *,
        asset_quality_context: dict | None = None,
        generation_attempt: db_models.RenderAttempt,
        generation_result: AiRenderResult,
        generation_base_asset_id: str | None,
        refine_attempt: db_models.RenderAttempt | None,
    ) -> str | None:
        """原子落场景终态、资产、attempt 关联与质量 outbox。

        execute 模式（阶段 C candidate-first）：不再直接 selected——generation A
        先落 candidate，经 Q0-Q3 候选闸与恢复裁决后才在 fencing 事务中选定唯一
        可交付候选或稳定失败；Q3 UNKNOWN/线框等阻断问题 fail-closed，绝不交付。
        off/plan_only 维持既有"先 selected 后 shadow 评测"行为不变。
        """
        from app.domains.rendering.candidate_orchestrator import (
            CandidateOrchestrationError,
        )

        try:
            execute = self._execute_policy_or_none(scene)
        except CandidateOrchestrationError as error:
            self._finalize_attempt_in_transaction(
                generation_attempt,
                "FAILED",
                error_code=error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            )
            self._finalize_scene_failed(
                scene,
                token,
                f"execute 冻结恢复策略无效（{error}）",
                failure_code=error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
                failure_origin="system",
            )
            return None
        if execute is not None:
            return self._finalize_scene_candidate_first(
                scene, token, image_url, result,
                asset_quality_context=asset_quality_context,
                generation_attempt=generation_attempt,
                generation_result=generation_result,
                policy=execute,
            )
        if not self._release_scene(scene, token, RenderSceneStatus.SUCCEEDED, None):
            return None
        return self._commit_succeeded_asset(
            scene,
            image_url,
            result,
            asset_quality_context=asset_quality_context,
            generation_attempt=generation_attempt,
            generation_result=generation_result,
            generation_base_asset_id=generation_base_asset_id,
            refine_attempt=refine_attempt,
        )

    def _execute_policy_or_none(self, scene: db_models.RenderScene):
        """job 冻结快照命中 execute 时返回 (policy, policy_hash)，否则 None。"""
        from app.domains.rendering.candidate_orchestrator import frozen_execute_policy

        return frozen_execute_policy(scene.render_job)

    @staticmethod
    def _has_execute_policy_intent(scene: db_models.RenderScene) -> bool:
        """只用于旧线框闸分流；正式策略解析在终态化入口 fail-closed。"""
        snapshot = scene.render_job.renderer_config_snapshot_json
        raw = snapshot.get("recovery") if isinstance(snapshot, dict) else None
        return isinstance(raw, dict) and raw.get("mode") == "execute"

    def _finalize_scene_candidate_first(
        self,
        scene: db_models.RenderScene,
        token: str,
        image_url: str,
        result: AiRenderResult,
        *,
        asset_quality_context: dict | None,
        generation_attempt: db_models.RenderAttempt,
        generation_result: AiRenderResult,
        policy,
    ) -> str | None:
        """execute candidate-first：A 落 candidate → 同步 Q0-Q3 → 恢复裁决 → selected/失败。"""
        from app.domains.rendering.candidate_first_execute import (
            run_candidate_first_execute,
        )
        from app.domains.rendering.candidate_orchestrator import (
            CandidateOrchestrator,
        )
        from app.domains.rendering.recovery_budget import (
            RecoveryBudgetError,
            quality_model_from_renderer_snapshot,
            recovery_action_costs,
            recovery_deadline_exceeded,
        )

        recovery_policy, policy_hash = policy
        renderer_snapshot = scene.render_job.renderer_config_snapshot_json
        try:
            if not isinstance(renderer_snapshot, dict):
                raise RecoveryBudgetError("renderer 配置快照缺失")
            quality_gate = quality_gate_modes_from_renderer_snapshot(
                renderer_snapshot
            )
            quality_model = (
                None
                if quality_gate.q3 == QUALITY_MODE_OFF
                else quality_model_from_renderer_snapshot(
                    renderer_snapshot,
                    required=quality_gate.q3 == QUALITY_MODE_ENFORCE,
                )
            )
            action_costs = recovery_action_costs(
                primary_model=renderer_snapshot.get("model"),
                repair_model=renderer_snapshot.get("repair_model"),
                backup_model=renderer_snapshot.get("backup_model"),
                quality_model=quality_model,
            )

            def deadline_check() -> bool:
                return recovery_deadline_exceeded(
                    started_at=generation_attempt.started_at,
                    deadline_seconds=recovery_policy.deadline_seconds,
                )

        except (QualityGateConfigError, RecoveryBudgetError) as error:
            self._finalize_attempt_in_transaction(
                generation_attempt,
                "FAILED",
                error_code=error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
            )
            self._finalize_scene_failed(
                scene,
                token,
                f"execute 恢复预算配置无效（{error}）",
                failure_code=error_codes.SYSTEM_RECOVERY_POLICY_INVALID,
                failure_origin="system",
            )
            return None
        orchestrator = CandidateOrchestrator(
            self.db_session,
            policy=recovery_policy,
            policy_hash=policy_hash,
            tenant_id=scene.render_job.tenant_id,
            claim_token=token,
        )
        # generation A 落 candidate（不 selected）。
        candidate_id = self._store_generation_candidate(
            scene, image_url, result,
            asset_quality_context=asset_quality_context,
            generation_attempt=generation_attempt,
        )
        # 同步 Q0-Q3 候选闸：candidate 落库后立即真实评测（产出落库报告），
        # 再聚合为裁决输入——绝不读空报告误判 UNKNOWN。
        self._run_candidate_quality_sync(scene, candidate_id)
        verdict_a = self._evaluate_candidate_verdict(scene, candidate_id)
        outcome = run_candidate_first_execute(
            db_session=self.db_session,
            orchestrator=orchestrator,
            scene=scene,
            tenant_id=scene.render_job.tenant_id,
            primary_candidate_id=candidate_id,
            verdict_a=verdict_a,
            repair_region=self._build_candidate_repair_region(scene, candidate_id, verdict_a),
            projected_cost_fen=0,
            generation_cost_fen=action_costs.generation_fen,
            repair_cost_fen=action_costs.repair_fen,
            backup_cost_fen=action_costs.backup_fen,
            budget_remaining_fen=recovery_policy.max_total_cost_fen,
            backup_available=(
                self.backup_renderer is not None and action_costs.backup_fen is not None
            ),
            evaluate_candidate=lambda cid: self._evaluate_candidate_after_sync(scene, cid),
            run_repair=lambda src, region: self._run_paid_repair(scene, token, src, region),
            run_regenerate=lambda kind: self._run_paid_regenerate(scene, token, kind),
            compare_ab=lambda a_id, b_id, verdict_a, verdict_b: (
                self._compare_candidates_ab(
                    scene,
                    a_id,
                    b_id,
                    verdict_a=verdict_a,
                    verdict_b=verdict_b,
                )
            ),
            recovery_deadline_exceeded=deadline_check,
        )
        if outcome.outcome == "selected" and outcome.selected_candidate_id is not None:
            return self._select_winning_candidate(
                scene, token, outcome.selected_candidate_id,
                generation_attempt=generation_attempt,
                generation_result=generation_result,
            )
        # 稳定失败（不回退旧链）：终态化 generation attempt，避免悬挂 RUNNING。
        self._finalize_attempt_in_transaction(
            generation_attempt, "FAILED",
            error_code=outcome.failure_code or error_codes.SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED,
        )
        self._finalize_scene_failed(
            scene, token, outcome.failure_reason,
            failure_code=outcome.failure_code or error_codes.SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED,
            failure_origin="system",
        )
        return None

    def _run_candidate_quality_sync(self, scene: db_models.RenderScene, candidate_id: str) -> None:
        """execute 下对 candidate 同步执行 Q0-Q3 质量评测并落库报告。"""
        from app.workers.quality_tasks import evaluate_candidate_quality

        evaluate_candidate_quality(
            tenant_id=scene.render_job.tenant_id,
            render_scene_id=scene.id,
            render_asset_id=candidate_id,
            db_session=self.db_session,
            storage=self.storage,
            design_model_storage=self.design_model_storage,
        )
        # 持久化实例对象定位：execute 局部修复区域构造（_build_candidate_repair_region）
        # 依赖 candidate provenance 的 instance_bboxes；与 Q3 同源的实例图对象定位
        # 在评测期产出，写回 candidate 供恢复决策消费。
        self._persist_instance_bboxes(scene, candidate_id)

    def _persist_instance_bboxes(self, scene: db_models.RenderScene, candidate_id: str) -> None:
        """把实例图对象定位写入 candidate provenance（execute 局部修复输入）。"""
        try:
            from app.domains.rendering.instance_map import render_instance_map

            replay = self._candidate_replay_context(scene)
            if replay is None:
                return
            spatial_model, layout, size_contract, frozen_spec = replay
            (
                camera_eye_height_m,
                camera_target_height_m,
                camera_fov_horizontal_deg,
            ) = _spec_camera_render_parameters(frozen_spec)
            instance_map = render_instance_map(
                spatial_model, scene.room_type, layout,
                *size_contract.provider_input,
                room_id=scene.structure_room_id,
                camera_xy=self._candidate_camera_xy(scene),
                camera_eye_height_m=(
                    camera_eye_height_m
                ),
                camera_target_height_m=(
                    camera_target_height_m
                ),
                camera_fov_horizontal_deg=(
                    camera_fov_horizontal_deg
                ),
            )
            if instance_map is None:
                return
            asset = self.db_session.get(db_models.RenderAsset, candidate_id)
            if asset is None:
                return
            bboxes = {
                inst.slot_id: {
                    "name": inst.name,
                    "role": inst.role,
                    "bbox": list(inst.bbox) if inst.bbox is not None else None,
                    "visible_pixels": inst.visible_pixels,
                    "occlusion_ratio": inst.occlusion_ratio,
                    "canvas_width": instance_map.width,
                    "canvas_height": instance_map.height,
                }
                for inst in instance_map.instances
                if inst.bbox is not None
            }
            asset.provenance_manifest_json = {
                **(asset.provenance_manifest_json or {}),
                "instance_bboxes": bboxes,
            }
            self.db_session.flush()
        except Exception:  # noqa: BLE001 — 实例定位缺失不阻断评测（局部修复降级为全局/失败）
            log_event(
                "render.recovery.instance_bboxes_unavailable",
                render_scene_id=scene.id,
                render_asset_id=candidate_id,
            )

    def _candidate_replay_context(self, scene: db_models.RenderScene):
        """重建 execute 候选的 spatial_model/layout/size_contract（与 Q3 回放同源）。"""
        try:
            job = scene.render_job
            size_contract = self._size_contract_for_job(job)
            if job.structure_snapshot is None or size_contract is None:
                return None
            frozen_spec = self._load_frozen_scene_spec(job, scene)
            spatial_model = _spatial_model_from_v2(frozen_spec)
            layout = self._candidate_layout(scene)
            if layout is None:
                return None
            return spatial_model, layout, size_contract, frozen_spec
        except Exception:  # noqa: BLE001
            return None

    def _candidate_layout(self, scene: db_models.RenderScene):
        """读取 execute 候选的冻结家具布局。"""
        frozen_spec = self._load_frozen_scene_spec(scene.render_job, scene)
        return _layout_from_spec(frozen_spec)

    def _candidate_camera_xy(self, scene: db_models.RenderScene):
        frozen_spec = self._load_frozen_scene_spec(scene.render_job, scene)
        return _spec_camera_xy(frozen_spec)


    def _evaluate_candidate_after_sync(self, scene: db_models.RenderScene, candidate_id: str):
        """对 repair/regenerate 新 candidate 先同步评测再聚合裁决。"""
        self._run_candidate_quality_sync(scene, candidate_id)
        return self._evaluate_candidate_verdict(scene, candidate_id)

    def _build_candidate_repair_region(self, scene, candidate_id, verdict):
        """execute 下从局部 issue + 实例对象定位构造单对象 RepairRegionV1（可空）。"""
        if not verdict.target_object_ids:
            return None
        local_issues = {
            "quality_structure_furniture_missing",
            "quality_structure_furniture_position_drift",
            "quality_wireframe_leak_local",
        }
        if not any(code in local_issues for code in verdict.issue_codes):
            return None
        asset = self.db_session.get(db_models.RenderAsset, candidate_id)
        if asset is None:
            return None
        instance_bboxes = (asset.provenance_manifest_json or {}).get("instance_bboxes")
        if not isinstance(instance_bboxes, dict):
            return None
        from app.domains.rendering.instance_map import InstanceRecord
        from app.domains.rendering.repair import RepairRegionError, build_repair_region

        for object_id in verdict.target_object_ids:
            entry = instance_bboxes.get(object_id)
            if not isinstance(entry, dict):
                continue
            bbox = entry.get("bbox")
            if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
                continue
            width = entry.get("canvas_width") or asset.width
            height = entry.get("canvas_height") or asset.height
            if not width or not height:
                continue
            record = InstanceRecord(
                slot_id=object_id,
                name=str(entry.get("name") or object_id),
                role=str(entry.get("role") or "furniture"),
                color=(0, 0, 1),
                bbox=tuple(int(v) for v in bbox),
                visible_pixels=int(entry.get("visible_pixels") or 1),
                ideal_visible_pixels=int(entry.get("visible_pixels") or 1),
                occlusion_ratio=float(entry.get("occlusion_ratio") or 0.0),
            )
            try:
                return build_repair_region(
                    record,
                    source_asset_content_hash=asset.content_hash or "",
                    source_width=int(width),
                    source_height=int(height),
                    instance_canvas_width=int(entry.get("canvas_width") or width),
                    instance_canvas_height=int(entry.get("canvas_height") or height),
                )
            except (RepairRegionError, ValueError):
                continue
        return None

    def _store_generation_candidate(
        self,
        scene: db_models.RenderScene,
        image_url: str,
        result: AiRenderResult,
        *,
        asset_quality_context: dict | None,
        generation_attempt: db_models.RenderAttempt,
    ) -> str:
        """execute 下 generation A 落 candidate（非 selected），返回 asset_id。"""
        quality = asset_quality_context or {}
        asset_id = str(uuid4())
        self.db_session.add(
            db_models.RenderAsset(
                id=asset_id,
                render_scene_id=scene.id,
                image_url=image_url,
                width=result.width,
                height=result.height,
                provider_request_id=result.provider_request_id,
                status="candidate",
                variant="ai_primary",
                object_path=quality.get("object_path"),
                content_hash=(
                    hashlib.sha256(result.image_bytes).hexdigest() if result.image_bytes else None
                ),
                mime_type=result.mime_type,
                render_input_hash=quality.get("render_input_hash"),
                renderer_config_hash=quality.get("renderer_config_hash"),
                provenance_manifest_json=_asset_provenance_manifest(quality),
            )
        )
        self.db_session.flush()
        return asset_id

    def _evaluate_candidate_verdict(self, scene: db_models.RenderScene, candidate_id: str):
        """按冻结模式聚合候选报告；shadow 证据不参与阻断或恢复。"""
        from sqlalchemy import select as _select

        from app.domains.rendering.candidate_orchestrator import CandidateVerdict

        reports = list(
            self.db_session.scalars(
                _select(db_models.RenderQualityReport).where(
                    db_models.RenderQualityReport.render_scene_id == scene.id,
                    db_models.RenderQualityReport.render_asset_id == candidate_id,
                )
            )
        )
        issue_codes: list[str] = []
        target_ids: list[str] = []
        report_ids: list[str] = []
        report_hashes: list[str] = []
        q3_state = "PASS"
        q3_unknown_reason: str | None = None
        q3_error_code: str | None = None
        deliverable = True
        has_deterministic = False
        has_semantic = False
        quality_gate = quality_gate_modes_from_renderer_snapshot(
            scene.render_job.renderer_config_snapshot_json
        )
        q2_issue_codes = {
            error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
            error_codes.QUALITY_TECHNICAL_UNDEREXPOSED,
            error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER,
            error_codes.QUALITY_TECHNICAL_CORRUPTION,
            error_codes.QUALITY_WIREFRAME_LEAK_LOCAL,
            error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL,
        }
        for report in reports:
            report_ids.append(report.id)
            report_hashes.append(report.report_hash)
            report_is_enforced = (
                report.report_type != "semantic"
                or quality_gate.q3 == QUALITY_MODE_ENFORCE
            )
            raw_issue_count = 0
            included_issue_count = 0
            for issue in report.issues_json or []:
                raw_issue_count += 1
                code = issue.get("code")
                evidence = issue.get("evidence")
                rule_version = (
                    evidence.get("rule_version")
                    if isinstance(evidence, dict)
                    else None
                )
                is_q2_issue = (
                    code in q2_issue_codes
                    or (
                        isinstance(rule_version, str)
                        and rule_version.startswith("q2-")
                    )
                )
                is_shadow_q2 = (
                    report.report_type == "deterministic"
                    and quality_gate.q2 != QUALITY_MODE_ENFORCE
                    and is_q2_issue
                )
                if (
                    report_is_enforced
                    and not is_shadow_q2
                    and issue.get("severity") == "error"
                    and isinstance(code, str)
                    and code
                ):
                    issue_codes.append(code)
                    included_issue_count += 1
                    deliverable = False
                    object_id = issue.get("object_id")
                    if isinstance(object_id, str) and object_id:
                        target_ids.append(object_id)
            if report.report_type == "deterministic":
                has_deterministic = True
                if (
                    report.decision == "FAIL"
                    and raw_issue_count == 0
                    and included_issue_count == 0
                ):
                    deliverable = False
            if report.report_type == "semantic":
                has_semantic = True
                if quality_gate.q3 == QUALITY_MODE_ENFORCE:
                    q3_state = report.decision
                    if report.decision == "FAIL":
                        deliverable = False
                metrics = report.metrics_json or {}
                unknown = metrics.get("unknown_reason")
                if isinstance(unknown, dict) and isinstance(unknown.get("value"), str):
                    q3_unknown_reason = unknown["value"]
                runtime = report.runtime_version_json or {}
                if isinstance(runtime.get("quality_vlm_error_code"), str):
                    q3_error_code = runtime["quality_vlm_error_code"]
        if not has_deterministic:
            deliverable = False
        # 只有 enforce 要求 Q3 证据；off/shadow 对恢复规划呈现为 PASS。
        if quality_gate.q3 == QUALITY_MODE_ENFORCE and not has_semantic:
            q3_state = "UNKNOWN"
            q3_unknown_reason = q3_unknown_reason or "provider_unavailable"
            deliverable = False
        elif quality_gate.q3 != QUALITY_MODE_ENFORCE:
            q3_state = "PASS"
            q3_unknown_reason = None
            q3_error_code = None
        return CandidateVerdict(
            deliverable=deliverable,
            q3_state=q3_state,  # type: ignore[arg-type]
            q3_unknown_reason=q3_unknown_reason,  # type: ignore[arg-type]
            q3_error_code=q3_error_code,
            issue_codes=tuple(issue_codes),
            target_object_ids=tuple(target_ids),
            report_ids=tuple(report_ids),
            report_hashes=tuple(report_hashes),
            new_blocking_issue=False,
        )

    def _run_paid_repair(self, scene, token, source_id, region) -> str:
        """一次付费 bbox 修复：write-ahead repair attempt + 供应商调用 + candidate B。

        fail-closed：无 repairer 适配器（execute 准入未接线）或源 candidate 缺失即
        确定性失败（RuntimeError），绝不静默调用未准入供应商。成功返回 B asset_id。
        """
        from app.domains.rendering.repair import build_typed_repair_request

        if self.repairer is None:
            raise RuntimeError("execute 局部修复缺少 repairer 适配器（execute 准入未接线）")
        source = self.db_session.get(db_models.RenderAsset, source_id)
        if source is None or not source.content_hash:
            raise RuntimeError(f"execute 局部修复源 candidate 缺失: {source_id}")
        source_url = self._repair_source_url(source)
        request = build_typed_repair_request(
            source_asset_content_hash=source.content_hash,
            region=region,
            object_name=region.target_object_id,
            model_config_hash=self._repair_model_config_hash(),
        )
        attempt = self._start_attempt(
            scene.id, self._next_attempt_no(scene.id), request.prompt, "",
            source.content_hash, attempt_type="repair",
            snapshot=self.repairer_snapshot or self.model_snapshot,
            input_hash=request.input_hash,
        )
        ai_request = AiRenderRequest(
            job_id=scene.render_job_id, scene_id=scene.id,
            room_type=scene.room_type,
            style_code=self._style_code_for_scene(scene),
            prompt=request.prompt,
            control_maps=[
                AiRenderControlMap(
                    name="base", url=source_url, content_type=source.mime_type or "image/png",
                    size_bytes=0, role="base_image",
                )
            ],
            repair=request,
            requested_output_size=(
                self._size_contract_for_job(scene.render_job).requested_output
                if self._size_contract_for_job(scene.render_job) is not None
                else None
            ),
            on_provider_request_prepared=lambda data, a=attempt: (
                self._record_provider_request(a, data)
            ),
            on_provider_request_id=lambda rid, a=attempt: self._record_provider_request_id(a, rid),
        )
        recovery_request_id = self._interrupted_provider_request_id(scene.id, "repair")
        with self._keep_scene_alive(scene.id, token):
            result = self._render_or_resume(self.repairer, ai_request, attempt, recovery_request_id)
        image_url = self._store_render_result(
            scene.render_job_id, scene.id, attempt.attempt_no, result, suffix="-repair"
        )
        # repair B 的 Q0 上下文继承源 generation A(Q0 对账基准是 generation 的
        # 实发输入,不是 repair request):render_input_hash 与 control_maps_sent 复用
        # 源 candidate 的留痕——否则 Q0 拿 repair request hash/base_image 对 generation
        # 基准,必报 hash/control_map mismatch(审核 P1)。
        b_id = self._store_candidate_asset(
            scene, image_url, result, attempt=attempt, variant="ai_repaired",
            object_path=(
                self._asset_path(
                    scene.render_job_id, scene.id, attempt.attempt_no, result, "-repair"
                )
                if self.storage is not None
                else None
            ),
            asset_quality_context=_inherited_generation_quality_context(
                source,
                renderer_config_hash=renderer_config_snapshot_hash(
                    scene.render_job.renderer_config_snapshot_json
                ),
            ),
        )
        self._finalize_attempt(attempt, "SUCCEEDED", result=result, asset_id=b_id)
        return b_id

    def _run_paid_regenerate(self, scene, token, kind) -> str:
        """一次付费全局重生成（A2）：prompt_delta 复用主 renderer，backup 用备用模型。

        fail-closed：backup 无适配器即确定性失败。A2 仍走完整 generation + candidate
        + 同步 Q0-Q3（由 evaluate_candidate hook 触发），不因"最后一次机会"降低门槛。
        """
        if kind == "backup" and self.backup_renderer is None:
            raise RuntimeError("execute 备用模型缺少 backup_renderer 适配器（execute 准入未接线）")
        adapter = self.backup_renderer if kind == "backup" else self.renderer
        snapshot = self.backup_snapshot if kind == "backup" else self.model_snapshot
        # A2 必须发送与初次生成同源的冻结 ControlBundle（结构一致性的唯一来源）——
        # 缺 control_maps 会让阿里适配器退化为纯文本生成（审核 P1）。
        (
            bundle,
            control_maps,
            input_hash,
            frozen_prompt,
            frozen_negative,
            control_renderer_version,
        ) = self._regenerate_control_inputs(scene, kind)
        delivery_bundle = bundle_for_delivery(bundle) if bundle is not None else None
        expected_model_input = (
            [
                asset.map_id
                for asset in delivery_bundle.control_maps
                if asset.delivery == DELIVERY_MODEL_INPUT
            ]
            if delivery_bundle is not None
            else []
        )
        if expected_model_input and not control_maps:
            raise RuntimeError("A2 存在 model_input 但无法生成可投递控制图")
        # P1：A2 保留冻结 prompt（含 appearance_ref 逐图家具点名/图序说明），在其后
        # 追加版本化重生成指令；否则供应商不知道每张 appearance_ref 对应哪件家具。
        # 区域句在 generate 时叠加（bbox 来自 bundle 物化，不写入冻结 frozen_prompt）。
        # negative_prompt 沿用冻结版（家具排他约束）。input_hash 仍取 bundle 口径
        # （prompt delta 不进 hash，避免 A2 报 bundle_mismatch——见 _regenerate_control_inputs）。
        overlay_maps = bundle.control_maps if bundle is not None else ()
        sent_frozen_prompt = sent_prompt_with_appearance_regions(
            frozen_prompt,
            overlay_maps,
            control_renderer_version,
        )
        prompt = (
            f"{sent_frozen_prompt}\n\n"
            f"[regenerate-v1:{kind}] 重新生成该空间效果图，严格保持房间类型、"
            "相机视角、墙体、门窗与核心家具位置及上述外观参考图与家具的对应关系不变。"
        )
        attempt = self._start_attempt(
            scene.id, self._next_attempt_no(scene.id), prompt, frozen_negative,
            bundle.control_maps[0].content_hash if bundle.control_maps else None,
            attempt_type="generation",
            snapshot=snapshot or self.model_snapshot,
            input_hash=input_hash,
        )
        ai_request = AiRenderRequest(
            job_id=scene.render_job_id, scene_id=scene.id,
            room_type=scene.room_type,
            style_code=self._style_code_for_scene(scene),
            prompt=prompt,
            negative_prompt=frozen_negative,
            control_maps=control_maps,
            requested_output_size=(
                self._size_contract_for_job(scene.render_job).requested_output
                if self._size_contract_for_job(scene.render_job) is not None
                else None
            ),
            on_provider_request_prepared=lambda data, a=attempt: (
                self._record_provider_request(a, data)
            ),
            on_provider_request_id=lambda rid, a=attempt: self._record_provider_request_id(a, rid),
        )
        recovery_request_id = self._interrupted_provider_request_id(scene.id, "generation")
        with self._keep_scene_alive(scene.id, token):
            result = self._render_or_resume(adapter, ai_request, attempt, recovery_request_id)
        image_url = self._store_render_result(
            scene.render_job_id, scene.id, attempt.attempt_no, result, suffix=f"-{kind}"
        )
        a2_id = self._store_candidate_asset(
            scene, image_url, result, attempt=attempt, variant="ai_regenerated",
            object_path=(
                self._asset_path(
                    scene.render_job_id, scene.id, attempt.attempt_no, result, f"-{kind}"
                )
                if self.storage is not None
                else None
            ),
            asset_quality_context={
                "render_input_hash": input_hash,
                "renderer_config_hash": renderer_config_snapshot_hash(
                    scene.render_job.renderer_config_snapshot_json
                ),
                "generation_attempt_id": attempt.id,
                # 详情页直接读取上传时钉定的 object_path；order 为 model-input 序号。
                **(
                    _materialized_sent_input(
                        tuple(
                            {
                                asset.map_id: asset
                                for asset in delivery_bundle.control_maps
                            }[control.name]
                            for control in control_maps
                        ),
                        object_path_by_map_id={
                            c.name: c.object_path
                            for c in control_maps
                            if c.object_path
                        },
                    ).to_provenance()
                    if delivery_bundle is not None and control_maps
                    else {
                        CONTROL_MAPS_SENT_SCHEMA_VERSION_KEY: CONTROL_MAPS_SENT_SCHEMA_V3,
                        "control_maps_sent": [],
                    }
                ),
            },
        )
        self._finalize_attempt(attempt, "SUCCEEDED", result=result, asset_id=a2_id)
        return a2_id

    def _regenerate_control_inputs(self, scene, kind: str):
        """重建 A2 的冻结 ControlBundle + 签名 control_maps + 实发 input hash。

        与初次生成同源（spatial_model + layout + size_contract + camera，均从冻结
        SceneSpec/结构快照重建）；input hash 在初次生成的实发口径上叠加 prompt
        delta（版本化重生成指令），保证 input hash 实质变化（禁止 seed 伪差异）。
        """
        from app.domains.rendering.control_bundle import (
            build_control_bundle,
            bundle_for_delivery,
            load_style_reference_input,
        )

        job = scene.render_job
        size_contract = self._size_contract_for_job(job)
        if job.structure_snapshot is None or size_contract is None:
            raise RuntimeError("execute 全局重生成缺少结构快照或 size_contract")
        frozen_spec = self._load_frozen_scene_spec(job, scene)
        layout = _layout_from_spec(frozen_spec)
        camera_xy = _spec_camera_xy(frozen_spec)
        spatial_model = _spatial_model_from_v2(frozen_spec)
        if camera_xy is None:
            raise RuntimeError("execute 全局重生成缺少冻结用户相机")
        scene_spec_hash = (
            frozen_spec.metadata.content_hash
            if frozen_spec.metadata and frozen_spec.metadata.content_hash
            else (job.structure_snapshot.id if job.structure_snapshot is not None else "runtime")
        )
        (
            camera_eye_height_m,
            camera_target_height_m,
            camera_fov_horizontal_deg,
        ) = _spec_camera_render_parameters(frozen_spec)
        furniture_meshes = self._load_furniture_meshes(frozen_spec)
        appearance_primary, appearance_sheet = self._load_appearance_refs(
            frozen_spec, layout
        )
        real_geo_slots, footprint_slots = self._geometry_source_slots(
            layout, furniture_meshes
        )
        control_renderer_version = (
            frozen_spec.metadata.input_contract.control_renderer_version
        )
        geometry_maps = _rasterize_geometry_maps_for_bundle(
            control_renderer_version=control_renderer_version,
            spatial_model=spatial_model,
            room_type=scene.room_type,
            size_contract=size_contract,
            room_id=scene.structure_room_id,
            camera_xy=camera_xy,
            furniture_layout=layout,
            camera_eye_height_m=camera_eye_height_m,
            camera_target_height_m=camera_target_height_m,
            camera_fov_horizontal_deg=camera_fov_horizontal_deg,
            furniture_meshes=furniture_meshes,
        )
        bundle = build_control_bundle(
            spatial_model,
            scene.room_type,
            size_contract,
            room_id=scene.structure_room_id,
            camera_xy=camera_xy,
            furniture_layout=layout,
            furniture_style=self.furniture_control_style,
            scene_spec_hash=scene_spec_hash,
            camera_hash=_camera_hash_for_spec(frozen_spec, camera_xy),
            layout_hash=(layout_structure_hash(layout.to_dict()) if layout is not None else ""),
            schema_version=frozen_spec.metadata.input_contract.control_bundle_schema_version,
            style_reference=load_style_reference_input(
                frozen_spec.design.style_reference,
                self.storage,
            ),
            semantic_palette_version=frozen_spec.metadata.input_contract.semantic_palette_version,
            control_renderer_version=control_renderer_version,
            camera_eye_height_m=camera_eye_height_m,
            camera_target_height_m=camera_target_height_m,
            camera_fov_horizontal_deg=camera_fov_horizontal_deg,
            furniture_meshes=furniture_meshes,
            appearance_primary=tuple(appearance_primary),
            appearance_sheet_refs=tuple(appearance_sheet),
            real_geometry_slot_ids=real_geo_slots,
            footprint_slot_ids=footprint_slots,
            geometry_maps=geometry_maps,
            geometry_control_recipe_version=(
                frozen_spec.metadata.input_contract.geometry_control_recipe_version
            ),
        )
        control_maps = self._sign_control_maps(job, scene, bundle, self._next_attempt_no(scene.id))
        # A2 input_hash 与 Q0 契约一致:重建 bundle 的 _derive_bundle_hash(与初次生成
        # 同一实发口径),Q0 据此对账。prompt delta 只记 attempt.prompt,不进入控制
        # 输入 hash(审核 P1:包装 regenerate_kind 会让 A2 报 bundle_mismatch)。
        input_hash = bundle_for_delivery(bundle).bundle_hash
        frozen_prompt = getattr(frozen_spec.design, "frozen_prompt", "") or ""
        frozen_negative = getattr(frozen_spec.design, "frozen_negative_prompt", "") or ""
        return (
            bundle,
            control_maps,
            input_hash,
            frozen_prompt,
            frozen_negative,
            control_renderer_version,
        )

    def _sign_control_maps(self, job, scene, bundle, attempt_no: int) -> list:
        """与初次生成同源的 control_maps 签名投递（URL 失败即确定性失败）。

        M4-4/P1 修复：多张 appearance_ref 同 role，旧路径 {attempt}-{role}.png 互相
        覆盖、name=role 无法区分。改用 _control_map_path（order+role+map_id 摘要）+
        bundle_for_delivery（只发 model_input，剔除 quality_only instance），name 用
        map_id——与初次生成、Q0 对账同一身份契约。
        """
        control_maps = []
        if self.storage is None:
            return control_maps
        delivery_bundle = bundle_for_delivery(bundle)
        for order, asset in enumerate(delivery_bundle.control_maps):
            control_path = _control_map_path(job.id, scene.id, attempt_no, order, asset)
            self.storage.put_bytes(control_path, "image/png", asset.png_bytes)
            object_error = self._control_object_error(
                control_path,
                expected_bytes=asset.png_bytes,
            )
            if object_error is not None:
                raise RuntimeError(
                    f"{object_error}: execute 控制图对象预检失败: map_id={asset.map_id}"
                )
            control_url = self._control_signed_url(control_path)
            if control_url is None:
                raise RuntimeError(
                    f"{error_codes.INPUT_CONTROL_MAP_SIGNATURE_FAILED}: "
                    f"execute 全局重生成控制图签名失败: map_id={asset.map_id}"
                )
            control_maps.append(
                AiRenderControlMap(
                    name=asset.map_id, url=control_url, content_type="image/png",
                    size_bytes=len(asset.png_bytes), role=asset.role,
                    object_path=control_path,
                    delivery=asset.delivery,
                )
            )
        return control_maps

    def _store_candidate_asset(
        self, scene, image_url, result, *, attempt, variant, object_path: str | None = None,
        asset_quality_context: dict | None = None,
    ) -> str:
        """execute 下把 repair/regenerate 结果落为 candidate（非 selected）。

        ``object_path`` 必须与 ``_store_render_result`` 上传路径同源：后续
        ``evaluate_candidate_quality`` 与 A/B 比较都按 ``asset.object_path`` 读字节，
        缺失会被 Q1 判对象缺失失败。``asset_quality_context`` 提供 Q0 对账所需的
        ``render_input_hash``/``renderer_config_hash``/``control_maps_sent``——缺失
        会让 repair B / A2 在 Q0 报 provenance_missing（审核 P1）。
        """
        quality = asset_quality_context or {}
        asset_id = str(uuid4())
        self.db_session.add(
            db_models.RenderAsset(
                id=asset_id, render_scene_id=scene.id, image_url=image_url,
                width=result.width, height=result.height,
                provider_request_id=result.provider_request_id,
                status="candidate", variant=variant,
                object_path=object_path,
                content_hash=(
                    hashlib.sha256(result.image_bytes).hexdigest() if result.image_bytes else None
                ),
                mime_type=result.mime_type,
                render_input_hash=quality.get("render_input_hash"),
                renderer_config_hash=quality.get("renderer_config_hash"),
                provenance_manifest_json=_asset_provenance_manifest(quality),
            )
        )
        self.db_session.flush()
        return asset_id

    def _read_asset_bytes(self, asset) -> bytes:
        if self.storage is not None and asset.object_path:
            download = self.storage.open_object(asset.object_path)
            body = download.body
            try:
                return body.read() if hasattr(body, "read") else bytes(body)
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()
        raise RuntimeError(f"无法读取 candidate 字节: {asset.id}")

    def _repair_source_url(self, asset) -> str:
        """execute 局部修复源 candidate 的公网 URL（control_maps 投递）。"""
        if self.storage is None or not asset.object_path:
            raise RuntimeError(f"局部修复源 candidate 无对象路径: {asset.id}")
        url = self._control_signed_url(asset.object_path)
        if url is None:
            raise RuntimeError(f"局部修复源 candidate 签名 URL 失败: {asset.id}")
        return url

    def _repair_model_config_hash(self) -> str:
        from app.domains.rendering.recovery_contracts import canonical_recovery_sha256

        return canonical_recovery_sha256(self.repairer_snapshot or self.model_snapshot or {})

    def _compare_candidates_ab(
        self,
        scene,
        a_id,
        b_id,
        *,
        verdict_a,
        verdict_b,
    ) -> str:
        """C4 A/B 保护区漂移硬闸：读 A/B 字节 + repair_region，返回比较 decision。"""
        from app.domains.rendering.edit_comparison import compare_candidates

        a = self.db_session.get(db_models.RenderAsset, a_id)
        b = self.db_session.get(db_models.RenderAsset, b_id)
        if a is None or b is None:
            raise RuntimeError("execute A/B 比较源/候选缺失")
        # repair_region 取最近 LOCAL_BBOX_REPAIR 决策的 repair_region_json。
        decision = self.db_session.scalar(
            select(db_models.RenderRecoveryDecision)
            .where(
                db_models.RenderRecoveryDecision.render_scene_id == scene.id,
                db_models.RenderRecoveryDecision.action == "LOCAL_BBOX_REPAIR",
            )
            .order_by(db_models.RenderRecoveryDecision.created_at.desc())
            .limit(1)
        )
        region_doc = (decision.decision_json or {}).get("repair_region") if decision else None
        if not region_doc:
            raise RuntimeError("execute A/B 比较缺少 repair_region 决策留痕")
        from app.domains.rendering.recovery_contracts import RepairRegionV1

        region = RepairRegionV1.model_validate(region_doc)
        report = compare_candidates(
            source_image_bytes=self._read_asset_bytes(a),
            candidate_image_bytes=self._read_asset_bytes(b),
            source_asset_content_hash=a.content_hash or "",
            candidate_asset_content_hash=b.content_hash or "",
            region=region,
            target_region_improvement=(
                "pass"
                if verdict_b.deliverable
                else ("unknown" if verdict_b.q3_state == "UNKNOWN" else "fail")
            ),
            q3_candidate_result=verdict_b.q3_state.lower(),
            new_blocking_issue=verdict_b.new_blocking_issue,
        )
        return report.decision

    def _select_winning_candidate(
        self,
        scene: db_models.RenderScene,
        token: str,
        candidate_id: str,
        *,
        generation_attempt: db_models.RenderAttempt,
        generation_result: AiRenderResult,
    ) -> str | None:
        """fencing 事务：把获胜 candidate 标记 selected、落 scene 终态与质量 outbox。"""
        if not self._release_scene(scene, token, RenderSceneStatus.SUCCEEDED, None):
            return None
        asset = self.db_session.get(db_models.RenderAsset, candidate_id)
        if asset is None:
            return None
        asset.status = "selected"
        scene.selected_asset_id = asset.id
        # 终态化 generation attempt（与既有 _commit_succeeded_asset 同语义）：
        # 成功路径不得留下 RUNNING 悬挂 attempt。
        self._finalize_attempt_in_transaction(
            generation_attempt, "SUCCEEDED",
            result=generation_result, asset_id=asset.id,
        )
        quality_event = OutboxService(self.db_session).write_event(
            tenant_id=scene.render_job.tenant_id,
            event_type=QUALITY_REQUESTED_EVENT_TYPE,
            aggregate_id=asset.id,
            payload={
                "tenant_id": scene.render_job.tenant_id,
                "render_scene_id": scene.id,
                "render_asset_id": asset.id,
                "event_created_at": datetime.now(UTC).isoformat(),
            },
        )
        self.db_session.commit()
        self._dispatch_quality_request(quality_event)
        return asset.id


    def _commit_succeeded_asset(
        self,
        scene: db_models.RenderScene,
        image_url: str,
        result: AiRenderResult,
        *,
        asset_quality_context: dict | None,
        generation_attempt: db_models.RenderAttempt,
        generation_result: AiRenderResult,
        generation_base_asset_id: str | None,
        refine_attempt: db_models.RenderAttempt | None,
    ) -> str:
        """selected 资产、attempt 关联和质量 outbox 同一事务落库，返回 asset_id。

        B1.6(设计 §4 顺序 1-2,纯增量):落库同事务补齐 Q0/Q1 对账留痕
        (content_hash/object_path/mime_type/render_input_hash/
        renderer_config_hash/provenance.control_maps_sent),再写
        ``render_asset.quality_requested`` 事件——**先 flush 资产再写事件**:
        事件只在资产确定可持久化时产生;任何一步失败整体回滚,回滚后既无
        资产也无事件(§10「事务内写入质量评测 outbox 事件」)。质量 worker
        只消费事件,绝不反向修改 selected/状态/配额/通知(§4 顺序 6、§10)。

        既有唯一约束 ``uq_render_assets_scene_variant_input_renderer``
        (260721 RENDER-002):同 (scene, variant, 输入hash, 配置hash) 的行
        只允许一行——留痕列被 B1.6 激活后,同输入重渲染(未改布局重试)
        的第二版资产会撞该约束。此处显式收敛(rollback + RuntimeError)
        而不是让裸 IntegrityError 逃逸:主链任务层将归因为确定性失败并
        按既有失败路径处理;唯一约束语义(同输入幂等身份)本身不在本
        Task 改动范围,重渲染需要新身份时由 variant 演进承担(见计划
        B1.6 评审遗留记录)。
        """
        asset_id = str(uuid4())
        quality = asset_quality_context or {}
        self.db_session.add(
            db_models.RenderAsset(
                id=asset_id,
                render_scene_id=scene.id,
                image_url=image_url,
                width=result.width,
                height=result.height,
                provider_request_id=result.provider_request_id,
                status="selected",
                variant="ai_primary",
                object_path=quality.get("object_path"),
                content_hash=(
                    hashlib.sha256(result.image_bytes).hexdigest()
                    if result.image_bytes
                    else None
                ),
                mime_type=result.mime_type,
                render_input_hash=quality.get("render_input_hash"),
                renderer_config_hash=quality.get("renderer_config_hash"),
                provenance_manifest_json=_asset_provenance_manifest(quality),
            )
        )
        # 阶段一单 attempt 即选中;择优随 OPT3-1 VLM / OPT2-7 双机位启用
        scene.selected_asset_id = asset_id
        try:
            self.db_session.flush()  # 资产可持久化是先决条件:失败则事件不产生
        except IntegrityError as error:
            self.db_session.rollback()
            raise RuntimeError(
                f"render asset identity conflict(scene={scene.id}): "
                "同 (variant, 输入, 配置) 的渲染资产已存在(260721 唯一约束);"
                "同输入重渲染与既有幂等身份约束冲突,须以新 variant 或输入演进"
            ) from error
        # 质量事件与它依赖的 attempt 证据必须同一 commit 可见。精修链里
        # selected B 的 provenance 显式锚定 generation attempt，worker 不再猜测"最新终态"。
        generation_asset_id = (
            generation_base_asset_id if refine_attempt is not None else asset_id
        )
        self._finalize_attempt_in_transaction(
            generation_attempt,
            "SUCCEEDED",
            result=generation_result,
            asset_id=generation_asset_id,
        )
        quality_event = OutboxService(self.db_session).write_event(
            tenant_id=scene.render_job.tenant_id,
            event_type=QUALITY_REQUESTED_EVENT_TYPE,
            aggregate_id=asset_id,
            payload={
                "tenant_id": scene.render_job.tenant_id,
                "render_scene_id": scene.id,
                "render_asset_id": asset_id,
                # P2 埋点:事件提交时刻入载荷,worker 据此算 queue_wait_ms
                # (质量队列等待时长,分钟级最终一致性指标,不入渲染 P95);
                # beat 重投复用同一载荷,两端同基准。
                "event_created_at": datetime.now(UTC).isoformat(),
            },
        )
        self.db_session.commit()
        self._dispatch_quality_request(quality_event)
        return asset_id

    def _finalize_scene_failed(
        self,
        scene: db_models.RenderScene,
        token: str,
        failure_reason: str,
        *,
        failure_code: str,
        failure_origin: str = "system",
        rejected_image: tuple[str, AiRenderResult] | None = None,
        asset_quality_context: dict | None = None,
    ) -> str | None:
        """落 FAILED 终态,可选写 rejected 候选资产,返回其 asset_id。被 fencing 拦下则返回 None。

        failure_code/failure_origin(user|system|provider):OPT3-2 结构化归因,配额冲正据此判。
        B1.6:rejected 资产同样补齐字节/输入留痕(纯增量,供审计与离线评测);
        不发质量事件——该字节已被既有 hard gate 裁决(见模块头覆盖范围决策)。"""
        if not self._release_scene(
            scene,
            token,
            RenderSceneStatus.FAILED,
            failure_reason,
            failure_code=failure_code,
            failure_origin=failure_origin,
        ):
            return None
        asset_id: str | None = None
        if rejected_image is not None:
            image_url, result = rejected_image
            quality = asset_quality_context or {}
            asset_id = str(uuid4())
            self.db_session.add(
                db_models.RenderAsset(
                    id=asset_id,
                    render_scene_id=scene.id,
                    image_url=image_url,
                    width=result.width,
                    height=result.height,
                    provider_request_id=result.provider_request_id,
                    status="rejected",
                    object_path=quality.get("object_path"),
                    content_hash=(
                        hashlib.sha256(result.image_bytes).hexdigest()
                        if result.image_bytes
                        else None
                    ),
                    mime_type=result.mime_type,
                    render_input_hash=quality.get("render_input_hash"),
                    renderer_config_hash=quality.get("renderer_config_hash"),
                    provenance_manifest_json=_asset_provenance_manifest(quality),
                )
            )
        self.db_session.commit()
        return asset_id

    def _release_scene(
        self,
        scene: db_models.RenderScene,
        token: str,
        status: RenderSceneStatus,
        failure_reason: str | None,
        failure_code: str | None = None,
        failure_origin: str | None = None,
    ) -> bool:
        """claim token fencing:仅当仍持有租约时落终态。被 watchdog 回收(token 变更)则跳过写入。"""
        result = self.db_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene.id,
                db_models.RenderScene.claim_token == token,
            )
            .values(
                status=status.value,
                failure_reason=failure_reason,
                failure_code=failure_code,
                failure_origin=failure_origin,
                claim_token=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
            )
        )
        if result.rowcount == 0:
            # 旧执行者:租约已被 watchdog 回收并可能已被新一轮抢占,禁止写回
            self.db_session.rollback()
            log_event("render.scene.fenced_out", scene_id=scene.id)
            return False
        # 场景收尾即进展:刷新 job 活跃时间(OPT1-6);随调用方 commit 一并落库
        scene.render_job.updated_at = datetime.now(UTC)
        return True

    def _notify_scene_progress(self) -> None:
        if self.on_scene_progress is not None:
            self.on_scene_progress()

    def _dispatch_quality_request(self, event) -> None:
        """提交后直投质量评测任务(render.job.enqueue 同模式);失败留 pending,
        由 beat ``dispatch_outbox_events`` 补发(§10 分钟级最终一致性)。

        直投失败绝不影响渲染主链:事件已在上一事务提交,派发只是优化。
        """
        try:
            from app.workers.quality_tasks import dispatch_quality_evaluation

            dispatch_quality_evaluation(dict(event.payload))
            event.status = "published"
            event.published_at = datetime.now(UTC)
            self.db_session.commit()
        except Exception as error:  # noqa: BLE001 — 补发兜底,主链不感知
            self.db_session.rollback()
            log_event(
                "render.asset.quality_enqueue_deferred",
                outbox_event_id=event.id,
                error_code=error.__class__.__name__,
            )

    @contextmanager
    def _keep_scene_alive(self, scene_id: str, claim_token: str) -> Iterator[None]:
        """外部模型调用期间按租约的 1/3 周期续租，退出前再刷新一次。

        心跳失败不掩盖供应商原始结果；claim token fencing 仍会阻止失租执行者写回。
        """
        if self.on_scene_heartbeat is None:
            yield
            return

        stopped = Event()
        interval_seconds = max(min(self.scene_lease_seconds / 3, 60.0), 1.0)

        def heartbeat() -> None:
            try:
                renewed = self.on_scene_heartbeat(scene_id, claim_token)
            except Exception as error:  # noqa: BLE001 — 心跳是保护层，不遮蔽模型异常
                log_event(
                    "render.scene.heartbeat_failed",
                    scene_id=scene_id,
                    error_code=error.__class__.__name__,
                )
                return
            if not renewed:
                log_event("render.scene.heartbeat_lost_lease", scene_id=scene_id)

        heartbeat()

        def heartbeat_loop() -> None:
            while not stopped.wait(interval_seconds):
                heartbeat()

        thread = Thread(
            target=heartbeat_loop,
            name=f"render-heartbeat-{scene_id}",
            daemon=True,
        )
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join(timeout=1.0)
            heartbeat()

    def _next_attempt_no(self, scene_id: str, attempt_type: str = "generation") -> int:
        current_max = self.db_session.scalar(
            select(func.max(db_models.RenderAttempt.attempt_no)).where(
                db_models.RenderAttempt.render_scene_id == scene_id,
                db_models.RenderAttempt.attempt_type == attempt_type,
            )
        )
        return (current_max or 0) + 1

    def _interrupted_provider_request_id(
        self,
        scene_id: str,
        attempt_type: str,
    ) -> str | None:
        """取 watchdog 收敛的最新上游任务 ID，供重入 worker 恢复而非重提。"""
        return self.db_session.scalar(
            select(db_models.RenderAttempt.provider_request_id)
            .where(
                db_models.RenderAttempt.render_scene_id == scene_id,
                db_models.RenderAttempt.attempt_type == attempt_type,
                db_models.RenderAttempt.status == "INTERRUPTED",
                db_models.RenderAttempt.provider_request_id.is_not(None),
            )
            .order_by(db_models.RenderAttempt.attempt_no.desc())
            .limit(1)
        )

    def _render_or_resume(
        self,
        renderer: AiRenderAdapter,
        request: AiRenderRequest,
        attempt: db_models.RenderAttempt,
        recovery_request_id: str | None,
    ) -> AiRenderResult:
        """优先恢复已提交的异步任务；不支持恢复时 fail closed，禁止自动重提。"""
        if recovery_request_id is None:
            return renderer.render_scene(request)
        self._record_provider_request_id(attempt, recovery_request_id)
        resume_scene = getattr(renderer, "resume_scene", None)
        if not callable(resume_scene):
            raise AiRenderError(
                "检测到已提交但中断的供应商任务，当前适配器不支持恢复，已阻止重复提交"
            )
        log_event(
            "render.attempt.provider_task_resumed",
            render_attempt_id=attempt.id,
        )
        return resume_scene(recovery_request_id)

    def _start_attempt(
        self,
        scene_id: str,
        attempt_no: int,
        prompt: str,
        negative_prompt: str,
        control_image_hash: str | None,
        *,
        attempt_type: str = "generation",
        snapshot: dict | None = None,
        input_hash: str | None = None,
    ) -> db_models.RenderAttempt:
        """write-ahead:调外部前写 RUNNING 行并独立 commit。

        attempt_type:generation(主) | repair(局部修复) | quality_vlm。
        snapshot 缺省用主模型快照;repair/quality 传对应模型快照以留痕。
        input_hash(A8, #2 实发口径):**实际发给供应商**的控制输入指纹——按实发图
        集合以 bundle_hash 同一规则推导(单图降级 = whitebox-only 子集 hash;
        storage 缺席无图可发 = whitebox content_hash),消费方可据此精确还原
        "供应商实际收到的控制输入"。
        renderer_config_hash 由本方法按 job 冻结快照自动补齐(B1.6,Q0 三方
        对账的 attempt 侧分量;与 asset 侧同源的 ``renderer_config_snapshot_hash``)。
        """
        snap = snapshot if snapshot is not None else self.model_snapshot
        scene = self.db_session.get(db_models.RenderScene, scene_id)
        attempt = db_models.RenderAttempt(
            id=str(uuid4()),
            render_scene_id=scene_id,
            attempt_type=attempt_type,
            attempt_no=attempt_no,
            status="RUNNING",
            model_protocol=snap.get("protocol"),
            model_name=snap.get("model"),
            model_params_json=snap.get("params"),
            prompt=prompt,
            negative_prompt=negative_prompt or None,
            control_image_hash=control_image_hash,
            input_hash=input_hash,
            renderer_config_hash=renderer_config_snapshot_hash(
                scene.render_job.renderer_config_snapshot_json if scene else None
            ),
            unit_price_snapshot_json=snap.get("unit_price"),
            started_at=datetime.now(UTC),
        )
        self.db_session.add(attempt)
        self.db_session.commit()
        return attempt

    def _finalize_attempt(
        self,
        attempt: db_models.RenderAttempt | None,
        status: str,
        *,
        result: AiRenderResult | None = None,
        error_code: str | None = None,
        asset_id: str | None = None,
        usage_json: dict | None = None,
    ) -> None:
        """终态条件更新 WHERE status='RUNNING' —— attempt 层 fencing。

        watchdog 已将超租约场景的 RUNNING attempt 收敛为 INTERRUPTED,旧执行者返回时
        此更新 no-op(与场景层 claim token fencing 闭环)。attempt=None(write-ahead
        之前即失败)时无行可更新,直接返回。
        """
        if attempt is None:
            return
        self._finalize_attempt_in_transaction(
            attempt,
            status,
            result=result,
            error_code=error_code,
            asset_id=asset_id,
            usage_json=usage_json,
        )
        self.db_session.commit()

    def _finalize_attempt_in_transaction(
        self,
        attempt: db_models.RenderAttempt,
        status: str,
        *,
        result: AiRenderResult | None = None,
        error_code: str | None = None,
        asset_id: str | None = None,
        usage_json: dict | None = None,
    ) -> None:
        """写 attempt 终态但不提交，供 selected 资产/outbox 原子收尾复用。"""
        now = datetime.now(UTC)
        duration_ms = None
        if attempt.started_at is not None:
            started = attempt.started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            duration_ms = int((now - started).total_seconds() * 1000)
        values: dict[str, object | None] = {
            "status": status,
            "finished_at": now,
            "duration_ms": duration_ms,
            "error_code": error_code,
            "asset_id": asset_id,
            "usage_json": usage_json,
        }
        if result is not None:
            values["provider_request_id"] = result.provider_request_id
            values["usage_json"] = result.usage_json
            values["seed"] = result.seed
        provider_request = (attempt.usage_json or {}).get("provider_request")
        if provider_request is not None:
            values["usage_json"] = {
                **(values["usage_json"] or {}), "provider_request": provider_request,
            }
        self.db_session.execute(
            update(db_models.RenderAttempt)
            .where(
                db_models.RenderAttempt.id == attempt.id,
                db_models.RenderAttempt.status == "RUNNING",
            )
            .values(**values)
        )

    def _record_provider_request(self, attempt: db_models.RenderAttempt, data: dict) -> None:
        """提交前留痕；写入失败则不调用供应商，冻结输入和配置字段保持原义。"""
        result = self.db_session.execute(
            update(db_models.RenderAttempt)
            .where(
                db_models.RenderAttempt.id == attempt.id,
                db_models.RenderAttempt.status == "RUNNING",
            )
            .values(usage_json={**(attempt.usage_json or {}), "provider_request": data})
        )
        if result.rowcount != 1:
            raise RuntimeError("渲染调用已不处于运行状态，停止提交供应商")
        self.db_session.commit()

    def _record_provider_request_id(
        self,
        attempt: db_models.RenderAttempt | None,
        provider_request_id: str,
    ) -> None:
        """异步供应商 submit 回执 write-ahead；后续失败不得清空该字段。"""
        if attempt is None or not provider_request_id:
            return
        try:
            result = self.db_session.execute(
                update(db_models.RenderAttempt)
                .where(
                    db_models.RenderAttempt.id == attempt.id,
                    db_models.RenderAttempt.status == "RUNNING",
                )
                .values(provider_request_id=provider_request_id)
            )
            self.db_session.commit()
            if result.rowcount == 0:
                log_event(
                    "render.attempt.provider_request_id_fenced_out",
                    render_attempt_id=attempt.id,
                )
        except Exception as error:  # noqa: BLE001 — 已提交上游任务，禁止因留痕失败重提
            self.db_session.rollback()
            log_event(
                "render.attempt.provider_request_id_persist_failed",
                render_attempt_id=attempt.id,
                error_code=error.__class__.__name__,
            )

    def _summarize_job(self, job: db_models.RenderJob) -> None:
        # 汇总前重读:expire beat 可能在渲染期间已把 job 置 EXPIRED(另一 session)。
        # 短路——场景结果各自已 commit,不做 EXPIRED→X 的非法转移,保留"已过期"文案。
        self.db_session.refresh(job)
        if RenderJobStatus(job.status) == RenderJobStatus.EXPIRED:
            log_event("render.job.expired_before_summary", render_job_id=job.id)
            return

        success_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in job.scenes
        )
        failed_count = sum(
            scene.status == RenderSceneStatus.FAILED.value for scene in job.scenes
        )

        if failed_count == 0:
            self._set_job_status(job, RenderJobStatus.SUCCEEDED)
            job.failure_summary = None
        elif success_count == 0:
            self._set_job_status(job, RenderJobStatus.FAILED)
            job.failure_summary = f"{failed_count} 个场景渲染失败"
        else:
            self._set_job_status(job, RenderJobStatus.PARTIAL_READY)
            job.failure_summary = f"{failed_count} 个场景渲染失败"

    def _reverse_quota_if_pre_provider_input_failure(
        self,
        job: db_models.RenderJob,
    ) -> None:
        """所有场景在供应商调用前因输入/能力失败时，幂等返还整单额度。

        generation attempt 是供应商调用的 write-ahead 边界；只要存在一行就保守
        视为供应商可能已受理，不自动返还。这样不会改变已受理后的既有计费语义。
        """
        if RenderJobStatus(job.status) != RenderJobStatus.FAILED or not job.scenes:
            return
        if any(
            scene.status != RenderSceneStatus.FAILED.value
            or error_codes.group_of(scene.failure_code or "")
            not in {error_codes.PREFIX_INPUT, error_codes.PREFIX_CAPABILITY}
            for scene in job.scenes
        ):
            return
        generation_attempt_id = self.db_session.scalar(
            select(db_models.RenderAttempt.id)
            .join(db_models.RenderScene)
            .where(
                db_models.RenderScene.render_job_id == job.id,
                db_models.RenderAttempt.attempt_type == "generation",
            )
            .limit(1)
        )
        if generation_attempt_id is not None:
            return
        debit_id = self.db_session.scalar(
            select(db_models.DailyQuotaLedger.id)
            .where(
                db_models.DailyQuotaLedger.render_job_id == job.id,
                db_models.DailyQuotaLedger.entry_type == "debit",
            )
            .limit(1)
        )
        if debit_id is None:
            return
        try:
            QuotaService(self.db_session, daily_limit=0).reverse_for_render_job(
                job.user_id,
                job.id,
            )
            log_event(
                "render.job.pre_provider_input_quota_reversed",
                render_job_id=job.id,
            )
        except QuotaReversalError as error:
            log_event(
                "render.job.pre_provider_input_quota_reversal_skipped",
                render_job_id=job.id,
                error_code=error.__class__.__name__,
            )

    def _set_job_status(self, job: db_models.RenderJob, target: RenderJobStatus) -> None:
        current = RenderJobStatus(job.status)
        if current == target:
            return
        ensure_render_job_transition_allowed(current, target)
        job.status = target.value

    def _asset_path(
        self, job_id: str, scene_id: str, attempt_no: int, result: AiRenderResult,
        suffix: str = "",
    ) -> str:
        # 路径含 attempt 维度(OPT1-13):重试不再覆盖旧图,留痕 hash 恒指向存在的文件。
        # suffix(OPT4-5)区分同 attempt 的精修底图(-base)与最终交付图。
        extension = ASSET_EXTENSIONS_BY_MIME_TYPE.get(result.mime_type, "jpg")
        return f"render-jobs/{job_id}/scenes/{scene_id}/{attempt_no}{suffix}.{extension}"

    def _load_frozen_scene_spec(
        self, job: db_models.RenderJob, scene: db_models.RenderScene
    ) -> SceneSpecV2:
        """读取当前唯一受支持的 SceneSpec V2；缺失或旧版本均硬失败。"""
        if scene.scene_spec_snapshot_id is None:
            raise InputSnapshotInvalidError(
                "input_snapshot_invalid: 渲染场景缺少冻结 SceneSpec V2"
            )
        clean_factory = sessionmaker(
            bind=self.db_session.get_bind(), autoflush=False, autocommit=False
        )
        try:
            with clean_factory() as clean_session:
                spec = SceneSpecSnapshotService(clean_session).load_spec(
                    tenant_id=job.tenant_id,
                    snapshot_id=scene.scene_spec_snapshot_id,
                )
                self._validate_v2_runtime_contract(job, spec)
                return spec
        except Exception as error:
            log_event(
                "render.scene_spec.load_failed",
                job_id=job.id,
                scene_id=scene.id,
                scene_spec_snapshot_id=scene.scene_spec_snapshot_id,
                error_code=error.__class__.__name__,
            )
            raise InputSnapshotInvalidError(
                f"input_snapshot_invalid: 冻结 SceneSpec 读取失败 "
                f"(scene_spec_snapshot_id={scene.scene_spec_snapshot_id}): "
                f"{error.__class__.__name__}: {error}"
            ) from error

    def _load_furniture_meshes(self, spec: SceneSpecV2) -> dict[str, GlbMesh]:
        """薄包装：委托模块级 `_load_furniture_meshes_from_storage`（生产/Q0 回放同口径）。"""
        storage = getattr(self, "design_model_storage", self.storage)
        return _load_furniture_meshes_from_storage(storage, spec)

    def _load_appearance_refs(
        self,
        spec: SceneSpecV2,
        layout: FurnitureLayout | None,
    ) -> tuple[list, list]:
        """薄包装：委托模块级 `_load_appearance_refs_from_storage`（生产/Q0 回放同口径）。"""
        storage = getattr(self, "design_model_storage", self.storage)
        return _load_appearance_refs_from_storage(storage, spec, layout)

    @staticmethod
    def _geometry_source_slots(
        layout: FurnitureLayout | None, furniture_meshes: dict[str, object]
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """薄包装：委托模块级 `_geometry_source_slots`（生产/Q0 回放同口径）。"""
        return _geometry_source_slots(layout, furniture_meshes)

    def _validate_v2_runtime_contract(
        self,
        job: db_models.RenderJob,
        spec: SceneSpecV2,
    ) -> None:
        snapshot = job.renderer_config_snapshot_json
        raw_contract = (
            snapshot.get("input_contract")
            if isinstance(snapshot, dict)
            else None
        )
        frozen_contract = spec.metadata.input_contract
        try:
            normalized_raw_contract = FrozenInputContractV2.model_validate(
                raw_contract
            ).model_dump(mode="json")
        except Exception as exc:
            raise ValueError("job renderer_config input_contract 无效") from exc
        if normalized_raw_contract != frozen_contract.model_dump(mode="json"):
            raise ValueError(
                "SceneSpec V2 input_contract 与 job renderer_config 快照不一致"
            )
        if (
            frozen_contract.camera_contract_version
            not in SUPPORTED_CAMERA_CONTRACT_VERSIONS
        ):
            raise ValueError(
                "SceneSpec V2 camera_contract_version="
                f"{frozen_contract.camera_contract_version!r} 当前运行时不支持"
            )
        if (
            frozen_contract.control_bundle_schema_version
            not in SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS
        ):
            raise ValueError(
                "SceneSpec V2 control_bundle_schema_version="
                f"{frozen_contract.control_bundle_schema_version!r} "
                "当前运行时不支持"
            )
        if (
            frozen_contract.control_renderer_version
            not in SUPPORTED_CONTROL_RENDERER_VERSIONS
        ):
            raise ValueError(
                "SceneSpec V2 control_renderer_version="
                f"{frozen_contract.control_renderer_version!r} 当前运行时不支持"
            )
        if (
            frozen_contract.semantic_palette_version
            not in SUPPORTED_SEMANTIC_PALETTE_VERSIONS
        ):
            raise ValueError(
                "SceneSpec V2 semantic_palette_version="
                f"{frozen_contract.semantic_palette_version!r} 当前运行时不支持"
            )
        if frozen_contract.viewport_contract_version != CAMERA_VIEWPORT_CONTRACT_VERSION:
            raise ValueError(
                "SceneSpec V2 viewport_contract_version 当前运行时不支持"
            )
        if (
            frozen_contract.control_map_style != self.control_map_style
            or frozen_contract.furniture_control_style
            != self.furniture_control_style
            or frozen_contract.render_mode != self.render_mode
        ):
            raise ValueError(
                "SceneSpec V2 控制图/家具/render_mode 与 worker 冻结装配不一致"
            )

    def _style_code_for_scene(self, scene: db_models.RenderScene) -> str:
        spec = self._load_frozen_scene_spec(scene.render_job, scene)
        return spec.metadata.style_template_code or ""

    def _size_contract_for_job(self, job: db_models.RenderJob) -> SizeContract | None:
        """只读取新任务冻结的尺寸合同；缺失、旧版本或非法值均返回 None。"""
        snapshot = job.renderer_config_snapshot_json
        if (
            not isinstance(snapshot, dict)
            or snapshot.get("version") != RENDER_CONFIG_SNAPSHOT_V1
        ):
            log_event(
                "render.renderer_config_snapshot.unsupported_version",
                job_id=job.id,
                snapshot_version=(
                    snapshot.get("version") if isinstance(snapshot, dict) else None
                ),
            )
            return None
        raw = snapshot.get("size_contract")
        if isinstance(raw, dict):
            try:
                return SizeContract(
                    logical_viewport=_size_pair(raw["logical_viewport"]),
                    provider_input=_size_pair(raw["provider_input"]),
                    requested_output=_size_pair(raw["requested_output"]),
                    resize_policy_version=str(raw["resize_policy_version"]),
                )
            except (KeyError, TypeError, ValueError):
                pass
        log_event("render.size_contract.snapshot_invalid", job_id=job.id)
        return None

    @staticmethod
    def _provider_failure_code(error: AiRenderError) -> str:
        """provider 异常 → 分组码(§11.1):映射表命中的走 to_grouped_code;未映射的
        AiRenderError 子类统一归 provider_error,不再把 Python 类名裸泄露给消费方。"""
        class_name = error.__class__.__name__
        if class_name in error_codes.LEGACY_TO_GROUPED:
            return error_codes.to_grouped_code(class_name)
        return error_codes.PROVIDER_ERROR

    def _structure_scene_failure(
        self,
        spatial_model: SpatialModel | None,
        scene: db_models.RenderScene,
    ) -> tuple[str, str] | None:
        """场景级结构语义校验(OPT1-14),返回 (failure_reason, failure_code) 或 None(可渲染)。"""
        if spatial_model is None or not spatial_model.rooms:
            return f"{STRUCTURE_EMPTY}: 结构数据无有效房间", STRUCTURE_EMPTY
        target_room = select_target_room(
            spatial_model.rooms, scene.structure_room_id, scene.room_type
        )
        if target_room is None:
            return f"{STRUCTURE_ROOM_MISSING}: 未能匹配目标房间", STRUCTURE_ROOM_MISSING
        if validate_room(target_room) is not None:
            return f"{STRUCTURE_ROOM_INVALID}: 目标房间几何无效", STRUCTURE_ROOM_INVALID
        return None

    def _store_render_result(
        self,
        job_id: str,
        scene_id: str,
        attempt_no: int,
        result: AiRenderResult,
        suffix: str = "",
    ) -> str:
        if self.storage is None:
            return result.image_url
        # #11(OPT3-5):缺字节显式失败,不再把 image_url 文本当图片写坏存储(收紧 AiRenderResult 语义)
        if not result.image_bytes:
            raise AiRenderError("render result has no image bytes to store")
        return self.storage.put_bytes(
            self._asset_path(job_id, scene_id, attempt_no, result, suffix),
            result.mime_type,
            result.image_bytes,
            public_read=True,
        ).url

    def _check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        if self.quality_checker is not None:
            self.quality_checker.check_render_result(scene_id, result)

    def _check_asset(
        self,
        scene_id: str,
        image_url: str,
        result: AiRenderResult,
    ) -> None:
        if self.quality_checker is not None:
            self.quality_checker.check_asset(
                scene_id=scene_id,
                image_url=image_url,
                width=result.width,
                height=result.height,
            )

    def _check_job(self, job: db_models.RenderJob) -> None:
        if self.quality_checker is not None:
            self.quality_checker.check_job(job)

    def _apply_job_quality_failure(
        self,
        job: db_models.RenderJob,
        error: QualityCheckError,
    ) -> None:
        issues_by_scene_id = {
            issue.scene_id: issue for issue in error.issues if issue.scene_id is not None
        }
        for scene in job.scenes:
            issue = issues_by_scene_id.get(scene.id)
            if issue is None:
                continue
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_reason = f"{issue.code}: {issue.message}"
            scene.failure_code = error_codes.to_grouped_code(issue.code)
            scene.failure_origin = "system"
