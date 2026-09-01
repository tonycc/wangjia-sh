"""M4-4 appearance_ref 投递：role 放行、top-K 选择、contact sheet 确定性、prompt 声明、槽位防护。"""

from __future__ import annotations

import hashlib
import io

import pytest
from PIL import Image

from app.domains.rendering.control_bundle import (
    APPEARANCE_REF_RECIPE_VERSION,
    APPEARANCE_REF_TOP_K,
    CONTROL_RENDERER_VERSION_V6,
    CONTROL_RENDERER_VERSION_V7,
    AppearanceRefInput,
    ControlMapBuildError,
    _make_appearance_ref_asset,
    build_appearance_contact_sheet,
    build_control_bundle,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.glb_rasterizer import (
    GEOMETRY_CONTROL_RECIPE_VERSION,
    GeometryControlMaps,
)
from app.domains.rendering.instance_map import render_instance_map
from app.domains.rendering.materialized_input import source_from_parameters
from app.domains.rendering.prompt import (
    RenderPromptBuilder,
    _appearance_ref_sentence,
    _caption_for_sent_map,
)
from app.integrations.ai_render.capabilities import (
    CONTROL_MAP_ROLES,
    get_capabilities,
)

_BBOX_KEYS = ("bbox_x1", "bbox_y1", "bbox_x2", "bbox_y2")


def _webp_bytes(color: tuple[int, int, int], size: tuple[int, int] = (64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="WEBP")
    return buf.getvalue()


def _ref(slot_id: str, name: str, color: tuple[int, int, int]) -> AppearanceRefInput:
    data = _webp_bytes(color)
    return AppearanceRefInput(
        png_bytes=data,
        content_hash=hashlib.sha256(data).hexdigest(),
        width=64,
        height=64,
        object_path=f"assets/{slot_id}.webp",
        slot_id=slot_id,
        furniture_name=name,
    )


def test_appearance_ref_role_in_vocab_and_capabilities() -> None:
    assert "appearance_ref" in CONTROL_MAP_ROLES
    caps = get_capabilities("ali_multimodal")
    assert caps is not None
    assert "appearance_ref" in caps.roles


def test_make_appearance_ref_asset_normalizes_and_hashes() -> None:
    ref = _ref("s1", "沙发", (200, 30, 30))
    asset = _make_appearance_ref_asset(ref, width=128, height=128)
    assert asset.role == "appearance_ref"
    assert asset.delivery == "model_input"
    assert asset.content_hash == hashlib.sha256(asset.png_bytes).hexdigest()
    params = dict(asset.parameters)
    assert params["slot_id"] == "s1"
    assert params["furniture_name"] == "沙发"
    assert params["recipe"] == APPEARANCE_REF_RECIPE_VERSION
    assert params["delivery_kind"] == "primary"
    assert "bbox_x1" not in params
    assert "bbox_y1" not in params
    assert "bbox_x2" not in params
    assert "bbox_y2" not in params


def test_make_appearance_ref_asset_writes_clamped_inclusive_bbox() -> None:
    ref = _ref("s1", "沙发", (200, 30, 30))
    asset = _make_appearance_ref_asset(
        ref, width=128, height=96, bbox=(-4, 10, 200, 90)
    )
    params = dict(asset.parameters)
    assert params["bbox_x1"] == "0"
    assert params["bbox_y1"] == "10"
    assert params["bbox_x2"] == "127"
    assert params["bbox_y2"] == "90"


def test_make_appearance_ref_asset_omits_none_and_degenerate_bbox() -> None:
    ref = _ref("s1", "沙发", (200, 30, 30))
    omitted = _make_appearance_ref_asset(ref, width=128, height=128, bbox=None)
    assert all(key not in dict(omitted.parameters) for key in _BBOX_KEYS)
    # 夹紧后 x2 < x1，不得写占位框。
    degenerate = _make_appearance_ref_asset(
        ref, width=128, height=128, bbox=(200, 10, 10, 20)
    )
    assert all(key not in dict(degenerate.parameters) for key in _BBOX_KEYS)


def test_make_appearance_ref_asset_rejects_hash_mismatch() -> None:
    ref = _ref("s1", "沙发", (200, 30, 30))
    bad = AppearanceRefInput(
        png_bytes=ref.png_bytes,
        content_hash="0" * 64,
        width=64, height=64, object_path=ref.object_path,
        slot_id="s1", furniture_name="沙发",
    )
    with pytest.raises(ControlMapBuildError):
        _make_appearance_ref_asset(bad, width=128, height=128)


def test_contact_sheet_deterministic_and_sorted() -> None:
    refs = (
        _ref("s2", "茶几", (30, 200, 30)),
        _ref("s1", "沙发", (200, 30, 30)),
        _ref("s3", "电视柜", (30, 30, 200)),
    )
    sheet1 = build_appearance_contact_sheet(refs, width=256, height=256)
    sheet2 = build_appearance_contact_sheet(tuple(reversed(refs)), width=256, height=256)
    assert sheet1 is not None and sheet2 is not None
    # 确定性：输入顺序无关（内部按 slot_id 排序），同内容必同字节
    assert sheet1 == sheet2
    # 确认是 PNG
    assert sheet1[:8] == b"\x89PNG\r\n\x1a\n"


def test_contact_sheet_empty_returns_none() -> None:
    assert build_appearance_contact_sheet((), width=256, height=256) is None


def test_appearance_ref_sentence_names_primary_and_sheet() -> None:
    s = _appearance_ref_sentence(True, ["沙发", "茶几"], 4)
    assert s is not None
    assert "图4是沙发" in s
    assert "图5是茶几" in s
    assert "图6是其余4件家具" in s
    # 无 style_ref 时图序从 3 开始
    s2 = _appearance_ref_sentence(False, ["沙发"], 0)
    assert s2 is not None and "图3是沙发" in s2


def test_appearance_ref_sentence_none_when_empty() -> None:
    assert _appearance_ref_sentence(True, [], 0) is None


def _bundle_model() -> SpatialModel:
    room = RoomGeometry(
        id="A", name="客厅", room_type="living_room", area=16.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 4000), Point2D(0, 4000)],
    )
    return SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])


