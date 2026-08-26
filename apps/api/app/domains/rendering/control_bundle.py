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
import math
from dataclasses import dataclass
from typing import Protocol

from PIL import Image, ImageFilter, ImageOps

from app.core.storage import Storage
from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import SpatialModel
from app.domains.rendering.furniture_layout import FurnitureLayout
from app.domains.rendering.glb_rasterizer import GeometryControlMaps
from app.domains.rendering.instance_map import render_instance_map
from app.domains.rendering.perspective import CameraXY
from app.domains.rendering.semantic_map import (
    SEMANTIC_PALETTE_VERSION,
    render_room_semantic,
    render_room_solid,
)
from app.domains.rendering.size_contract import SizeContract

# 契约版本:字段增删、role/delivery 词表或 bundle_hash 派生规则变化时递增。
# v3(M4-4 修复):ControlMapAsset 引入必填 map_id 作为 bundle 内唯一键,role 从
# "唯一键"变为"可重复语义"(appearance_ref 多图);map_id 进入 bundle_hash 规范化输入、
# 存储路径、provenance、Q0 对账。身份契约根本变化,递增版本。
CONTROL_BUNDLE_SCHEMA_VERSION = "control-bundle-v3"
SUPPORTED_CONTROL_BUNDLE_SCHEMA_VERSIONS = frozenset(
    {CONTROL_BUNDLE_SCHEMA_VERSION}
)
# v5：semantic 家具层走 2D footprint，不消费 ai_control / appearance_ref。
# v6(M4-3 / 阶段 B1)：家具层改为 ai_control 真几何实体填充 + appearance_ref 投递。
# v7(M4-7 / 阶段 B2)：v6 + depth/normal/silhouette 几何控制图；默认仍冻 v6。
# M4-5 在线闸：微信实测通过后新任务默认冻结 v6；Settings.control_renderer_v6_enabled=false
# 可回退冻结 v5。v7 须 v6 同时打开才会冻结。运行时同时支持 v5/v6/v7，按冻结版本选择配方。
CONTROL_RENDERER_VERSION_V5 = "control-renderer-v5"
CONTROL_RENDERER_VERSION_V6 = "control-renderer-v6"
CONTROL_RENDERER_VERSION_V7 = "control-renderer-v7"
CONTROL_RENDERER_VERSION = CONTROL_RENDERER_VERSION_V5
SUPPORTED_CONTROL_RENDERER_VERSIONS = frozenset(
    {
        CONTROL_RENDERER_VERSION_V5,
        CONTROL_RENDERER_VERSION_V6,
        CONTROL_RENDERER_VERSION_V7,
    }
)


def uses_ai_control_renderer(version: str) -> bool:
    """冻结版本是否消费 ai_control / appearance_ref（v6/v7 在线链）。"""
    return version in {CONTROL_RENDERER_VERSION_V6, CONTROL_RENDERER_VERSION_V7}


def uses_geometry_control_maps(version: str) -> bool:
    """冻结版本是否装配 depth/normal/silhouette（仅 v7）。"""
    return version == CONTROL_RENDERER_VERSION_V7


def freeze_control_renderer_version() -> str:
    """新任务冻结用的 control_renderer_version（发布选择器，默认 v7）。"""
    from app.core.config import get_settings

    if not get_settings().control_renderer_v6_enabled:
        return CONTROL_RENDERER_VERSION_V5
    if get_settings().control_renderer_v7_enabled:
        return CONTROL_RENDERER_VERSION_V7
    return CONTROL_RENDERER_VERSION_V6


STYLE_REFERENCE_RECIPE_VERSION = "style-reference-recipe-v2"
# appearance_ref 投递 recipe（M4-4/D3）：主推逐张归一 + 次要 contact sheet 固定网格拼版。
# 版本入 ControlMapAsset.parameters → bundle_hash；拼版/归一/webp→PNG 规则变更时递增。
APPEARANCE_REF_RECIPE_VERSION = "appearance-ref-recipe-v1"
# 主推家具直投上限：v6 别名 K=3（基础 3 张 + 主推 3 + sheet 1 = 7/9）；
# v7 几何三图入槽后改为 K=2（基础 3 + 几何 3 + 主推 2 + sheet 1 = 9）。
APPEARANCE_REF_TOP_K = 3


