"""ControlBundle 契约与构建器(阶段 A / Task A4,设计 §7.1「主渲染调用输入契约」)。

为什么需要多图契约:现状 pipeline 只向主模型发**一张**控制图,且 role 硬编码
"lineart"——白模/语义图两种控制信号只能二选一,供应商侧收到的角色标注与真实
内容不符,排障时无法回答"当时到底发了哪几张图、各自是什么"。设计 §7.1 要求
主渲染调用输入统一为**版本化 ControlBundle**:

- 多图同包(§7.2):whitebox(白模几何)与 semantic(语义分区)由同一次 build
  产出,各自带真实 role 与 delivery(model_input 发主模型 / quality_only 仅质检
  / archive_only 留档),后续 Task 可扩展 instance/depth/style_ref;
- 内容可核(§7.1):每张图带 sha256 content_hash,留档资产与发包 payload 可对账;
- 整体可追溯:bundle_hash 由 schema_version + scene_spec/camera/layout 三个输入
  hash + output_size + 各图 (role, content_hash) 经稳定序列化派生——同输入恒同,
  任一输入或任一图变化则变,重放/对账/缓存键都挂在它上面。

同源性如何钉住:whitebox 与 semantic 在 build_control_bundle 内以**同一组参数**
(size_contract.provider_input 尺寸、同一 room_id、同一 camera_xy)各调用一次
渲染器——同源不靠事后比对,靠构造时只有一份参数。camera_xy=None(未选定机位)
时两渲染器内部走同一房间推导的确定性相机(perspective.camera_for_room 固定网格),
结果仍逐字节一致。

边界(YAGNI):本模块只交付契约与构建逻辑——不接对象存储上传、不进 pipeline
(接线是 Task A8)、不生成 instance 图(Task A5)。失败语义:任一控制图构建
失败(目标房间不存在等)→ 抛 ControlMapBuildError,携带
error_codes.INPUT_CONTROL_MAP_FAILED,与 pipeline 现状 control_map_failed 归组一致。
"""

import hashlib
import json
from dataclasses import dataclass

from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import SpatialModel
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.semantic_map import render_room_semantic, render_room_solid
from app.domains.rendering.size_contract import SizeContract

# 契约版本:字段增删、role/delivery 词表或 bundle_hash 派生规则变化时递增,
# 旧任务凭此字段回放解释(与 SizeContract.resize_policy_version 同理)。
CONTROL_BUNDLE_SCHEMA_VERSION = "control-bundle-v1"
CONTROL_RENDERER_VERSION = "control-renderer-v2"

# 控制图角色(设计 §7.2 词表)。本模块只产出前两个;instance/depth/style_ref
# 由后续 Task 扩展,词表先冻结避免各 Task 各写一份。
ROLE_WHITEBOX = "whitebox"  # 白模几何(消隐墙线 + 门黑洞 + 窗描边,+可选家具体块)
ROLE_SEMANTIC = "semantic"  # 语义分区平涂(地/天/墙/门/窗固定配色)
ROLE_INSTANCE = "instance"
ROLE_DEPTH = "depth"
ROLE_STYLE_REF = "style_ref"

# 投递方式(设计 §7.2 词表):model_input 发主模型 | quality_only 仅质检/局部修复
# | archive_only 留档不发。
DELIVERY_MODEL_INPUT = "model_input"
DELIVERY_QUALITY_ONLY = "quality_only"
DELIVERY_ARCHIVE_ONLY = "archive_only"

# 相机/投影默认值,与 pipeline 现状及渲染器签名缺省保持一致(同源的一部分)。
_DEFAULT_CEILING_HEIGHT_M = 2.8
_DEFAULT_FURNITURE_STYLE = "none"


@dataclass(frozen=True)
class ControlMapAsset:
    """单张控制图资产:真实角色 + 投递方式 + 像素载荷与内容哈希。"""

    role: str  # whitebox/semantic/instance/...(§7.2 词表)
    delivery: str  # model_input/quality_only/archive_only(§7.2 词表)
    png_bytes: bytes
    width: int
    height: int
    content_hash: str  # sha256(png_bytes)


@dataclass(frozen=True)
class ControlBundle:
    """一次主渲染调用的全部控制输入(不可变、可哈希、可追溯)。"""

    schema_version: str
    scene_spec_hash: str
    camera_hash: str
    layout_hash: str
    output_size: tuple[int, int]  # == size_contract.provider_input
    control_maps: tuple[ControlMapAsset, ...]
    bundle_hash: str  # 由 schema_version+各输入hash+output_size+各图(role,content_hash) 派生