_CAM = dict(
    camera_xy=((500.0, 3500.0), (3200.0, 2500.0)),
    camera_eye_height_m=1.6, camera_target_height_m=1.0, camera_fov_horizontal_deg=65.0,
    control_renderer_version=CONTROL_RENDERER_VERSION_V6,
)


def _geometry_maps(size: tuple[int, int] = (640, 640)) -> GeometryControlMaps:
    def _png(color: tuple[int, int, int]) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, format="PNG")
        return buf.getvalue()

    return GeometryControlMaps(
        depth_png=_png((255, 255, 255)),
        normal_png=_png((128, 128, 255)),
        silhouette_png=_png((0, 0, 0)),
        width=size[0],
        height=size[1],
        recipe_version=GEOMETRY_CONTROL_RECIPE_VERSION,
    )


def _v7_kwargs() -> dict:
    size = _size_contract()
    return {
        **_CAM,
        "control_renderer_version": CONTROL_RENDERER_VERSION_V7,
        "geometry_maps": _geometry_maps(size.provider_input),
        "geometry_control_recipe_version": GEOMETRY_CONTROL_RECIPE_VERSION,
    }


def _size_contract():
    from app.domains.rendering.size_contract import SizeContract

    return SizeContract(
        logical_viewport=(640, 640),
        provider_input=(640, 640),
        requested_output=(640, 640),
        resize_policy_version="v1",
    )


