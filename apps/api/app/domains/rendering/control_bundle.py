"""版本化 ControlBundle 契约与构建器。

为什么需要多图契约:现状 pipeline 只向主模型发**一张**控制图,且 role 硬编码
"lineart"——白模/语义图两种控制信号只能二选一,供应商侧收到的角色标注与真实
内容不符,排障时无法回答"当时到底发了哪几张图、各自是什么"。设计 §7.1 要求
主渲染调用输入统一为**版本化 ControlBundle**:

- 多图同包(§7.2):whitebox(白模几何)与 semantic(语义分区)由同一次 build
  产出,各自带真实 role 与 delivery(model_input 发主模型 / quality_only 仅质检
  / archive_only 留档)。v2 固定可审核 style_ref 为第三张 model_input，
  instance 只作 quality_only；
- 内容可核(§7.1):每张图带 sha256 content_hash,留档资产与发包 payload 可对账;
- 整体可追溯:bundle_hash 由 schema_version + scene_spec/camera/layout 三个输入
  hash + output_size + 各图 (role, content_hash) 经稳定序列化派生——同输入恒同,
  任一输入或任一图变化则变,重放/对账/缓存键都挂在它上面。

同源性如何钉住:whitebox 与 semantic 在 build_control_bundle 内以**同一组参数**
(size_contract.provider_input 尺寸、同一 room_id、同一完整用户相机)各调用一次
渲染器——同源不靠事后比对,靠构造时只有一份参数；缺少任一相机字段直接失败。

风格源图从 SceneSpec 冻结快照指向的私有对象读取，构建时验证字节数、内容 hash
和像素尺寸，再按冻结配方确定性适配到供应商输入画幅。失败语义:任一控制图构建
或风格图校验失败 → 抛 ControlMapBuildError,携带
error_codes.INPUT_CONTROL_MAP_FAILED,与 pipeline 现状 control_map_failed 归组一致。
"""

import hashlib
import io
import json
from dataclasses import dataclass
from typing import Protocol

from PIL import Image, ImageFilter, ImageOps

from app.core.storage import Storage
from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import SpatialModel
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.instance_map import render_instance_map
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.semantic_map import (
    SEMANTIC_PALETTE_VERSION,
    SUPPORTED_SEMANTIC_PALETTE_VERSIONS,
    render_room_semantic,
    render_room_solid,
)
from app.domains.rendering.size_contract import SizeContract

# 契约版本:字段增删、role/delivery 词表或 bundle_hash 派生规则变化时递增,
# 旧任务凭此字段回放解释(与 SizeContract.resize_policy_version 同理)。
CONTROL_BUNDLE_SCHEMA_V1 = "control-bundle-v1"
CONTROL_BUNDLE_SCHEMA_VERSION = "control-bundle-v2"
SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS = frozenset(
    {CONTROL_BUNDLE_SCHEMA_V1, CONTROL_BUNDLE_SCHEMA_VERSION}
)
CONTROL_RENDERER_VERSION = "control-renderer-v5"
SUPPORTED_CONTROL_RENDERER_VERSIONS = frozenset({CONTROL_RENDERER_VERSION})
STYLE_REFERENCE_RECIPE_VERSION = "style-reference-recipe-v2"

# 控制图角色(设计 §7.2 词表)。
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
    parameters: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class StyleReferenceInput:
    png_bytes: bytes
    content_hash: str
    width: int
    height: int
    object_path: str


class StyleReferenceSnapshot(Protocol):
    object_path: str
    content_hash: str
    width: int
    height: int
    byte_size: int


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


def bundle_for_delivery(
    bundle: ControlBundle,
    delivery: str = DELIVERY_MODEL_INPUT,
) -> ControlBundle:
    """按投递语义裁剪控制包，并以相同版本规则重算可对账哈希。"""

    control_maps = tuple(
        asset for asset in bundle.control_maps if asset.delivery == delivery
    )
    return ControlBundle(
        schema_version=bundle.schema_version,
        scene_spec_hash=bundle.scene_spec_hash,
        camera_hash=bundle.camera_hash,
        layout_hash=bundle.layout_hash,
        output_size=bundle.output_size,
        control_maps=control_maps,
        bundle_hash=_derive_bundle_hash(
            schema_version=bundle.schema_version,
            scene_spec_hash=bundle.scene_spec_hash,
            camera_hash=bundle.camera_hash,
            layout_hash=bundle.layout_hash,
            output_size=bundle.output_size,
            control_maps=control_maps,
        ),
    )


