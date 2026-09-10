"""真实 service 保存/重读不应把餐组资产身份与 URL 签名配置绑定。"""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans import service as module
from app.domains.floorplans.schemas import RoomLayoutOverrideInput, SaveLayoutOverrideRequest
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import rebuild_fixed_items
from app.domains.scene_compiler import model_aware_layout
from app.domains.scene_compiler.dining_runtime import (
    _prepare_legacy_independent_dining,
    prepare_dining_generation,
)
from tests.domains.scene_compiler.test_dining_runtime import asset, inputs


@pytest.mark.parametrize("storage_enabled", [False, True])
@pytest.mark.parametrize("original_available", [False, True])
@pytest.mark.parametrize("tuck", [0, 50])
def test_actual_service_save_rebuild_and_reread_preserves_group_assets(
    monkeypatch,
    storage_enabled,
    original_available,
    tuck,
):
    room, models, context = inputs()
    if tuck:
        models[1].dining_metadata.update(max_tuck_mm=tuck, tuck_clearance_height_mm=500.0)
    models = [
        replace(m, preview_lod2=replace(m.preview_lod, purpose="preview_lod2")) for m in models
    ]
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        service = module.FloorPlanService(db, adapter=None, cache=None)
        signed = []

        def sign(key, **kwargs):
            signed.append(key)
            return "https://fixture.invalid/model.glb"

        if storage_enabled:
            service.design_model_storage = SimpleNamespace(signed_url=sign)
        source = {"rooms": []}
        model = SimpleNamespace(rooms=[room], walls=[], structural_elements=[], openings=[])
        # 仅隔离结构/目录读取；保存事务、覆盖重建、选模和 CP 求解均执行真实代码。
        monkeypatch.setattr(
            service, "_get_accessible_structure_snapshot",
            lambda *a: SimpleNamespace(id="snapshot", edit_revision=0),
        )
        monkeypatch.setattr(service, "_has_ancestor_layout_override", lambda *a: False)
        monkeypatch.setattr(module, "structure_snapshot_source", lambda row: source)
        monkeypatch.setattr(
            module,
            "SpatialModelBuilder",
            lambda: SimpleNamespace(build=lambda s: model),
        )
        monkeypatch.setattr(module, "load_ready_design_assets", lambda *a, **k: models)
        monkeypatch.setattr(module, "build_binding_resolver_context", lambda *a, **k: context)
        actual_solver = module.solve_model_aware_room_layout
        observed = []

        def observe(*args, **kwargs):
            result = actual_solver(*args, **kwargs)
            observed.append(result)
            return result

        monkeypatch.setattr(module, "solve_model_aware_room_layout", observe)
        # 建立切换前的历史已保存独立餐组；后续重读/校验恢复当前生产策略。
        monkeypatch.setattr(
            model_aware_layout, "prepare_dining_generation", _prepare_legacy_independent_dining,
        )
        initial = service.get_structure_layout("snapshot", user_id="user")
        initial_members = {
            i.slot_id: i for i in observed[-1].layout.items if i.group_id is not None
        }
        assert len(initial_members) >= 3
        if tuck:
            from app.domains.rendering.furniture_layout import _item_polygon
            table = next(
                i for i in initial_members.values() if i.required_category == "dining_table"
            )
            assert any(
                _item_polygon(table).intersection(_item_polygon(i)).area > 1
                for i in initial_members.values() if i.required_category == "dining_chair"
            )
        root = next(i for i in initial.rooms[0].items if i.required_category == "dining_table")
        request = SaveLayoutOverrideRequest(
            expected_revision=0,
            expected_ruleset_version=initial.ruleset_version,
            expected_structure_hash=initial.structure_hash,
            rooms=[RoomLayoutOverrideInput(room_id=room.id, items=[root])],
        )
        saved_response = service.save_layout_override("snapshot", "user", request)
        monkeypatch.setattr(
            model_aware_layout, "prepare_dining_generation", prepare_dining_generation,
        )
        db.expire_all()
        saved = db.query(db_models.FurnitureLayoutOverride).one()
        assert saved.layout_revision == 1
        fixed = rebuild_fixed_items(saved.overrides)[room.id]
        restored = {i.slot_id: i for i in fixed if i.group_id is not None}
        assert restored.keys() == initial_members.keys()
        for slot, item in restored.items():
            assert item.asset_id == initial_members[slot].asset_id is not None
            assert (item.group_id, item.parent_slot_id, item.seat_index) == (
                initial_members[slot].group_id,
                initial_members[slot].parent_slot_id,
                initial_members[slot].seat_index,
            )
        # 身份只在内部 JSON 保存，保持原公开响应：无存储仍为空，item 不增加 asset_id。
        for response in (initial, saved_response):
            assert bool(response.asset_bindings) == storage_enabled
            assert all("asset_id" not in i.model_dump() for r in response.rooms for i in r.items)
        assert bool(signed) == storage_enabled

        if tuck:
            chair = next(i for i in saved_response.rooms[0].items
                         if i.required_category == "dining_chair")
            invalid = chair.model_copy(update={"x_mm": root.x_mm, "y_mm": root.y_mm})
            with pytest.raises((module.LayoutValidationError, LayoutSolverError)):
                service.save_layout_override("snapshot", "user", SaveLayoutOverrideRequest(
                    expected_revision=1,
                    expected_ruleset_version=saved_response.ruleset_version,
                    expected_structure_hash=saved_response.structure_hash,
                    rooms=[RoomLayoutOverrideInput(room_id=room.id, items=[invalid])],
                ))
            db.expire_all()
            assert db.query(db_models.FurnitureLayoutOverride).one().layout_revision == 1

        new_table = replace(asset("dining_table", "-new"), code="000-table")
        new_chair = replace(asset("dining_chair", "-new"), code="000-chair")
        models[:0] = [new_table, new_chair]
        chair_slot = next(s for s, i in initial_members.items() if i.parent_slot_id is not None)
        _, unpinned, _ = _prepare_legacy_independent_dining(room, models, context)
        assert unpinned[root.slot_id].design_asset_id == new_table.id
        assert unpinned[chair_slot].design_asset_id == new_chair.id

        if not original_available:
            models[:] = [m for m in models if m.id != initial_members[chair_slot].asset_id]
            with pytest.raises(LayoutSolverError) as error:
                service.get_structure_layout("snapshot", user_id="user")
            assert error.value.code == "LAYOUT_DINING_UNRESOLVED"
        else:
            reread = service.get_structure_layout("snapshot", user_id="user")
            assert bool(reread.asset_bindings) == storage_enabled
            after = {i.slot_id: i for i in observed[-1].layout.items if i.group_id is not None}
            assert after.keys() == initial_members.keys()
            for slot, item in after.items():
                before = initial_members[slot]
                assert item.asset_id == before.asset_id
                assert observed[-1].bindings_by_slot[slot].design_asset_id == before.asset_id
                assert (item.x_mm, item.y_mm, item.orientation_deg) == (
                    before.x_mm,
                    before.y_mm,
                    before.orientation_deg,
                )
    engine.dispose()
