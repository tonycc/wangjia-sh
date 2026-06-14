from app.domains.floorplans.colored_preview import compute_overlay, render_floorplan_lineart
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel


def _two_room_model() -> SpatialModel:
    a = RoomGeometry(
        id="A",
        name="客厅",
        room_type="living_room",
        area=20.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    b = RoomGeometry(
        id="B",
        name="主卧",
        room_type="master_bedroom",
        area=12.0,
        polygon=[Point2D(4000, 0), Point2D(7000, 0), Point2D(7000, 3000), Point2D(4000, 3000)],
    )
    return SpatialModel(rooms=[a, b], walls=[], openings=[], structural_elements=[])


def test_render_floorplan_lineart_returns_png_and_transform() -> None:
    png, transform = render_floorplan_lineart(_two_room_model(), size=512)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert transform.width == 512 and transform.height == 512


def test_compute_overlay_room_centroids_in_pixel_space() -> None:
    model = _two_room_model()
    _, transform = render_floorplan_lineart(model, size=512)
    overlay = compute_overlay(model, transform)
    rooms = {r["name"]: r for r in overlay["rooms"]}
    assert set(rooms) == {"客厅", "主卧"}
    # both centroids are inside the canvas
    for r in overlay["rooms"]:
        assert 0 <= r["cx"] <= 512 and 0 <= r["cy"] <= 512
        assert "㎡" in r["area_text"]
    # 客厅(left) centroid is left of 主卧(right) centroid
    assert rooms["客厅"]["cx"] < rooms["主卧"]["cx"]
    assert "compass" in overlay


def test_compute_overlay_applies_room_name_overrides() -> None:
    model = _two_room_model()
    _, transform = render_floorplan_lineart(model, size=512)
    overlay = compute_overlay(model, transform, {"A": "次卧"})
    names = {r["id"]: r["name"] for r in overlay["rooms"]}
    assert names["A"] == "次卧"  # user override applied
    assert names["B"] == "主卧"  # falls back to model name