def test_build_bundle_includes_primary_and_sheet() -> None:
    model = _bundle_model()
    primary = tuple(_ref(f"p{i}", f"家具{i}", (10 * i, 0, 0)) for i in range(APPEARANCE_REF_TOP_K))
    sheet = (_ref("x1", "次要1", (0, 99, 0)), _ref("x2", "次要2", (0, 0, 99)))
    bundle = build_control_bundle(
        model, "living_room", _size_contract(), room_id="A",
        appearance_primary=primary, appearance_sheet_refs=sheet, **_CAM,
    )
    appearance_assets = [a for a in bundle.control_maps if a.role == "appearance_ref"]
    kinds = [dict(a.parameters)["delivery_kind"] for a in appearance_assets]
    assert kinds.count("primary") == APPEARANCE_REF_TOP_K
    assert kinds.count("contact_sheet") == 1
    # 全部 model_input
    assert all(a.delivery == "model_input" for a in appearance_assets)
    # sheet 的 recipe 入 parameters
    sheet_asset = next(
        a for a in appearance_assets
        if dict(a.parameters)["delivery_kind"] == "contact_sheet"
    )
    assert dict(sheet_asset.parameters)["recipe"] == APPEARANCE_REF_RECIPE_VERSION


def _visible_sofa_layout() -> FurnitureLayout:
    return FurnitureLayout(
        room_id="A",
        items=[
            FurnitureItem(
                slot_id="living:sofa:0",
                name="沙发",
                role="primary",
                x_mm=2200,
                y_mm=2200,
                width_mm=1800,
                depth_mm=800,
                height_mm=850,
                orientation_deg=0,
            )
        ],
        structure_hash="fixture",
        origin_world_x=0,
        origin_world_y=0,
    )


def _occluded_pair_layout() -> FurnitureLayout:
    """与 instance_map 遮挡 fixture 同几何：近处高柜挡住远处矮柜。"""
    return FurnitureLayout(
        room_id="A",
        items=[
            FurnitureItem(
                slot_id="living:storage:0",
                name="高柜",
                role="storage",
                x_mm=1400,
                y_mm=2800,
                width_mm=1400,
                depth_mm=600,
                height_mm=2200,
                orientation_deg=0,
            ),
            FurnitureItem(
                slot_id="living:central:0",
                name="矮柜",
                role="central",
                x_mm=2800,
                y_mm=2200,
                width_mm=700,
                depth_mm=500,
                height_mm=500,
                orientation_deg=0,
            ),
        ],
        structure_hash="fixture",
        origin_world_x=0,
        origin_world_y=0,
    )


def _instance_kwargs() -> dict:
    size = _size_contract()
    width, height = size.provider_input
    return {
        "model": _bundle_model(),
        "room_type": "living_room",
        "width": width,
        "height": height,
        "room_id": "A",
        "camera_xy": _CAM["camera_xy"],
        "camera_eye_height_m": _CAM["camera_eye_height_m"],
        "camera_target_height_m": _CAM["camera_target_height_m"],
        "camera_fov_horizontal_deg": _CAM["camera_fov_horizontal_deg"],
    }


def test_primary_appearance_parameters_match_instance_bbox() -> None:
    layout = _visible_sofa_layout()
    instance = render_instance_map(layout=layout, **_instance_kwargs())
    assert instance is not None
    expected = next(r.bbox for r in instance.instances if r.slot_id == "living:sofa:0")
    assert expected is not None

    bundle = build_control_bundle(
        _bundle_model(),
        "living_room",
        _size_contract(),
        room_id="A",
        furniture_layout=layout,
        appearance_primary=(_ref("living:sofa:0", "沙发", (200, 30, 30)),),
        appearance_sheet_refs=(_ref("x1", "次要", (0, 99, 0)),),
        **_v7_kwargs(),
    )
    primary = next(
        a
        for a in bundle.control_maps
        if a.role == "appearance_ref"
        and dict(a.parameters).get("delivery_kind") == "primary"
    )
    params = dict(primary.parameters)
    assert params["bbox_x1"] == str(expected[0])
    assert params["bbox_y1"] == str(expected[1])
    assert params["bbox_x2"] == str(expected[2])
    assert params["bbox_y2"] == str(expected[3])
    caption = _caption_for_sent_map(
        type(
            "Map",
            (),
            {
                "role": primary.role,
                "source": source_from_parameters(primary.parameters),
            },
        )(),
        3,
    )
    assert "该家具约在画面区域 (" in caption
    assert f"({expected[0]},{expected[1]})-({expected[2]},{expected[3]})" in caption

    sheet = next(
        a
        for a in bundle.control_maps
        if a.role == "appearance_ref"
        and dict(a.parameters).get("delivery_kind") == "contact_sheet"
    )
    assert all(key not in dict(sheet.parameters) for key in _BBOX_KEYS)