def load_style_reference_input(
    snapshot: StyleReferenceSnapshot | None,
    storage: Storage | None,
) -> StyleReferenceInput | None:
    if snapshot is None:
        return None
    if storage is None:
        raise ControlMapBuildError(
            "冻结 style_ref 存在但对象存储不可用",
            error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
        )
    object_path = str(snapshot.object_path)
    try:
        download = storage.open_object(object_path)
    except Exception as exc:
        raise ControlMapBuildError(
            "冻结 style_ref 对象不可读",
            error_code=error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE,
        ) from exc
    body = download.body
    try:
        data = body.read() if hasattr(body, "read") else bytes(body)
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()
    expected_size = int(snapshot.byte_size)
    if len(data) != expected_size:
        raise ControlMapBuildError(
            "style_ref 对象字节数与冻结快照不一致",
            error_code=error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
        )
    return StyleReferenceInput(
        png_bytes=data,
        content_hash=str(snapshot.content_hash),
        width=int(snapshot.width),
        height=int(snapshot.height),
        object_path=object_path,
    )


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
    schema_version: str = CONTROL_BUNDLE_SCHEMA_VERSION,
    style_reference: StyleReferenceInput | None = None,
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    control_renderer_version: str = CONTROL_RENDERER_VERSION,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
) -> ControlBundle:
    """按冻结 schema 构建可回放 ControlBundle。

    v1 只含 whitebox + semantic；v2 可含第三张 style_ref:model_input，并在
    有冻结家具布局时加入 instance:quality_only。whitebox/semantic/instance
    在同一份参数(尺寸取 size_contract.provider_input、
    同一 room_id、同一 camera_xy、同一 ceiling_height)下各渲染一次,不存在
    "各图各自推导机位"的缝隙。

    失败语义:任一渲染器返回 None(目标房间不存在/几何无效)→
    ControlMapBuildError(error_code=INPUT_CONTROL_MAP_FAILED),显式失败而非
    带缺图的不完整 bundle 继续裸跑。
    """
    if schema_version not in SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS:
        raise ControlMapBuildError(
            f"不支持的 ControlBundle schema: {schema_version}"
        )
    if semantic_palette_version not in SUPPORTED_SEMANTIC_PALETTE_VERSIONS:
        raise ControlMapBuildError(
            f"不支持的 semantic palette: {semantic_palette_version}"
        )
    if control_renderer_version not in SUPPORTED_CONTROL_RENDERER_VERSIONS:
        raise ControlMapBuildError(
            f"不支持的 control renderer: {control_renderer_version}"
        )
    if (
        camera_xy is None
        or camera_eye_height_m is None
        or camera_target_height_m is None
        or camera_fov_horizontal_deg is None
    ):
        raise ControlMapBuildError("控制图缺少冻结的完整用户相机")
    width, height = size_contract.provider_input
    # 单跳主渲染不能把实体代理盒当作待精修底图：真实链路没有保证执行第二次
    # “盒子→家具”重绘，filled_v3 同时出现在 whitebox/semantic 时会被模型忠实
    # 保留为彩色方块。V5 配方让 whitebox 只表达建筑结构，家具仅在 semantic 中
    # 以类别着色的平面轮廓表达。
    whitebox_furniture_style = (
        "none" if furniture_style == "semantic_footprint_v1" else furniture_style
    )
    whitebox_png = render_room_solid(
        spatial_model,
        room_type,
        width=width,
        height=height,
        ceiling_height=_DEFAULT_CEILING_HEIGHT_M,
        room_id=room_id,
        furniture_layout=furniture_layout,
        furniture_style=whitebox_furniture_style,
        camera_xy=camera_xy,
        camera_eye_height_m=camera_eye_height_m,
        camera_target_height_m=camera_target_height_m,
        camera_fov_horizontal_deg=camera_fov_horizontal_deg,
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
        semantic_palette_version=semantic_palette_version,
        camera_eye_height_m=camera_eye_height_m,
        camera_target_height_m=camera_target_height_m,
        camera_fov_horizontal_deg=camera_fov_horizontal_deg,
    )
    if semantic_png is None:
        raise ControlMapBuildError(
            f"semantic 控制图构建失败: room_id={room_id!r} room_type={room_type!r}"
        )

    assets: list[ControlMapAsset] = [
        _make_asset(ROLE_WHITEBOX, whitebox_png, width, height),
        _make_asset(ROLE_SEMANTIC, semantic_png, width, height),
    ]
    if schema_version == CONTROL_BUNDLE_SCHEMA_VERSION:
        if style_reference is not None:
            assets.append(
                _make_style_reference_asset(
                    style_reference,
                    width=width,
                    height=height,
                )
            )
        if furniture_layout is not None:
            instance = render_instance_map(
                spatial_model,
                room_type,
                furniture_layout,
                width,
                height,
                room_id=room_id,
                camera_xy=camera_xy,
                camera_eye_height_m=camera_eye_height_m,
                camera_target_height_m=camera_target_height_m,
                camera_fov_horizontal_deg=camera_fov_horizontal_deg,
            )
            if instance is None:
                raise ControlMapBuildError(
                    "instance 质量图构建失败: "
                    f"room_id={room_id!r} room_type={room_type!r}"
                )
            assets.append(
                _make_asset(
                    ROLE_INSTANCE,
                    instance.png_bytes,
                    width,
                    height,
                    delivery=DELIVERY_QUALITY_ONLY,
                )
            )
    control_maps = tuple(assets)
    bundle_hash = _derive_bundle_hash(
        schema_version=schema_version,
        scene_spec_hash=scene_spec_hash,
        camera_hash=camera_hash,
        layout_hash=layout_hash,
        output_size=(width, height),
        control_maps=control_maps,
    )
    return ControlBundle(
        schema_version=schema_version,
        scene_spec_hash=scene_spec_hash,
        camera_hash=camera_hash,
        layout_hash=layout_hash,
        output_size=(width, height),
        control_maps=control_maps,
        bundle_hash=bundle_hash,
    )


