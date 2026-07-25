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
- 相机:与 ``structure_validation.MAX_COORD_MM`` 同语义的有限性 + 坐标界校验;
- 控制包:``ControlBundle`` 各 model_input 图与 ``SizeContract`` 的一致性;
- 能力:``ai_render.capabilities.get_capabilities`` 协议能力矩阵。

边界(YAGNI):纯函数、不读库、不调模型、不触对象存储;不做 Q3/语义判断,
不做布局碰撞详细检测。接线进 pipeline(失败落 scene)是 Task A8,本模块只
交付校验契约。
"""

import math
from dataclasses import dataclass

from app.domains.rendering import error_codes
from app.domains.rendering.control_bundle import DELIVERY_MODEL_INPUT, ControlBundle
from app.domains.rendering.control_maps import RoomGeometry, SpatialModel
from app.domains.rendering.perspective import CameraXY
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
    """机位校验:eye/target 四点有限且不越出 MAX_COORD_MM 荒谬坐标界。

    camera_xy 为 None(未选定机位,或调用方已按渲染画布推导的确定性相机——
    几何合法性由 camera_for_room 统一校验并回退)时不拦。room 参数为后续
    "机位须在房内"等几何校验预留,首版不做(与 parse_camera_params 的职责
    切分一致:几何合法性由 camera_for_room 统一校验并回退)。
    """
    del room  # 首版不做机位-房间几何关系校验
    if camera_xy is None:
        return PreflightResult(ok=True)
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
    return PreflightResult(ok=True)


def check_control_bundle(
    bundle: ControlBundle, size_contract: SizeContract, protocol: str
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
    真实 role 直接进行、fail-closed:bundle 扩出的新 role(如 depth/instance/
    style_ref)须先在协议 roles 里显式声明,否则被拦,不做隐式类别映射。
    """
    model_inputs = [m for m in bundle.control_maps if m.delivery == DELIVERY_MODEL_INPUT]

    expected_width, expected_height = size_contract.provider_input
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
    return PreflightResult(ok=True)


def run_preflight(
    model: SpatialModel,
    room_id: str | None,
    room_type: str,
    camera_xy: CameraXY | None,
    bundle: ControlBundle,
    size_contract: SizeContract,
    protocol: str,
) -> PreflightResult:
    """按 结构 → 相机 → 控制包 顺序执行全部校验,首个失败即返回(短路)。

    顺序即归因优先级:结构是相机与控制图的上游(两者都由房间几何推导),
    结构有错时后两者的报错没有排障价值。
    """
    result = check_structure(model, room_id, room_type)
    if not result.ok:
        return result
    room = next((room for room in model.rooms if room.id == room_id), None)
    result = check_camera(camera_xy, room)
    if not result.ok:
        return result
    return check_control_bundle(bundle, size_contract, protocol)
