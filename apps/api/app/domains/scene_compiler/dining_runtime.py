"""新布局选完整餐组，历史独立餐组继续使用版本化审核资料。"""

from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_generation import DiningGenerationInput
from app.domains.rendering.dining_groups import dining_chair_slot_id, dining_group_id
from app.domains.rendering.dining_seating import (
    DiningTableGeometry,
    DiningTableLeg,
    NonnegativeMm,
    PositiveMm,
    seating_variants,
)
from app.domains.rendering.furniture_model_dimensions import oriented_model_dimensions
from app.domains.rendering.placement_rules import PlacementResolutionError

MAX_DINING_CANDIDATE_ATTEMPTS = 32


class DiningTableEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["dining-geometry-v1"]
    reviewed: bool
    shape: Literal["rectangle", "round"]
    tabletop_underside_mm: PositiveMm
    legs: tuple[DiningTableLeg, ...] = Field(max_length=32)
    pullback_mm: NonnegativeMm
    tuck_mm: NonnegativeMm
    min_seats: int = Field(ge=1, le=8)
    max_seats: int = Field(ge=1, le=8)

    @model_validator(mode="after")
    def _limits(self) -> Self:
        if self.reviewed is not True:
            raise ValueError("餐桌几何资料必须明确审核通过")
        if self.min_seats > self.max_seats:
            raise ValueError("座位上下限冲突")
        return self


