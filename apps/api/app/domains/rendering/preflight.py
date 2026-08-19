"""渲染前确定性校验(preflight)(阶段 A / Task A6,设计 §6.2)。

为什么需要 preflight:模型调用按次计费且不可撤销,而结构为空、机位越界、
控制图尺寸与尺寸契约不符、协议能力不支持这类错误**在发包前就能确定**。设计
§6.2 要求模型调用前先做一轮确定性校验——preflight 失败**不调用模型**,直接
以 ``input_*``/``capability_*`` 分组码结束场景,让失败归因可聚合、可回放,
而不是把注定失败的请求打进供应商再靠异常归因。

本模块只做四类校验(结构/相机/控制包尺寸/协议能力),全部复用既有确定性件:

- 结构:``structure_validation.validate_spatial_model``(构建后语义校验,内部
  逐房间走 ``validate_room``;旧码 structure_* 在此直接以新分组码
  input_structure_* 产出);
- 相机:与 ``structure_validation.MAX_COORD_MM`` 同语义的有限性 + 坐标界校验,
  几何合法性(房间内/最小间距)统一走
  ``perspective.validate_user_camera_xy``——与建单冻结闸和 SceneSpec Builder
  同一事实源(目标房间非空时加做「相机位于合法区域」,
  eye/target 须在房间多边形内,复用 ``room_openings.point_in_polygon``
  射线法);
- 控制包:``ControlBundle`` 各 model_input 图与 ``SizeContract`` 的一致性;
- 能力:``ai_render.capabilities.get_capabilities`` 协议能力矩阵。

边界(YAGNI):纯函数、不读库、不调模型、不触对象存储;不做 Q3/语义判断,
不做布局碰撞详细检测。接线进 pipeline(失败落 scene)是 Task A8,本模块只
交付校验契约。
"""

import hashlib
import math
from dataclasses import dataclass

from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import (
    CONTROL_BUNDLE_SCHEMA_VERSION,
    DELIVERY_ARCHIVE_ONLY,
    DELIVERY_MODEL_INPUT,
    DELIVERY_QUALITY_ONLY,
    ROLE_APPEARANCE_REF,
    ROLE_DEPTH,
    ROLE_NORMAL,
    ROLE_SEMANTIC,
    ROLE_SILHOUETTE,
    ROLE_STYLE_REF,
    ROLE_WHITEBOX,
    SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS,
    ControlBundle,
    _derive_bundle_hash,
)
from app.domains.rendering.control_maps import RoomGeometry, SpatialModel
from app.domains.rendering.perspective import CameraXY, validate_user_camera_xy
from app.domains.rendering.size_contract import SizeContract
from app.domains.rendering.structure_validation import (
    MAX_COORD_MM,
    validate_spatial_model,
)
from app.integrations.ai_render.capabilities import get_capabilities


@dataclass(frozen=True)
class PreflightResult:
    """一次 preflight 的结论:通过,或携带分组错误码与排障原因的失败。"""

    ok: bool
    failure_code: str | None = None  # input_*/capability_* 分组码(落库/聚合用)
    failure_reason: str | None = None  # 面向排障的人读描述


def _fail(code: str, reason: str) -> PreflightResult:
    return PreflightResult(ok=False, failure_code=code, failure_reason=reason)


def check_structure(
    model: SpatialModel, room_id: str | None, room_type: str
) -> PreflightResult:
    """结构语义校验:无任何有效房间 / 目标房间缺失 / 目标房间几何无效。

    room_id 为 None(未指定目标房间)时只要求模型整体存在有效房间——具体选哪
    间由下游 select_target_room 的确定性回退决定,不在 preflight 重复实现。
    """
    validation = validate_spatial_model(model)
    if not validation.is_usable:
        return _fail(
            error_codes.INPUT_STRUCTURE_EMPTY,
            f"构建后无任何有效房间: total_rooms={validation.total_rooms} "
            f"issues={validation.issues}",
        )
    if room_id is None:
        return PreflightResult(ok=True)
    if room_id in validation.issues:
        return _fail(
            error_codes.INPUT_STRUCTURE_ROOM_INVALID,
            f"目标房间几何无效: room_id={room_id!r} room_type={room_type!r}",
        )
    if room_id not in validation.valid_room_ids:
        return _fail(
            error_codes.INPUT_STRUCTURE_ROOM_MISSING,
            f"目标房间不存在: room_id={room_id!r} room_type={room_type!r}",
        )
    return PreflightResult(ok=True)


