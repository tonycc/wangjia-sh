from app.domains.rendering.control_maps import Point2D, RoomGeometry
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.scene_compiler import model_aware_layout as model_aware_layout_module
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.schemas import DesignAssetBinding


def test_unresolved_asset_bindings_do_not_trigger_identical_second_layout_solve(
    monkeypatch,
) -> None:
    room = RoomGeometry(
        id="r1",
        name="客厅",
        room_type="living_room",
        area=20.0,
        polygon=[
            Point2D(0, 0),
            Point2D(5000, 0),
            Point2D(5000, 4000),
            Point2D(0, 4000),
        ],
    )
    item = FurnitureItem(
        slot_id="r1:primary:0",
        name="沙发",
        role="primary",
        x_mm=2500.0,
        y_mm=2000.0,
        width_mm=2200,
        depth_mm=900,
        height_mm=800,
        orientation_deg=0.0,
    )
    layout = FurnitureLayout(
        room_id="r1",
        items=[item],
        structure_hash="structure",
        origin_world_x=0.0,
        origin_world_y=0.0,
    )
    solve_calls: list[dict] = []

    def fake_solve_room_layout(*_args, **kwargs):
        solve_calls.append(kwargs)
        return layout

    def fake_resolve_slot_binding(**kwargs):
        return DesignAssetBinding(
            status="unresolved",
            slot_id=kwargs["slot_id"],
            reason_code="no_ready_asset",
        )

    monkeypatch.setattr(
        model_aware_layout_module,
        "solve_room_layout",
        fake_solve_room_layout,
    )
    monkeypatch.setattr(
        model_aware_layout_module,
        "resolve_slot_binding",
        fake_resolve_slot_binding,
    )
    context = BindingResolverContextV2(
        tenant_id="tenant",
        style_template_id=None,
        style_kit_config=None,
        style_kit_revision=None,
        style_kit_content_hash=None,
        category_map={},
        name_hints=(),
        resolver_context_hash="context",
    )

    result = model_aware_layout_module.solve_model_aware_room_layout(
        room,
        "structure",
        room_label="客厅",
        ready_assets=[],
        context=context,
    )

    assert len(solve_calls) == 1
    assert result.layout.items == [item]
    assert result.bindings_by_slot[item.slot_id].status == "unresolved"