def appearance_ref_top_k(version: str) -> int:
    """按冻结 renderer 版本取 appearance_ref 主推条数。"""
    return 2 if version == CONTROL_RENDERER_VERSION_V7 else 3


# ali_multimodal max_control_images=9（与 capabilities 同源，槽位防护 fail-closed 用）
_MAX_CONTROL_IMAGES = 9


def appearance_primary_map_id(slot_id: str) -> str:
    """主推 appearance_ref 的 map_id（与 ControlMapAsset.map_id 同源，builder/pipeline 共用）。"""
    return f"appearance_ref:primary:{slot_id}"


def appearance_sheet_map_id(slot_ids: list[str]) -> str:
    """contact sheet 的 map_id：slot_ids 排序摘要，确定性（builder/pipeline 共用）。"""
    digest = hashlib.sha256(",".join(sorted(slot_ids)).encode("utf-8")).hexdigest()[:12]
    return f"appearance_ref:sheet:{digest}"

# 控制图角色(设计 §7.2 词表)。
ROLE_WHITEBOX = "whitebox"  # 白模几何(消隐墙线 + 门黑洞 + 窗描边)
ROLE_SEMANTIC = "semantic"  # 语义分区平涂(地/天/墙/门/窗固定配色)
ROLE_INSTANCE = "instance"
ROLE_DEPTH = "depth"
ROLE_NORMAL = "normal"
ROLE_SILHOUETTE = "silhouette"
ROLE_STYLE_REF = "style_ref"
ROLE_APPEARANCE_REF = "appearance_ref"  # 家具级外观参考（M4-4/D3：主推直投 + 次要 contact sheet）

# 投递方式(设计 §7.2 词表):model_input 发主模型 | quality_only 仅质检/局部修复
# | archive_only 留档不发。
DELIVERY_MODEL_INPUT = "model_input"
DELIVERY_QUALITY_ONLY = "quality_only"
DELIVERY_ARCHIVE_ONLY = "archive_only"

# 相机/投影默认值,与 pipeline 现状及渲染器签名缺省保持一致(同源的一部分)。
_DEFAULT_CEILING_HEIGHT_M = 2.8
_CURRENT_FURNITURE_STYLE = "semantic_footprint_v1"


@dataclass(frozen=True)
class ControlMapAsset:
    """单张控制图资产:唯一标识 + 语义角色 + 投递方式 + 像素载荷与内容哈希。

    map_id 是 bundle 内唯一键（v3，M4-4 修复）：appearance_ref 会有多张同 role
    （主推逐张 + contact sheet），role 仅作供应商语义角色、可重复；存储路径、
    provenance、Q0 对账一律以 map_id 为唯一键，不再按 role 反查/构字典。
    """

    map_id: str  # bundle 内唯一键（如 appearance_ref:primary:<slot>）
    role: str  # whitebox/semantic/instance/appearance_ref...(§7.2 词表，可重复)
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


@dataclass(frozen=True)
class AppearanceRefInput:
    """单件家具的 appearance_ref 输入（M4-4/D3），冻结 content_hash/object_path 钉定。

    png_bytes 为派生 webp 原始字节；归一（EXIF 转正 + fit + PNG）在装配时进行。
    furniture_name/slot_id 供 prompt 显式点名与 contact sheet 标签。
    """

    png_bytes: bytes
    content_hash: str
    width: int
    height: int
    object_path: str
    slot_id: str
    furniture_name: str