def test_invisible_primary_appearance_omits_bbox_keys() -> None:
    layout = _occluded_pair_layout()
    instance = render_instance_map(layout=layout, **_instance_kwargs())
    assert instance is not None
    hidden = next(r for r in instance.instances if r.slot_id == "living:central:0")
    visible = next(r for r in instance.instances if r.slot_id == "living:storage:0")
    assert hidden.bbox is None
    assert visible.bbox is not None

    bundle = build_control_bundle(
        _bundle_model(),
        "living_room",
        _size_contract(),
        room_id="A",
        furniture_layout=layout,
        appearance_primary=(
            _ref("living:storage:0", "高柜", (10, 20, 30)),
            _ref("living:central:0", "矮柜", (40, 50, 60)),
        ),
        **_v7_kwargs(),
    )
    by_slot = {
        dict(a.parameters)["slot_id"]: dict(a.parameters)
        for a in bundle.control_maps
        if a.role == "appearance_ref"
        and dict(a.parameters).get("delivery_kind") == "primary"
    }
    hidden_params = by_slot["living:central:0"]
    assert all(key not in hidden_params for key in _BBOX_KEYS)
    hidden_item = next(
        a
        for a in bundle.control_maps
        if a.role == "appearance_ref"
        and dict(a.parameters).get("slot_id") == "living:central:0"
    )
    hidden_caption = _caption_for_sent_map(
        type(
            "Map",
            (),
            {
                "role": hidden_item.role,
                "source": source_from_parameters(hidden_item.parameters),
            },
        )(),
        4,
    )
    assert hidden_caption == "矮柜的外观参考图"
    assert "该家具约在画面区域" not in hidden_caption
    assert "0,0" not in hidden_caption
    visible_params = by_slot["living:storage:0"]
    assert visible_params["bbox_x1"] == str(visible.bbox[0])
    assert visible_params["bbox_y1"] == str(visible.bbox[1])
    assert visible_params["bbox_x2"] == str(visible.bbox[2])
    assert visible_params["bbox_y2"] == str(visible.bbox[3])


def test_v6_primary_appearance_omits_bbox_and_keeps_stable_hash() -> None:
    layout = _visible_sofa_layout()
    kwargs = dict(
        spatial_model=_bundle_model(),
        room_type="living_room",
        size_contract=_size_contract(),
        room_id="A",
        furniture_layout=layout,
        appearance_primary=(_ref("living:sofa:0", "沙发", (200, 30, 30)),),
        **_CAM,
    )
    first = build_control_bundle(**kwargs)
    second = build_control_bundle(**kwargs)
    assert first.bundle_hash == second.bundle_hash
    primary = next(
        a
        for a in first.control_maps
        if a.role == "appearance_ref"
        and dict(a.parameters).get("delivery_kind") == "primary"
    )
    params = dict(primary.parameters)
    assert all(key not in params for key in _BBOX_KEYS)
    assert "depth" not in {a.role for a in first.control_maps}


def test_build_bundle_fails_when_exceeding_slot_budget() -> None:
    """槽位防护：model_input 总数 > 9 时 fail-closed。"""
    model = _bundle_model()
    # 基础 3（whitebox/semantic/style_ref）+ 主推 top-K(3) + sheet 1 = 7；
    # 再塞入超额主推直接越过 9：构造 style_ref + 多个 primary。
    from app.domains.rendering.control_bundle import StyleReferenceInput

    style_data = _webp_bytes((1, 2, 3))
    style = StyleReferenceInput(
        png_bytes=style_data, content_hash=hashlib.sha256(style_data).hexdigest(),
        width=64, height=64, object_path="assets/style.webp",
    )
    many_primary = tuple(_ref(f"p{i}", f"家具{i}", (i, i, i)) for i in range(8))
    with pytest.raises(ControlMapBuildError):
        build_control_bundle(
            model, "living_room", _size_contract(), room_id="A",
            style_reference=style,
            appearance_primary=many_primary,
            appearance_sheet_refs=(_ref("x1", "次要", (9, 9, 9)),),
            **_CAM,
        )


