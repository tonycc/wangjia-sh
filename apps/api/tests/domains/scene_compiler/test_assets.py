"""家具名称匹配：长词优先，避免「床」命中「床头柜」。"""

from __future__ import annotations

from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod, resolve_slot_binding


def _lod() -> ReadyLod:
    return ReadyLod(
        id="lod-1",
        purpose="preview_lod1",
        uri="storage://asset.glb",
        content_hash="hash",
        content_version="1",
        format="glb",
    )


def _asset(asset_id: str, code: str, category: str, width: float, depth: float) -> ReadyDesignAsset:
    lod = _lod()
    return ReadyDesignAsset(
        id=asset_id,
        code=code,
        content_version="1",
        semantic_category=category,
        width_mm=width,
        depth_mm=depth,
        height_mm=500,
        default_orientation_deg=0,
        preview_lod=lod,
        render_lod=lod,
    )


def test_nightstand_does_not_bind_bed_asset() -> None:
    bed = _asset("asset-bed", "bed-a", "bed", 1800, 2000)
    nightstand = _asset("asset-ns", "ns-a", "nightstand", 500, 400)
    binding = resolve_slot_binding(
        slot_id="bedroom:storage:0",
        name="床头柜",
        role="storage",
        asset_id=None,
        width_mm=500,
        depth_mm=400,
        height_mm=500,
        room_type="卧室",
        ready_assets=[bed, nightstand],
        style_kit=None,
    )
    assert binding.status == "resolved"
    assert binding.semantic_category == "nightstand"
    assert binding.design_asset_id == "asset-ns"


def test_nightstand_unresolved_when_only_bed_asset_exists() -> None:
    bed = _asset("asset-bed", "bed-a", "bed", 1800, 2000)
    binding = resolve_slot_binding(
        slot_id="bedroom:storage:0",
        name="床头柜",
        role="storage",
        asset_id=None,
        width_mm=500,
        depth_mm=400,
        height_mm=500,
        room_type="卧室",
        ready_assets=[bed],
        style_kit=None,
    )
    assert binding.status == "unresolved"


def test_bed_still_matches_bed_asset() -> None:
    bed = _asset("asset-bed", "bed-a", "bed", 1800, 2000)
    binding = resolve_slot_binding(
        slot_id="bedroom:primary:0",
        name="床",
        role="primary",
        asset_id=None,
        width_mm=1800,
        depth_mm=2000,
        height_mm=500,
        room_type="卧室",
        ready_assets=[bed],
        style_kit=None,
    )
    assert binding.status == "resolved"
    assert binding.semantic_category == "bed"
