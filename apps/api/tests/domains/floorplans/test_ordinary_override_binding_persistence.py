"""普通家具保存后不因目录排序或风格变化偷偷换模。"""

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
from tests.domains.scene_compiler.test_dining_runtime import asset, inputs


@pytest.mark.parametrize("change", ["ranking", "removed", "version"])
def test_saved_ordinary_model_identity_and_version(monkeypatch, change):
    room, _, context = inputs()
    room = replace(room, name="玄关", room_type="玄关")
    original = replace(
        asset("dining_table"),
        id="shoe-old",
        code="shoe-old",
        semantic_category="shoe_cabinet",
        width_mm=600,
        depth_mm=350,
        height_mm=800,
        dining_metadata=None,
        dining_version_id=None,
    )
    models = [original]
    solve_calls = []
    real_solve = module.solve_model_aware_room_layout

    def counted_solve(*args, **kwargs):
        solve_calls.append(1)
        return real_solve(*args, **kwargs)

    monkeypatch.setattr(module, "solve_model_aware_room_layout", counted_solve)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        service = module.FloorPlanService(db, adapter=None, cache=None)
        monkeypatch.setattr(
            service, "_get_accessible_structure_snapshot",
            lambda *a: SimpleNamespace(id="snapshot", edit_revision=0),
        )
        monkeypatch.setattr(service, "_has_ancestor_layout_override", lambda *a: False)
        monkeypatch.setattr(module, "structure_snapshot_source", lambda row: {"rooms": []})
        spatial = SimpleNamespace(rooms=[room], walls=[], structural_elements=[], openings=[])
        monkeypatch.setattr(
            module, "SpatialModelBuilder", lambda: SimpleNamespace(build=lambda source: spatial)
        )
        monkeypatch.setattr(module, "load_ready_design_assets", lambda *a, **k: models)
        monkeypatch.setattr(module, "build_binding_resolver_context", lambda *a, **k: context)
        before = {}
        current = service.get_structure_layout("snapshot", "user", _resolved_bindings=before)
        item = next(i for i in current.rooms[0].items if i.required_category == "shoe_cabinet")
        service.save_layout_override(
            "snapshot",
            "user",
            SaveLayoutOverrideRequest(
                expected_revision=0,
                expected_ruleset_version=current.ruleset_version,
                expected_structure_hash=current.structure_hash,
                rooms=[RoomLayoutOverrideInput(room_id=room.id, items=[item])],
            ),
        )
        calls_after_save = len(solve_calls)
        service.get_structure_layout("snapshot", "user")
        assert len(solve_calls) == calls_after_save  # 保存已发布同版本权威结果，无需再求解。
        saved = db.query(db_models.FurnitureLayoutOverride).one()
        pinned = next(
            i for i in rebuild_fixed_items(saved.overrides)[room.id] if i.slot_id == item.slot_id
        )
        assert pinned.asset_id == original.id
        assert pinned.asset_content_version == before[item.slot_id].content_version
        assert pinned.asset_content_version is not None
        models.insert(0, replace(original, id="shoe-new", code="000-new"))
        if change == "removed":
            models.remove(original)
        elif change == "version":
            models[1] = replace(original, content_version="changed-version")
        if change == "ranking":
            after = {}
            service.get_structure_layout("snapshot", "user", _resolved_bindings=after)
            assert after[item.slot_id].design_asset_id == original.id
        else:
            with pytest.raises(LayoutSolverError) as error:
                service.get_structure_layout("snapshot", "user")
            assert error.value.code == "LAYOUT_FIXED_ASSET_STALE"
        assert saved.layout_revision == 1
    engine.dispose()