def test_prompt_builder_includes_appearance_declaration() -> None:
    prompt = RenderPromptBuilder().build(
        model=None,
        room_type="living_room",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        has_style_reference=True,
        furniture_names=["沙发", "茶几"],
        appearance_primary_names=["沙发", "茶几"],
        appearance_sheet_count=3,
    )
    text = prompt.prompt
    assert "图4是沙发" in text
    assert "图5是茶几" in text
    assert "图6是其余3件家具" in text
    assert "共6张图" in text
    assert "输入包含两张" not in text
    assert "输入包含三张" not in text


# --- P1-2：v3 map_id 唯一键（同 role 多图存储/provenance/Q0 可区分） ---


def test_appearance_map_ids_unique_across_primary_and_sheet() -> None:
    """v3：3 主推 + 1 sheet 的 map_id 全唯一，role 全为 appearance_ref（可重复）。"""
    model = _bundle_model()
    primary = tuple(
        _ref(f"p{i}", f"家具{i}", (10 * i, 0, 0)) for i in range(APPEARANCE_REF_TOP_K)
    )
    sheet = (_ref("x1", "次要1", (0, 99, 0)), _ref("x2", "次要2", (0, 0, 99)))
    bundle = build_control_bundle(
        model, "living_room", _size_contract(), room_id="A",
        appearance_primary=primary, appearance_sheet_refs=sheet, **_CAM,
    )
    appearance = [a for a in bundle.control_maps if a.role == "appearance_ref"]
    assert len(appearance) == APPEARANCE_REF_TOP_K + 1
    map_ids = [a.map_id for a in appearance]
    assert len(set(map_ids)) == len(map_ids), "map_id 必须唯一"
    # 主推 map_id 携带 slot_id；sheet map_id 携带 sheet 摘要
    assert any(m.startswith("appearance_ref:primary:") for m in map_ids)
    assert any(m.startswith("appearance_ref:sheet:") for m in map_ids)


def test_control_map_path_distinct_for_same_role() -> None:
    """v3：4 张同 role appearance_ref 产生 4 个不同存储路径（不互覆）。"""
    from app.domains.rendering.pipeline import _control_map_path

    model = _bundle_model()
    primary = tuple(
        _ref(f"p{i}", f"家具{i}", (10 * i, 0, 0)) for i in range(APPEARANCE_REF_TOP_K)
    )
    sheet = (_ref("x1", "次要1", (0, 99, 0)),)
    bundle = build_control_bundle(
        model, "living_room", _size_contract(), room_id="A",
        appearance_primary=primary, appearance_sheet_refs=sheet, **_CAM,
    )
    paths = [
        _control_map_path("job1", "scene1", 1, order, asset)
        for order, asset in enumerate(bundle.control_maps)
    ]
    assert len(set(paths)) == len(paths), "同 role 多图存储路径必须唯一"


def test_appearance_order_changes_bundle_hash() -> None:
    """v3：改变 appearance_ref 顺序 → bundle hash 变化（顺序参与 hash）。"""
    model = _bundle_model()
    refs = tuple(_ref(f"p{i}", f"家具{i}", (10 * i, 0, 0)) for i in range(3))
    b1 = build_control_bundle(
        model, "living_room", _size_contract(), room_id="A",
        appearance_primary=refs, **_CAM,
    )
    b2 = build_control_bundle(
        model, "living_room", _size_contract(), room_id="A",
        appearance_primary=tuple(reversed(refs)), **_CAM,
    )
    assert b1.bundle_hash != b2.bundle_hash