def _make_asset(
    role: str,
    png_bytes: bytes,
    width: int,
    height: int,
    *,
    delivery: str = DELIVERY_MODEL_INPUT,
    parameters: tuple[tuple[str, str], ...] = (),
) -> ControlMapAsset:
    return ControlMapAsset(
        role=role,
        delivery=delivery,
        png_bytes=png_bytes,
        width=width,
        height=height,
        content_hash=hashlib.sha256(png_bytes).hexdigest(),
        parameters=parameters,
    )


def _make_style_reference_asset(
    source: StyleReferenceInput,
    *,
    width: int,
    height: int,
) -> ControlMapAsset:
    if hashlib.sha256(source.png_bytes).hexdigest() != source.content_hash:
        raise ControlMapBuildError(
            "style_ref 内容 hash 与冻结快照不一致",
            error_code=error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
        )
    try:
        with Image.open(io.BytesIO(source.png_bytes)) as image:
            image.load()
            if image.size != (source.width, source.height):
                raise ControlMapBuildError("style_ref 图片尺寸与冻结快照不一致")
            oriented = ImageOps.exif_transpose(image).convert("RGB")
            background = ImageOps.fit(
                oriented,
                (width, height),
                method=Image.Resampling.LANCZOS,
            )
            background = background.filter(
                ImageFilter.GaussianBlur(radius=max(width, height) / 32)
            )
            foreground = ImageOps.contain(
                oriented,
                (width, height),
                method=Image.Resampling.LANCZOS,
            )
            normalized = background
            normalized.paste(
                foreground,
                (
                    (width - foreground.width) // 2,
                    (height - foreground.height) // 2,
                ),
            )
    except OSError as exc:
        raise ControlMapBuildError("style_ref 图片无法解码") from exc
    output = io.BytesIO()
    normalized.save(output, format="PNG", optimize=True)
    return _make_asset(
        ROLE_STYLE_REF,
        output.getvalue(),
        width,
        height,
        parameters=(
            ("source_content_hash", source.content_hash),
            ("source_object_path", source.object_path),
            ("transform", "style-ref-contain-blur-v2"),
        ),
    )


def _derive_bundle_hash(
    *,
    schema_version: str = CONTROL_BUNDLE_SCHEMA_VERSION,
    scene_spec_hash: str,
    camera_hash: str,
    layout_hash: str,
    output_size: tuple[int, int],
    control_maps: tuple[ControlMapAsset, ...],
) -> str:
    """稳定序列化 → sha256。

    v1 保留按 role 排序的历史规范形；v2 把控制图顺序、delivery、尺寸和实际
    变换参数纳入 JSON 规范形。任一输入、顺序或图像内容变化则 hash 必变。

    pipeline 降级/裁剪发送子集(如单图协议只发 whitebox)时,用本函数对**实发
    子集**重算 hash 写 attempt.input_hash——留痕口径 = 供应商实际收到的控制输入,
    而非完整构建产物。
    """
    if schema_version == CONTROL_BUNDLE_SCHEMA_V1:
        canonical = {
            "schema_version": schema_version,
            "scene_spec_hash": scene_spec_hash,
            "camera_hash": camera_hash,
            "layout_hash": layout_hash,
            "output_size": list(output_size),
            "control_maps": [
                {"role": asset.role, "content_hash": asset.content_hash}
                for asset in sorted(control_maps, key=lambda asset: asset.role)
            ],
        }
    else:
        canonical = {
            "schema_version": schema_version,
            "scene_spec_hash": scene_spec_hash,
            "camera_hash": camera_hash,
            "layout_hash": layout_hash,
            "output_size": list(output_size),
            "control_maps": [
                {
                    "order": index,
                    "role": asset.role,
                    "delivery": asset.delivery,
                    "content_hash": asset.content_hash,
                    "width": asset.width,
                    "height": asset.height,
                    "parameters": [list(item) for item in asset.parameters],
                }
                for index, asset in enumerate(control_maps)
            ],
        }
    serialized = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