def check_camera(camera_xy: CameraXY | None, room: RoomGeometry | None) -> PreflightResult:
    """机位校验:eye/target 四点有限、不越出 MAX_COORD_MM 荒谬坐标界、落在
    目标房间合法区域内,且 eye/target 间距不退化(≥300mm)。

    camera_xy 为 None 时直接失败；新流程不存在系统推导相机。
    几何规则(有限/房间内/最小间距)统一走 ``perspective.validate_user_camera_xy``
    ——与建单冻结闸、SceneSpec Builder 同一事实源，worker 路径与建单路径
    同码同阈值。room 非 None 时房间外机位 → input_camera_invalid。room 为 None(无目标房间
    上下文)时只校验有限性/坐标界/间距。
    """
    if camera_xy is None:
        return _fail(error_codes.INPUT_CAMERA_INVALID, "缺少用户选定机位")
    for label, point in (("eye", camera_xy[0]), ("target", camera_xy[1])):
        x, y = point
        if not (math.isfinite(x) and math.isfinite(y)):
            return _fail(
                error_codes.INPUT_CAMERA_INVALID,
                f"机位坐标非有限: {label}=({x!r}, {y!r})",
            )
        if abs(x) > MAX_COORD_MM or abs(y) > MAX_COORD_MM:
            return _fail(
                error_codes.INPUT_CAMERA_INVALID,
                f"机位坐标越界(|坐标| > {MAX_COORD_MM:g} mm): {label}=({x!r}, {y!r})",
            )
    # 统一机位几何校验(有限性已含,此处重查无害):房间内 + 最小间距
    invalid_reason = validate_user_camera_xy(
        camera_xy, room.polygon if room is not None else None
    )
    if invalid_reason is not None:
        if room is not None:
            invalid_reason = f"{invalid_reason} room_id={room.id!r}"
        return _fail(error_codes.INPUT_CAMERA_INVALID, invalid_reason)
    return PreflightResult(ok=True)