def test_same_content_distinct_slots_kept_as_separate_maps() -> None:
    """v3：两张内容相同但 slot 不同的 appearance_ref 仍作两张独立 map（map_id 区分）。"""
    model = _bundle_model()
    same = _webp_bytes((42, 42, 42))
    h = hashlib.sha256(same).hexdigest()
    r1 = AppearanceRefInput(png_bytes=same, content_hash=h, width=64, height=64,
                            object_path="assets/a.webp", slot_id="slot-a", furniture_name="甲")
    r2 = AppearanceRefInput(png_bytes=same, content_hash=h, width=64, height=64,
                            object_path="assets/b.webp", slot_id="slot-b", furniture_name="乙")
    bundle = build_control_bundle(
        model, "living_room", _size_contract(), room_id="A",
        appearance_primary=(r1, r2), **_CAM,
    )
    appearance = [a for a in bundle.control_maps if a.role == "appearance_ref"]
    assert len(appearance) == 2
    assert appearance[0].map_id != appearance[1].map_id


# --- M4-5/P1-6：冻结 appearance_delivery_plan 严格物化（fail-closed） ---


class _MemStorage:
    """path -> bytes 内存存储；open_object 返回带 body 的下载对象。"""

    def __init__(self, objects: dict[str, bytes]) -> None:
        self._objects = dict(objects)
        self.requested: list[str] = []

    def open_object(self, path: str):
        from app.core.storage import (
            StorageDownload,
            StorageObjectNotFoundError,
        )

        self.requested.append(path)
        if path not in self._objects:
            raise StorageObjectNotFoundError(path)
        return StorageDownload(
            body=io.BytesIO(self._objects[path]),
            content_type="image/webp",
            content_length=len(self._objects[path]),
        )


def _appearance_snapshot(slot_id: str, data: bytes):
    from app.domains.scenes.schemas_v2 import ArtifactRefSnapshotV1

    return ArtifactRefSnapshotV1(
        asset_id="a",
        design_asset_version_id="v",
        purpose="appearance_ref",
        content_hash=hashlib.sha256(data).hexdigest(),
        object_path=f"assets/{slot_id}.webp",
        mime_type="image/webp",
        byte_size=len(data),
    )


def _spec_with_plan(plan, furniture_artifacts):
    from types import SimpleNamespace

    return SimpleNamespace(
        design=SimpleNamespace(
            appearance_delivery_plan=plan,
            furniture_artifacts=furniture_artifacts,
        )
    )


def _plan_item(map_id: str, kind: str, slot_ids: list[str], names: list[str]):
    from app.domains.scenes.schemas_v2 import AppearanceDeliveryItemV1

    return AppearanceDeliveryItemV1(
        map_id=map_id, delivery_kind=kind, slot_ids=slot_ids, furniture_names=names
    )


def _load(spec, storage):
    from types import SimpleNamespace

    from app.domains.rendering.pipeline import _load_appearance_refs_from_storage

    layout = SimpleNamespace(items=[])  # 物化不依赖 layout 细节，仅需非 None
    return _load_appearance_refs_from_storage(storage, spec, layout)


def test_plan_driven_loads_in_plan_order_not_storage_order() -> None:
    """P1-6：按 plan 顺序物化，不受 furniture_artifacts 字典/存储顺序影响。"""
    data_a, data_b = _webp_bytes((10, 0, 0)), _webp_bytes((20, 0, 0))
    # 字典顺序与 plan 顺序相反（b 在前）
    artifacts = {
        "slot-b": [_appearance_snapshot("slot-b", data_b)],
        "slot-a": [_appearance_snapshot("slot-a", data_a)],
    }
    plan = [
        _plan_item("appearance_ref:primary:slot-a", "primary", ["slot-a"], ["甲"]),
        _plan_item("appearance_ref:primary:slot-b", "primary", ["slot-b"], ["乙"]),
    ]
    spec = _spec_with_plan(plan, artifacts)
    storage = _MemStorage({"assets/slot-a.webp": data_a, "assets/slot-b.webp": data_b})

    primary, sheet = _load(spec, storage)
    assert [r.slot_id for r in primary] == ["slot-a", "slot-b"]  # plan 顺序
    assert [r.furniture_name for r in primary] == ["甲", "乙"]
    assert sheet == []
    # 读取顺序也按 plan（先 a 后 b）
    assert storage.requested == ["assets/slot-a.webp", "assets/slot-b.webp"]