def build_appearance_contact_sheet(
    refs: tuple[AppearanceRefInput, ...],
    *,
    width: int,
    height: int,
) -> bytes | None:
    """把次要家具的 appearance_ref 确定性拼成一张 contact sheet（PNG 字节）。

    确定性要求（进 bundle_hash 口径）：
    - 单元格按 slot_id 字典序排序；
    - 固定网格：列数 = ceil(sqrt(n))，行数 = ceil(n/cols)（n≤0 返回 None）；
    - 每格 ImageOps.contain 归一到单元格尺寸，居中贴到白底；
    - 无字体渲染（纯图），避免字体栅格差异导致 hash 漂移。
    """
    if not refs:
        return None
    ordered = sorted(refs, key=lambda r: r.slot_id)
    n = len(ordered)
    cols = max(1, math.ceil(math.sqrt(n)))
    rows = max(1, math.ceil(n / cols))
    cell_w = max(1, width // cols)
    cell_h = max(1, height // rows)
    sheet = Image.new("RGB", (width, height), (255, 255, 255))
    for index, ref in enumerate(ordered):
        try:
            with Image.open(io.BytesIO(ref.png_bytes)) as image:
                image.load()
                oriented = ImageOps.exif_transpose(image).convert("RGB")
                cell = ImageOps.contain(
                    oriented, (cell_w, cell_h), method=Image.Resampling.LANCZOS
                )
        except OSError as exc:
            raise ControlMapBuildError(
                f"appearance_ref 图片无法解码: slot_id={ref.slot_id!r}"
            ) from exc
        col = index % cols
        row = index // cols
        x = col * cell_w + (cell_w - cell.width) // 2
        y = row * cell_h + (cell_h - cell.height) // 2
        sheet.paste(cell, (x, y))
    output = io.BytesIO()
    sheet.save(output, format="PNG", optimize=True)
    return output.getvalue()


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
    furniture_style: str = _CURRENT_FURNITURE_STYLE,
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
    furniture_meshes: dict[str, object] | None = None,
    appearance_primary: tuple[AppearanceRefInput, ...] = (),
    appearance_sheet_refs: tuple[AppearanceRefInput, ...] = (),
    real_geometry_slot_ids: tuple[str, ...] = (),
    footprint_slot_ids: tuple[str, ...] = (),
    geometry_maps: GeometryControlMaps | None = None,
    geometry_control_recipe_version: str | None = None,
) -> ControlBundle:
    """按冻结 schema 构建可回放 ControlBundle。

    当前契约可含第三张 style_ref:model_input，并在有冻结家具布局时加入
    instance:quality_only。v7 在 appearance_ref 之前装配 depth/normal/silhouette
    三张 model_input（由调用方传入 geometry_maps；缺图 fail-closed）。
    whitebox/semantic/instance 在同一份参数(尺寸取 size_contract.provider_input、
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
    if semantic_palette_version != SEMANTIC_PALETTE_VERSION:
        raise ControlMapBuildError(
            f"不支持的 semantic palette: {semantic_palette_version}"
        )
    if control_renderer_version not in SUPPORTED_CONTROL_RENDERER_VERSIONS:
        raise ControlMapBuildError(
            f"不支持的 control renderer: {control_renderer_version}"
        )
    if not uses_ai_control_renderer(control_renderer_version):
        # v5：忽略真几何网格与 appearance_ref，semantic 回退全部 footprint。
        furniture_meshes = None
        appearance_primary = ()
        appearance_sheet_refs = ()
        real_geometry_slot_ids = ()
        if furniture_layout is not None:
            footprint_slot_ids = tuple(
                sorted(item.slot_id for item in furniture_layout.items)
            )
    if furniture_style != _CURRENT_FURNITURE_STYLE:
        raise ControlMapBuildError(
            f"不支持的 furniture control style: {furniture_style}"
        )
    if (
        camera_xy is None
        or camera_eye_height_m is None
        or camera_target_height_m is None
        or camera_fov_horizontal_deg is None
    ):
        raise ControlMapBuildError("控制图缺少冻结的完整用户相机")
    width, height = size_contract.provider_input
    # 当前单跳配方让 whitebox 只表达建筑结构，家具仅在 semantic 中以类别着色的
    # 平面轮廓表达，避免代理盒被模型照抄为成品家具。
    whitebox_png = render_room_solid(
        spatial_model,
        room_type,
        width=width,
        height=height,
        ceiling_height=_DEFAULT_CEILING_HEIGHT_M,
        room_id=room_id,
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
        furniture_meshes=furniture_meshes,
    )
    if semantic_png is None:
        raise ControlMapBuildError(
            f"semantic 控制图构建失败: room_id={room_id!r} room_type={room_type!r}"
        )

    assets: list[ControlMapAsset] = [
        _make_asset("whitebox", ROLE_WHITEBOX, whitebox_png, width, height),
        _make_asset(
            "semantic",
            ROLE_SEMANTIC,
            semantic_png,
            width,
            height,
            parameters=(
                # M4-5/D4：逐实例来源留痕——真几何 vs footprint（spec §10 红线可区分）。
                ("real_geometry_slot_ids", ",".join(sorted(real_geometry_slot_ids))),
                ("footprint_slot_ids", ",".join(sorted(footprint_slot_ids))),
            ),
        ),
    ]
    if style_reference is not None:
        assets.append(
            _make_style_reference_asset(
                style_reference,
                width=width,
                height=height,
            )
        )
    appearance_bbox_by_slot: dict[str, tuple[int, int, int, int] | None] = {}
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
        appearance_bbox_by_slot = {
            record.slot_id: record.bbox for record in instance.instances
        }
        assets.append(
            _make_asset(
                "instance",
                ROLE_INSTANCE,
                instance.png_bytes,
                width,
                height,
                delivery=DELIVERY_QUALITY_ONLY,
            )
        )

    # M4-7：v7 装配 depth/normal/silhouette，插在 appearance_ref 之前。
    # v5/v6 忽略传入的 geometry_maps，不得发出这三张 role。
    if uses_geometry_control_maps(control_renderer_version):
        if geometry_maps is None:
            raise ControlMapBuildError(
                "v7 缺少 geometry_maps，不得发出缺几何控制图的 bundle"
            )
        if geometry_control_recipe_version is None:
            raise ControlMapBuildError(
                "v7 缺少冻结 geometry_control_recipe_version，不得回退运行时配方"
            )
        if geometry_maps.recipe_version != geometry_control_recipe_version:
            raise ControlMapBuildError(
                "geometry_maps.recipe_version 与冻结 geometry_control_recipe_version 不一致"
            )
        geometry_parameters = (
            ("recipe_version", geometry_control_recipe_version),
        )
        assets.append(
            _make_asset(
                "depth",
                ROLE_DEPTH,
                geometry_maps.depth_png,
                width,
                height,
                parameters=geometry_parameters,
            )
        )
        assets.append(
            _make_asset(
                "normal",
                ROLE_NORMAL,
                geometry_maps.normal_png,
                width,
                height,
                parameters=geometry_parameters,
            )
        )
        assets.append(
            _make_asset(
                "silhouette",
                ROLE_SILHOUETTE,
                geometry_maps.silhouette_png,
                width,
                height,
                parameters=geometry_parameters,
            )
        )

    # M4-4/D3：appearance_ref 混合投递——主推逐张直投 + 次要 contact sheet。
    # 图序固定在 whitebox/semantic/style_ref 之后，供 prompt 按图序显式点名（A1）。
    for ref in appearance_primary:
        bbox = (
            appearance_bbox_by_slot.get(ref.slot_id)
            if uses_geometry_control_maps(control_renderer_version)
            else None
        )
        assets.append(
            _make_appearance_ref_asset(
                ref,
                width=width,
                height=height,
                bbox=bbox,
            )
        )
    if appearance_sheet_refs:
        sheet_png = build_appearance_contact_sheet(
            appearance_sheet_refs, width=width, height=height
        )
        if sheet_png is not None:
            sheet_slot_ids = sorted(r.slot_id for r in appearance_sheet_refs)
            assets.append(
                _make_asset(
                    appearance_sheet_map_id(sheet_slot_ids),
                    ROLE_APPEARANCE_REF,
                    sheet_png,
                    width,
                    height,
                    parameters=(
                        ("recipe", APPEARANCE_REF_RECIPE_VERSION),
                        ("delivery_kind", "contact_sheet"),
                        ("slot_ids", ",".join(sheet_slot_ids)),
                        (
                            "source_content_hashes",
                            ",".join(
                                r.content_hash
                                for r in sorted(
                                    appearance_sheet_refs, key=lambda x: x.slot_id
                                )
                            ),
                        ),
                    ),
                )
            )

    # map_id 唯一性防护（fail-closed）：v3 起 map_id 为 bundle 内唯一键，
    # 重复会让存储路径/provenance/Q0 无法区分同 role 多图。
    map_ids = [a.map_id for a in assets]
    if len(map_ids) != len(set(map_ids)):
        raise ControlMapBuildError("ControlBundle map_id 重复")

    # 槽位防护（fail-closed）：model_input 图数不得超 max_control_images。
    model_input_count = sum(1 for a in assets if a.delivery == DELIVERY_MODEL_INPUT)
    if model_input_count > _MAX_CONTROL_IMAGES:
        raise ControlMapBuildError(
            f"model_input 控制图超预算: {model_input_count} > {_MAX_CONTROL_IMAGES}"
            "（appearance_ref 主推/sheet 需收敛）"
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
    map_id: str,
    role: str,
    png_bytes: bytes,
    width: int,
    height: int,
    *,
    delivery: str = DELIVERY_MODEL_INPUT,
    parameters: tuple[tuple[str, str], ...] = (),
) -> ControlMapAsset:
    return ControlMapAsset(
        map_id=map_id,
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
        "style_ref",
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


def _clamp_screen_bbox(
    bbox: tuple[int, int, int, int] | None,
    *,
    width: int,
    height: int,
) -> tuple[int, int, int, int] | None:
    """屏幕轴对齐 bbox 夹紧到画幅（含端点）。无可见像素或退化则省略。"""
    if bbox is None or width <= 0 or height <= 0:
        return None
    x1, y1, x2, y2 = (int(value) for value in bbox)
    x1 = max(0, min(width - 1, x1))
    y1 = max(0, min(height - 1, y1))
    x2 = max(0, min(width - 1, x2))
    y2 = max(0, min(height - 1, y2))
    if x2 < x1 or y2 < y1:
        return None
    return (x1, y1, x2, y2)


def _make_appearance_ref_asset(
    source: AppearanceRefInput,
    *,
    width: int,
    height: int,
    bbox: tuple[int, int, int, int] | None = None,
) -> ControlMapAsset:
    """主推家具 appearance_ref 逐张直投：归一（EXIF 转正 + contain 居中白底 + PNG）。

    与 style_ref 不同：不加模糊背景——外观约束需保留颜色/材质/造型细节（G5 商品保真）。
    """
    if hashlib.sha256(source.png_bytes).hexdigest() != source.content_hash:
        raise ControlMapBuildError(
            f"appearance_ref 内容 hash 与冻结快照不一致: slot_id={source.slot_id!r}",
            error_code=error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH,
        )
    try:
        with Image.open(io.BytesIO(source.png_bytes)) as image:
            image.load()
            oriented = ImageOps.exif_transpose(image).convert("RGB")
            contained = ImageOps.contain(
                oriented, (width, height), method=Image.Resampling.LANCZOS
            )
            normalized = Image.new("RGB", (width, height), (255, 255, 255))
            normalized.paste(
                contained,
                ((width - contained.width) // 2, (height - contained.height) // 2),
            )
    except OSError as exc:
        raise ControlMapBuildError(
            f"appearance_ref 图片无法解码: slot_id={source.slot_id!r}"
        ) from exc
    output = io.BytesIO()
    normalized.save(output, format="PNG", optimize=True)
    parameters: list[tuple[str, str]] = [
        ("slot_id", source.slot_id),
        ("furniture_name", source.furniture_name),
        ("source_content_hash", source.content_hash),
        ("source_object_path", source.object_path),
        ("recipe", APPEARANCE_REF_RECIPE_VERSION),
        ("delivery_kind", "primary"),
    ]
    clamped = _clamp_screen_bbox(bbox, width=width, height=height)
    if clamped is not None:
        x1, y1, x2, y2 = clamped
        parameters.extend(
            (
                ("bbox_x1", str(x1)),
                ("bbox_y1", str(y1)),
                ("bbox_x2", str(x2)),
                ("bbox_y2", str(y2)),
            )
        )
    return _make_asset(
        appearance_primary_map_id(source.slot_id),
        ROLE_APPEARANCE_REF,
        output.getvalue(),
        width,
        height,
        parameters=tuple(parameters),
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

    控制图顺序、delivery、尺寸和实际变换参数均进入 JSON 规范形。任一输入、
    顺序或图像内容变化则 hash 必变。

    pipeline 降级/裁剪发送子集(如单图协议只发 whitebox)时,用本函数对**实发
    子集**重算 hash 写 attempt.input_hash——留痕口径 = 供应商实际收到的控制输入,
    而非完整构建产物。
    """
    canonical = {
        "schema_version": schema_version,
        "scene_spec_hash": scene_spec_hash,
        "camera_hash": camera_hash,
        "layout_hash": layout_hash,
        "output_size": list(output_size),
        "control_maps": [
            {
                "order": index,
                "map_id": asset.map_id,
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