class ControlMapBuildError(Exception):
    """控制图构建失败(目标房间不存在等)。携带 error_codes 分组码供落库/对账。"""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = error_codes.INPUT_CONTROL_MAP_FAILED,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code


def build_control_bundle(
    spatial_model: SpatialModel,
    room_type: str,
    size_contract: SizeContract,
    room_id: str | None = None,
    camera_xy: CameraXY | None = None,
    furniture_layout: FurnitureLayout | None = None,
    furniture_style: str = _DEFAULT_FURNITURE_STYLE,
    scene_spec_hash: str = "",
    camera_hash: str = "",
    layout_hash: str = "",
) -> ControlBundle:
    """构建 whitebox + semantic 双图 ControlBundle(同源、同尺寸、可追溯)。

    同源性的构造保证:两图在同一份参数(尺寸取 size_contract.provider_input、
    同一 room_id、同一 camera_xy、同一 ceiling_height)下各渲染一次,不存在
    "两图各自推导机位"的缝隙。

    失败语义:任一渲染器返回 None(目标房间不存在/几何无效)→
    ControlMapBuildError(error_code=INPUT_CONTROL_MAP_FAILED),显式失败而非
    带缺图的不完整 bundle 继续裸跑。
    """
    width, height = size_contract.provider_input
    whitebox_png = render_room_solid(
        spatial_model,
        room_type,
        width=width,
        height=height,
        ceiling_height=_DEFAULT_CEILING_HEIGHT_M,
        room_id=room_id,
        furniture_layout=furniture_layout,
        furniture_style=furniture_style,
        camera_xy=camera_xy,
    )
    if whitebox_png is None:
        raise ControlMapBuildError(
            f"whitebox 控制图构建失败: room_id={room_id!r} room_type={room_type!r}"
        )
    semantic_png = render_room_semantic(
        spatial_model,
        room_type,
        width=width,
        height=height,
        ceiling_height=_DEFAULT_CEILING_HEIGHT_M,
        room_id=room_id,
        camera_xy=camera_xy,
        furniture_layout=furniture_layout,
        furniture_style=furniture_style,
    )
    if semantic_png is None:
        raise ControlMapBuildError(
            f"semantic 控制图构建失败: room_id={room_id!r} room_type={room_type!r}"
        )

    control_maps = (
        _make_asset(ROLE_WHITEBOX, whitebox_png, width, height),
        _make_asset(ROLE_SEMANTIC, semantic_png, width, height),
    )
    bundle_hash = _derive_bundle_hash(
        scene_spec_hash=scene_spec_hash,
        camera_hash=camera_hash,
        layout_hash=layout_hash,
        output_size=(width, height),
        control_maps=control_maps,
    )
    return ControlBundle(
        schema_version=CONTROL_BUNDLE_SCHEMA_VERSION,
        scene_spec_hash=scene_spec_hash,
        camera_hash=camera_hash,
        layout_hash=layout_hash,
        output_size=(width, height),
        control_maps=control_maps,
        bundle_hash=bundle_hash,
    )


def _make_asset(role: str, png_bytes: bytes, width: int, height: int) -> ControlMapAsset:
    return ControlMapAsset(
        role=role,
        delivery=DELIVERY_MODEL_INPUT,
        png_bytes=png_bytes,
        width=width,
        height=height,
        content_hash=hashlib.sha256(png_bytes).hexdigest(),
    )


def _derive_bundle_hash(
    *,
    scene_spec_hash: str,
    camera_hash: str,
    layout_hash: str,
    output_size: tuple[int, int],
    control_maps: tuple[ControlMapAsset, ...],
) -> str:
    """稳定序列化 → sha256。

    规范形:schema_version + 三个输入 hash + output_size + 各图 (role, content_hash)
    按 role 排序组成的 JSON(sort_keys + 紧凑分隔符),与控制图产出顺序解耦——
    只要内容集合一致,bundle_hash 一致;任一输入或任一图变化则必变。

    pipeline 降级/裁剪发送子集(如单图协议只发 whitebox)时,用本函数对**实发
    子集**重算 hash 写 attempt.input_hash——留痕口径 = 供应商实际收到的控制输入,
    而非完整构建产物。
    """
    canonical = {
        "schema_version": CONTROL_BUNDLE_SCHEMA_VERSION,
        "scene_spec_hash": scene_spec_hash,
        "camera_hash": camera_hash,
        "layout_hash": layout_hash,
        "output_size": list(output_size),
        "control_maps": [
            {"role": asset.role, "content_hash": asset.content_hash}
            for asset in sorted(control_maps, key=lambda asset: asset.role)
        ],
    }
    serialized = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