def test_pipeline_loads_appearance_refs_from_design_model_storage() -> None:
    """独立模型桶启用时，appearance_ref 不得误读通用渲染存储。"""
    from types import SimpleNamespace

    from app.domains.rendering.pipeline import RenderPipeline

    data = _webp_bytes((10, 20, 30))
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data)]}
    plan = [
        _plan_item("appearance_ref:primary:slot-a", "primary", ["slot-a"], ["甲"])
    ]
    spec = _spec_with_plan(plan, artifacts)
    render_storage = _MemStorage({})
    design_model_storage = _MemStorage({"assets/slot-a.webp": data})
    pipeline = object.__new__(RenderPipeline)
    pipeline.storage = render_storage
    pipeline.design_model_storage = design_model_storage

    primary, sheet = pipeline._load_appearance_refs(
        spec, SimpleNamespace(items=[])
    )

    assert [item.slot_id for item in primary] == ["slot-a"]
    assert sheet == []
    assert render_storage.requested == []
    assert design_model_storage.requested == ["assets/slot-a.webp"]


def test_plan_empty_returns_empty() -> None:
    """P1-6：plan 为空（冻结时本无 appearance_ref）→ 空，prompt 不声明外观图。"""
    spec = _spec_with_plan([], {})
    storage = _MemStorage({})
    assert _load(spec, storage) == ([], [])
    assert storage.requested == []  # 未读任何对象


def test_plan_missing_object_fails_closed() -> None:
    """P1-6：中间一张 primary 对象 404 → ControlMapBuildError（不调模型，不跳图）。"""
    from app.domains.rendering import error_codes

    data_a = _webp_bytes((10, 0, 0))
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data_a)]}
    # plan 有 a/b 两张，但 b 无快照也无对象
    plan = [
        _plan_item("appearance_ref:primary:slot-a", "primary", ["slot-a"], ["甲"]),
        _plan_item("appearance_ref:primary:slot-b", "primary", ["slot-b"], ["乙"]),
    ]
    spec = _spec_with_plan(plan, artifacts)
    storage = _MemStorage({"assets/slot-a.webp": data_a})  # 缺 slot-b

    with pytest.raises(ControlMapBuildError) as exc:
        _load(spec, storage)
    assert exc.value.error_code == error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE


def test_plan_hash_mismatch_fails_closed() -> None:
    """P1-6/P2-7：对象 hash 与冻结 content_hash 不符 → fail-closed。"""
    from app.domains.rendering import error_codes

    data_a = _webp_bytes((10, 0, 0))
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data_a)]}
    plan = [_plan_item("appearance_ref:primary:slot-a", "primary", ["slot-a"], ["甲"])]
    spec = _spec_with_plan(plan, artifacts)
    # 存储返回被篡改的字节（hash 不符）
    storage = _MemStorage({"assets/slot-a.webp": _webp_bytes((99, 99, 99))})

    with pytest.raises(ControlMapBuildError) as exc:
        _load(spec, storage)
    assert exc.value.error_code == error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH


def test_contact_sheet_missing_one_source_fails_whole_sheet() -> None:
    """P1-6：contact sheet 任一源图缺失/失败 → 整张 sheet 失败（禁缩水拼图）。"""
    from app.domains.rendering import error_codes

    data_a = _webp_bytes((10, 0, 0))
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data_a)]}
    # sheet 计划含 a/b 两源，b 缺失
    plan = [
        _plan_item(
            "appearance_ref:sheet:abc", "contact_sheet",
            ["slot-a", "slot-b"], ["甲", "乙"],
        )
    ]
    spec = _spec_with_plan(plan, artifacts)
    storage = _MemStorage({"assets/slot-a.webp": data_a})

    with pytest.raises(ControlMapBuildError) as exc:
        _load(spec, storage)
    assert exc.value.error_code == error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE


def test_transient_backend_error_propagates_for_retry() -> None:
    """P1-6/P2-7：存储 5xx/超时（StorageBackendError）不捕获，向上抛触发 worker 重试。"""
    from app.core.storage import StorageBackendError

    data_a = _webp_bytes((10, 0, 0))
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data_a)]}
    plan = [_plan_item("appearance_ref:primary:slot-a", "primary", ["slot-a"], ["甲"])]
    spec = _spec_with_plan(plan, artifacts)

    class _FlakyStorage(_MemStorage):
        def open_object(self, path: str):
            raise StorageBackendError("cos 503")

    with pytest.raises(StorageBackendError):
        _load(spec, _FlakyStorage({}))


def test_ai_control_hash_mismatch_fails_closed() -> None:
    """ai_control hash 不符 → fail-closed，不得静默回退 footprint。"""
    from app.domains.rendering import error_codes
    from app.domains.rendering.control_bundle import ControlMapBuildError
    from app.domains.rendering.pipeline import _load_furniture_meshes_from_storage

    artifacts = {"slot-a": [_appearance_snapshot("slot-a", b"glb-bytes")]}
    artifacts["slot-a"][0] = artifacts["slot-a"][0].model_copy(
        update={"purpose": "ai_control", "mime_type": "model/gltf-binary"}
    )
    spec = _spec_with_plan([], artifacts)
    storage = _MemStorage({"assets/slot-a.webp": b"tampered"})

    with pytest.raises(ControlMapBuildError) as exc:
        _load_furniture_meshes_from_storage(storage, spec)
    assert exc.value.error_code == error_codes.INPUT_CONTROL_MAP_HASH_MISMATCH


def test_ai_control_object_missing_fails_closed() -> None:
    from app.domains.rendering import error_codes
    from app.domains.rendering.control_bundle import ControlMapBuildError
    from app.domains.rendering.pipeline import _load_furniture_meshes_from_storage

    data = b"glb-bytes"
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data)]}
    artifacts["slot-a"][0] = artifacts["slot-a"][0].model_copy(
        update={"purpose": "ai_control", "mime_type": "model/gltf-binary"}
    )
    spec = _spec_with_plan([], artifacts)

    with pytest.raises(ControlMapBuildError) as exc:
        _load_furniture_meshes_from_storage(_MemStorage({}), spec)
    assert exc.value.error_code == error_codes.INPUT_CONTROL_MAP_OBJECT_UNREADABLE


def test_ai_control_parse_failure_fails_closed() -> None:
    from app.domains.rendering import error_codes
    from app.domains.rendering.control_bundle import ControlMapBuildError
    from app.domains.rendering.pipeline import _load_furniture_meshes_from_storage

    data = b"not-a-glb"
    artifacts = {"slot-a": [_appearance_snapshot("slot-a", data)]}
    artifacts["slot-a"][0] = artifacts["slot-a"][0].model_copy(
        update={
            "purpose": "ai_control",
            "mime_type": "model/gltf-binary",
            "object_path": "assets/slot-a.glb",
        }
    )
    spec = _spec_with_plan([], artifacts)
    storage = _MemStorage({"assets/slot-a.glb": data})

    with pytest.raises(ControlMapBuildError) as exc:
        _load_furniture_meshes_from_storage(storage, spec)
    assert exc.value.error_code == error_codes.INPUT_CONTROL_MAP_FAILED


def test_builder_freezes_explicit_delivery_plan() -> None:
    """P1-6：builder_v2 冻结显式 plan，plan 顺序与 prompt 点名同源。"""
    from app.domains.rendering.control_bundle import (
        appearance_primary_map_id,
        appearance_sheet_map_id,
    )

    # 直接校验 map_id 推导同源（builder 与 control_bundle 共用函数）
    assert appearance_primary_map_id("sofa-1") == "appearance_ref:primary:sofa-1"
    sheet_id = appearance_sheet_map_id(["chair-1", "cabinet-1"])
    # 排序确定：与参数顺序无关
    assert sheet_id == appearance_sheet_map_id(["cabinet-1", "chair-1"])
    assert sheet_id.startswith("appearance_ref:sheet:")