def check_control_bundle(
    bundle: ControlBundle,
    size_contract: SizeContract,
    protocol: str,
    *,
    render_mode: str = "edit",
) -> PreflightResult:
    """控制包校验:model_input 图尺寸契约一致性 + 协议能力矩阵。

    尺寸:各 model_input 图 (width, height) 必须逐像素等于
    ``size_contract.provider_input``。provider_input 已与 requested_output 同
    宽高比(size_contract 的 resize-policy 保证,见 §6.3),故像素相等即蕴含
    宽高比一致(§6.2"控制图尺寸和输出宽高比一致"),无需再单独校宽高比。
    quality_only / archive_only 图不发给模型,不校验尺寸,也不占多图配额。

    能力:协议不在能力矩阵内 → CAPABILITY_PROTOCOL_UNKNOWN;model_input 图数
    超 caps.max_control_images → CAPABILITY_MULTI_IMAGE_UNSUPPORTED;model_input
    图的 role 不在 caps.roles → CAPABILITY_CONTROL_ROLE_UNSUPPORTED。比对按
    真实 role 直接进行、fail-closed:bundle 扩出的新 role(如 instance/
    style_ref)须先在协议 roles 里显式声明,否则被拦,不做隐式类别映射。
    """
    if bundle.schema_version not in SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS:
        return _fail(
            error_codes.INPUT_CONTROL_BUNDLE_INVALID,
            f"控制包版本不受支持: schema_version={bundle.schema_version!r}",
        )

    allowed_deliveries = {
        DELIVERY_MODEL_INPUT,
        DELIVERY_QUALITY_ONLY,
        DELIVERY_ARCHIVE_ONLY,
    }
    invalid_delivery = next(
        (
            asset.delivery
            for asset in bundle.control_maps
            if asset.delivery not in allowed_deliveries
        ),
        None,
    )
    if invalid_delivery is not None:
        return _fail(
            error_codes.INPUT_CONTROL_BUNDLE_INVALID,
            f"控制图 delivery 非法: delivery={invalid_delivery!r}",
        )

    model_inputs = [m for m in bundle.control_maps if m.delivery == DELIVERY_MODEL_INPUT]

    expected_width, expected_height = size_contract.provider_input
    if bundle.output_size != (expected_width, expected_height):
        return _fail(
            error_codes.INPUT_VIEWPORT_MISMATCH,
            "控制包画幅与冻结 provider_input 不一致: "
            f"actual={bundle.output_size} "
            f"expected=({expected_width}, {expected_height})",
        )
    for asset in model_inputs:
        if (asset.width, asset.height) != (expected_width, expected_height):
            return _fail(
                error_codes.INPUT_CONTROL_SIZE_MISMATCH,
                f"控制图尺寸与 provider_input 不符: role={asset.role!r} "
                f"actual=({asset.width}, {asset.height}) "
                f"expected=({expected_width}, {expected_height})",
            )

    capabilities = get_capabilities(protocol)
    if capabilities is None:
        return _fail(
            error_codes.CAPABILITY_PROTOCOL_UNKNOWN,
            f"协议不在能力矩阵内: protocol={protocol!r}",
        )
    # 先数量后 role:超配额时整个 bundle 该协议都消化不了,逐图判 role 无排障价值
    if len(model_inputs) > capabilities.max_control_images:
        return _fail(
            error_codes.CAPABILITY_MULTI_IMAGE_UNSUPPORTED,
            f"控制图数量超出协议上限: protocol={protocol!r} "
            f"model_input_maps={len(model_inputs)} "
            f"max_control_images={capabilities.max_control_images}",
        )
    # 能力矩阵的 roles 词表即 §7.2 真实角色(见 capabilities.py CONTROL_MAP_ROLES),
    # 直接比对、fail-closed:未声明的 role 一律拦下,不做 role→信号类别映射
    for asset in model_inputs:
        if asset.role not in capabilities.roles:
            return _fail(
                error_codes.CAPABILITY_CONTROL_ROLE_UNSUPPORTED,
                f"协议不支持该控制图角色: protocol={protocol!r} role={asset.role!r}",
            )

    roles = [asset.role for asset in model_inputs]
    if bundle.schema_version == CONTROL_BUNDLE_SCHEMA_VERSION:
        # M4-4：appearance_ref 图序固定在 whitebox/semantic[/style_ref] 之后，
        # 数量动态（top-K 主推 + 可选 1 张 contact sheet），按实发个数计入期望配方。
        # M4-7：若出现任一几何控制图，则必须是 depth/normal/silhouette 三张一组，
        # 插在 style_ref 之后、appearance_ref 之前。
        expected_roles = [ROLE_WHITEBOX, ROLE_SEMANTIC]
        if ROLE_STYLE_REF in roles:
            expected_roles.append(ROLE_STYLE_REF)
        if ROLE_STYLE_REF in roles and render_mode != "edit":
            return _fail(
                error_codes.CAPABILITY_STYLE_REFERENCE_REQUIRES_EDIT,
                "三图 style_ref 配方只允许 edit 模式: "
                f"render_mode={render_mode!r}",
            )
        geometry_roles = [ROLE_DEPTH, ROLE_NORMAL, ROLE_SILHOUETTE]
        if any(role in roles for role in geometry_roles):
            expected_roles.extend(geometry_roles)
        appearance_count = sum(1 for r in roles if r == ROLE_APPEARANCE_REF)
        expected_roles.extend([ROLE_APPEARANCE_REF] * appearance_count)
        if roles != expected_roles:
            return _fail(
                error_codes.INPUT_CONTROL_BUNDLE_INVALID,
                "控制图角色或固定顺序不符合版本化配方: "
                f"actual={roles!r} expected={expected_roles!r}",
            )

    for asset in bundle.control_maps:
        actual_hash = hashlib.sha256(asset.png_bytes).hexdigest()
        if actual_hash != asset.content_hash:
            return _fail(
                error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
                f"控制图内容 hash 不一致: role={asset.role!r}",
            )
    actual_bundle_hash = _derive_bundle_hash(
        schema_version=bundle.schema_version,
        scene_spec_hash=bundle.scene_spec_hash,
        camera_hash=bundle.camera_hash,
        layout_hash=bundle.layout_hash,
        output_size=bundle.output_size,
        control_maps=bundle.control_maps,
    )
    if actual_bundle_hash != bundle.bundle_hash:
        return _fail(
            error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
            "控制包 hash 与实际控制图内容不一致",
        )
    return PreflightResult(ok=True)


def run_preflight(
    model: SpatialModel,
    room_id: str | None,
    room_type: str,
    camera_xy: CameraXY | None,
    bundle: ControlBundle,
    size_contract: SizeContract,
    protocol: str,
    *,
    render_mode: str = "edit",
) -> PreflightResult:
    """按 结构 → 相机 → 控制包 顺序执行全部校验,首个失败即返回(短路)。

    顺序即归因优先级:结构是相机与控制图的上游(两者都由房间几何推导),
    结构有错时后两者的报错没有排障价值。相机校验在此收到目标房间几何,
    房间内机位判定与 camera_for_room 同口径(§6.2「相机位于合法区域」)。
    """
    result = check_structure(model, room_id, room_type)
    if not result.ok:
        return result
    room = next((room for room in model.rooms if room.id == room_id), None)
    result = check_camera(camera_xy, room)
    if not result.ok:
        return result
    return check_control_bundle(
        bundle,
        size_contract,
        protocol,
        render_mode=render_mode,
    )