class DiningMetadata(BaseModel):
    """anchor_json.dining_v1 的封闭审核合同；无效资料不进入候选。

    model_dimensions_mm/default_orientation_deg 记录审核时资产的原始尺寸和 yaw。
    geometry 必须已按 default yaw + align_model_dimensions_to_category 校正到
    布局局部毫米坐标：X 前向、Y 面宽；不直接消费 canonical 坐标，也不在此
    对审核几何重复旋转。软件校验来源绑定和声明，不能代替真实模型几何验收。
    alignment_version 固定上述对齐合同；对齐规则变化时必须升级版本并重审资料。
    椅 tuck_clearance_height_mm 是对齐后前部 max_tuck_mm 深度内全部形体的
    最高点（包括扶手），不是座高；未提供椅侧证据时禁止收纳。
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["dining-metadata-v1"]
    source_ref: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    confirmed: bool
    kind: Literal["dining_table", "dining_chair", "dining_set"]
    coordinate_frame: Literal["layout-aligned-mm"]
    alignment_version: Literal["dining-alignment-v1"]
    model_dimensions_mm: tuple[PositiveMm, PositiveMm, PositiveMm]
    default_orientation_deg: Annotated[float, Field(allow_inf_nan=False)]
    geometry: DiningTableEvidence | None = None
    seat_height_mm: PositiveMm | None = None
    max_tuck_mm: NonnegativeMm = 0.0
    tuck_clearance_height_mm: PositiveMm | None = None

    @model_validator(mode="after")
    def _review(self) -> Self:
        if not self.confirmed or not self.source_ref.strip() or not self.revision.strip():
            raise ValueError("资料尚未审核或来源为空")
        if (self.geometry is not None) != (self.kind == "dining_table"):
            raise ValueError("只有单桌必须携带桌几何")
        if (self.seat_height_mm is not None) != (self.kind == "dining_chair"):
            raise ValueError("只有餐椅必须携带审核座高")
        if self.kind != "dining_chair" and (
            self.max_tuck_mm != 0 or self.tuck_clearance_height_mm is not None
        ):
            raise ValueError("只有餐椅可携带椅侧收纳证据")
        if (
            self.tuck_clearance_height_mm is not None
            and self.tuck_clearance_height_mm > self.model_dimensions_mm[2]
        ):
            raise ValueError("收纳区域最高点超过椅总高")
        if self.max_tuck_mm > 0:
            from app.domains.rendering.furniture_layout import align_model_dimensions_to_category

            if self.tuck_clearance_height_mm is None:
                raise ValueError("正收纳深度必须有椅前部完整形体高度证据")
            dimensions = oriented_model_dimensions(
                width_mm=self.model_dimensions_mm[0],
                depth_mm=self.model_dimensions_mm[1],
                height_mm=self.model_dimensions_mm[2],
                default_orientation_deg=self.default_orientation_deg,
            )
            if dimensions is None:
                raise ValueError("椅对齐尺寸无效")
            dimensions, _ = align_model_dimensions_to_category("餐椅", dimensions)
            if self.max_tuck_mm > dimensions[1] / 2:
                raise ValueError("收纳深度不能超过对齐后椅进深的一半")
        return self


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _metadata(asset):
    if not asset.dining_version_id or not isinstance(asset.dining_metadata, dict):
        raise ValueError("缺少版本化餐组资料")
    metadata = DiningMetadata.model_validate_json(_json(asset.dining_metadata), strict=True)
    actual = (asset.width_mm, asset.depth_mm, asset.height_mm, asset.default_orientation_deg)
    reviewed = (*metadata.model_dimensions_mm, metadata.default_orientation_deg)
    if any(
        not math.isfinite(value) or not math.isclose(value, expected, rel_tol=0.0, abs_tol=1e-6)
        for value, expected in zip(actual, reviewed, strict=True)
    ):
        raise ValueError("餐组资料对应的原模型尺寸或默认朝向已变化，需重新审核")
    return metadata


def dining_source_document(asset) -> dict:
    """摘要包含完整原始 metadata（含显式 null），以及原始尺寸/默认朝向。"""
    # 已有审核资料仍按原合同校验，保证历史冻结摘要不变。
    derived_set = asset.semantic_category == "dining_set" and asset.dining_metadata is None
    if derived_set:
        _validate_derived_set(asset)
    else:
        _metadata(asset)
    document = {
        "asset_id": asset.id,
        "version_id": asset.dining_version_id,
        "default_orientation_deg": float(asset.default_orientation_deg),
        "model_dimensions": [float(asset.width_mm), float(asset.depth_mm), float(asset.height_mm)],
        "metadata": deepcopy(asset.dining_metadata),
    }
    if derived_set:
        document["derived_set"] = {
            "version": "dining-set-bounds-v1",
            "content_version": asset.content_version,
            "derivation_job_id": asset.derivation_job_id,
        }
    return {**document, "content_hash": hashlib.sha256(_json(document).encode()).hexdigest()}


def _validate_derived_set(asset) -> None:
    """只确认整组自动派生来源，不生成内部几何的人工审核声明。"""
    if (
        asset.semantic_category != "dining_set"
        or not asset.dining_version_id
        or not asset.derivation_job_id
    ):
        raise ValueError("组合餐组缺少同版本派生来源")
    _dimensions(asset, "餐桌椅组合")


def _dimensions(asset, name):
    from app.domains.rendering.furniture_layout import align_model_dimensions_to_category

    dimensions = oriented_model_dimensions(
        width_mm=asset.width_mm,
        depth_mm=asset.depth_mm,
        height_mm=asset.height_mm,
        default_orientation_deg=asset.default_orientation_deg,
    )
    if dimensions is None or any(not math.isfinite(v) or v <= 0 for v in dimensions):
        raise ValueError("真实模型尺寸无效")
    dimensions, _ = align_model_dimensions_to_category(name, dimensions)
    return tuple(math.ceil(value) for value in dimensions)


def _prepare_legacy_independent_dining(
    room,
    ready_assets,
    context,
    room_label=None,
    fixed_items=None,
    excluded_pairs: dict[str, set[tuple[str, str]]] | None = None,
    allowed_slots: set[str] | None = None,
):
    """完整生成目录保留 unavailable 桌；全部椅身份保留供最终 solver 选择。

    缺资料时无来源可 pin，也不签发任何新模型的授权。未来新增模型只在 refresh
    重新选择，消费已有 token 只重读下面的 pinned sources，不查询未来 availability。
    每桌最多检查 32 对，包含 excluded_pairs 的跳过检查；重试不改变固定资产身份。
    """
    from app.domains.rendering.furniture_layout import FurnitureItem, layout_generation_catalog
    from app.domains.scene_compiler.assets import resolve_slot_binding

    catalog = layout_generation_catalog(room, room_label)
    fixed = {item.slot_id: item for item in fixed_items or []}
    descriptors, bindings, sources = {}, {}, {}
    reviewed = {}
    for asset in ready_assets:
        try:
            metadata = _metadata(asset)
            name = {"dining_table": "餐桌", "dining_chair": "餐椅", "dining_set": "餐桌"}[
                metadata.kind
            ]
            dimensions = _dimensions(asset, name)
            reviewed[asset.id] = (asset, metadata, dimensions)
        except (ValueError, TypeError, OverflowError):
            continue

    for slot, table in sorted(catalog.items()):
        if table.required_category != "dining_table":
            continue
        if allowed_slots is not None and slot not in allowed_slots:
            continue
        descriptors[slot] = DiningGenerationInput(
            mode="unavailable",
            reason_code="dining_reviewed_models_unavailable",
        )
        pinned_id = getattr(fixed.get(slot), "asset_id", None)
        group_id = dining_group_id(room.id, slot)
        fixed_chairs = {
            index: fixed[member_slot]
            for index in range(8)
            if (member_slot := dining_chair_slot_id(group_id, index)) in fixed
        }
        chair_ids = {item.asset_id for item in fixed_chairs.values() if item.asset_id}
        if len(chair_ids) > 1:
            raise LayoutSolverError(
                "LAYOUT_DINING_UNRESOLVED",
                "暂不支持同餐组固定多种餐椅资产，不能重新绑定",
                room_id=room.id,
            )
        pinned_chair_id = next(iter(chair_ids), None)

        def candidates(kind, target_slot, name, role, pinned=None):
            pool = [a for a, m, _ in reviewed.values() if m.kind == kind]
            if pinned:
                pool = [a for a in pool if a.id == pinned]
            # 不传 asset_id 旁路：即使精确资产也经过相同的类别及风格排序入口。
            attempts = 0
            while pool and attempts < MAX_DINING_CANDIDATE_ATTEMPTS:
                attempts += 1
                # 使用审核真实尺寸构造探针，绝不使用目录中的历史整组尺寸。
                probe = min(pool, key=lambda a: (a.code, a.id))
                width, depth, height = reviewed[probe.id][2]
                binding = resolve_slot_binding(
                    slot_id=target_slot,
                    name=name,
                    role=role,
                    asset_id=None,
                    required_category=kind,
                    width_mm=width,
                    depth_mm=depth,
                    height_mm=height,
                    room_type=room.room_type or room.name or "",
                    ready_assets=pool,
                    context=context,
                )
                if binding.status != "resolved":
                    break
                value = reviewed[binding.design_asset_id]
                yield (*value, binding)
                pool = [a for a in pool if a.id != binding.design_asset_id]

        pinned = reviewed.get(pinned_id)
        if pinned and pinned[1].kind == "dining_set":
            raise LayoutSolverError(
                "LAYOUT_DINING_UNRESOLVED",
                "新布局仅支持独立餐桌和餐椅，请重新确认布局；历史套组快照不变",
                room_id=room.id,
            )
        if pinned_id and (pinned is None or pinned[1].kind != "dining_table"):
            continue
        chair_slot = dining_chair_slot_id(group_id, 0)
        chair_candidates = list(
            candidates("dining_chair", chair_slot, "餐椅", "chair", pinned_chair_id)
        )
        budget = MAX_DINING_CANDIDATE_ATTEMPTS
        selected_pair = None
        for ta, tm, td, tb in candidates("dining_table", slot, table.name, table.role, pinned_id):
            for ca, cm, cd, cb in chair_candidates:
                if budget <= 0:
                    break
                budget -= 1
                if (ta.id, ca.id) in (excluded_pairs or {}).get(slot, set()):
                    continue
                try:
                    tuck = min(tm.geometry.tuck_mm, cm.max_tuck_mm)
                    if (
                        cm.tuck_clearance_height_mm is None
                        or cm.tuck_clearance_height_mm >= tm.geometry.tabletop_underside_mm
                    ):
                        tuck = 0.0
                    geometry = DiningTableGeometry.model_validate(
                        {
                            **tm.geometry.model_dump(),
                            "chair_seat_height_mm": cm.seat_height_mm,
                            "tuck_mm": tuck,
                        }
                    )
                    descriptor = DiningGenerationInput(
                        mode="independent",
                        table_dimensions=td,
                        chair_dimensions=cd,
                        geometry=geometry,
                    )
                    origin_table = FurnitureItem(
                        slot_id=slot,
                        name=table.name,
                        role=table.role,
                        x_mm=0.0,
                        y_mm=0.0,
                        orientation_deg=0.0,
                        width_mm=td[0],
                        depth_mm=td[1],
                        height_mm=td[2],
                        required_category="dining_table",
                    )
                    if not seating_variants(origin_table, cd, geometry, room_id=room.id):
                        continue
                except ValueError:
                    continue
                selected_pair = (ta, tb, ca, cb, descriptor)
                break
            if selected_pair or budget <= 0:
                break
        if selected_pair is None:
            continue
        ta, tb, ca, cb, descriptor = selected_pair
        descriptors[slot] = descriptor
        bindings[slot] = tb
        source = {
            "version": "dining-sources-v1",
            "table": dining_source_document(ta),
            "chair": dining_source_document(ca),
        }
        sources[slot] = deepcopy(source)
        for index in sorted(set(range(descriptor.geometry.max_seats)) | fixed_chairs.keys()):
            member_slot = dining_chair_slot_id(group_id, index)
            bindings[member_slot] = cb.model_copy(update={"slot_id": member_slot})
            sources[member_slot] = deepcopy(source)
    return descriptors, bindings, sources


def prepare_dining_generation(room, ready_assets, context, room_label=None,
                              fixed_items=None, excluded_pairs=None):
    """新布局只选完整套组；已固定独立餐组继续使用历史审核关系。"""
    from app.domains.rendering.furniture_layout import layout_generation_catalog
    from app.domains.scene_compiler.assets import resolve_slot_binding

    fixed = {i.slot_id: i for i in fixed_items or []}
    legacy_slots = {
        i.slot_id for i in fixed.values()
        if i.required_category == "dining_table" and i.group_id
    }
    legacy_result = ({}, {}, {})
    if legacy_slots:
        legacy_result = _prepare_legacy_independent_dining(
            room, ready_assets, context, room_label, fixed_items, excluded_pairs,
            allowed_slots=legacy_slots,
        )
    descriptors, bindings, sources = {}, {}, {}
    for slot, table in layout_generation_catalog(room, room_label).items():
        if table.required_category != "dining_table":
            continue
        if slot in legacy_slots:
            for result, old in zip((descriptors, bindings, sources), legacy_result, strict=True):
                if slot in old:
                    result[slot] = old[slot]
            # 餐椅绑定由历史餐组函数按稳定成员身份生成。
            for key, value in legacy_result[1].items():
                if key not in legacy_result[0]:
                    bindings[key] = value
            for key, value in legacy_result[2].items():
                if key not in legacy_result[0]:
                    sources[key] = value
            continue
        descriptors[slot] = DiningGenerationInput(
            mode="unavailable", reason_code="dining_set_model_unavailable",
        )
        pool = []
        for asset in ready_assets:
            if asset.semantic_category != "dining_set":
                continue
            if fixed.get(slot) and fixed[slot].asset_id != asset.id:
                continue
            try:
                _validate_derived_set(asset)
                dining_source_document(asset)
                dimensions = _dimensions(asset, "餐桌椅组合")
            except (ValueError, TypeError, OverflowError):
                continue
            pool.append((asset, dimensions))
        if not pool:
            continue
        _, dims = min(pool, key=lambda p: (p[0].code, p[0].id))
        binding = resolve_slot_binding(
            slot_id=slot, name="餐桌椅组合", role=table.role, asset_id=None,
            required_category="dining_set", width_mm=dims[0], depth_mm=dims[1], height_mm=dims[2],
            room_type=room.room_type or room.name or "", ready_assets=[a for a, _ in pool],
            context=context,
        )
        if binding.status != "resolved":
            continue
        asset, dims = next(p for p in pool if p[0].id == binding.design_asset_id)
        descriptors[slot] = DiningGenerationInput(mode="complete_set", table_dimensions=dims)
        bindings[slot] = binding
        sources[slot] = {"version": "dining-sources-v1", "table": dining_source_document(asset),
                         "chair": None}
    return descriptors, bindings, sources


def validate_dining_source_records(db_session, *, tenant_id, records) -> None:
    """签发和消费时只读重验已绑定来源；不使未绑定的未来模型改变旧快照。"""
    from app.domains.design_assets.models import DesignAsset, DesignAssetVersion
    from app.domains.scene_compiler.catalog import load_ready_design_assets

    guarded = [r for r in records if r.get("dining_sources") is not None]
    if not guarded:
        return
    try:
        documents = []
        for record in guarded:
            source = record["dining_sources"]
            if (
                set(source) != {"version", "table", "chair"}
                or source["version"] != "dining-sources-v1"
            ):
                raise ValueError("来源结构或版本无效")
            pair = [source["table"]] + ([source["chair"]] if source["chair"] is not None else [])
            if not any(
                d["asset_id"] == record.get("design_asset_id")
                and d["version_id"] == record.get("design_asset_version_id")
                for d in pair
            ):
                raise ValueError("绑定与来源身份不符")
            documents.extend(pair)
        asset_ids = {d["asset_id"] for d in documents}
        for asset_id in sorted(asset_ids):
            db_session.get(DesignAsset, asset_id, populate_existing=True)
        for version_id in sorted({d["version_id"] for d in documents}):
            db_session.get(DesignAssetVersion, version_id, populate_existing=True)
        ready = load_ready_design_assets(db_session, tenant_id=tenant_id, asset_ids=asset_ids)
        assets = {a.id: a for a in ready}
        for document in documents:
            asset = assets.get(document["asset_id"])
            if asset is None or dining_source_document(asset) != document:
                raise ValueError("餐组来源已变化")
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise PlacementResolutionError(
            "dining_source_stale",
            "餐组资料、真实尺寸或模型版本已变化，请重新 prepare",
        ) from exc
