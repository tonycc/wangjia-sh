from typing import Any

from app.domains.rendering.control_maps import (
    CanvasTransform,
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
)


def render_floorplan_lineart(
    model: SpatialModel, size: int = 1280
) -> tuple[bytes, CanvasTransform]:
    """Clean top-down line drawing of the whole floor plan (room outlines + walls)
    on a fixed square canvas. Returns the PNG and the CanvasTransform so overlay
    metadata can be computed in the same pixel space (guaranteeing alignment)."""
    transform = CanvasTransform(model, size, size)
    canvas = RasterCanvas(size, size, (255, 255, 255))
    for room in model.rooms:
        pixels = [transform.to_pixel(p) for p in room.polygon]
        canvas.draw_polyline(pixels, (0, 0, 0), thickness=4, closed=True)
    for wall in model.walls:
        canvas.draw_polyline(
            [transform.to_pixel(p) for p in wall.points], (0, 0, 0), thickness=4
        )
    return canvas.to_png(), transform


def _centroid(polygon: list[Point2D]) -> Point2D:
    n = len(polygon)
    return Point2D(
        sum(p.x for p in polygon) / n,
        sum(p.y for p in polygon) / n,
    )


def _area_text(room: RoomGeometry) -> str:
    if room.area is None:
        return ""
    return f"{room.area:.1f}㎡"


def compute_overlay(
    model: SpatialModel,
    transform: CanvasTransform,
    room_name_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Per-room label positions (name + area at the room centroid) + compass,
    all in the lineart's pixel space. ``room_name_overrides`` (structure_room_id
    → user-chosen name) wins over the raw mesh name, mirroring the render pipeline."""
    overrides = room_name_overrides or {}
    rooms: list[dict[str, Any]] = []
    for room in model.rooms:
        if len(room.polygon) < 3:
            continue
        cx, cy = transform.to_pixel(_centroid(room.polygon))
        rooms.append(
            {
                "id": room.id,
                "name": overrides.get(room.id) or room.name or room.room_type,
                "area_text": _area_text(room),
                "cx": cx,
                "cy": cy,
            }
        )
    compass = {"cx": int(transform.width * 0.08), "cy": int(transform.height * 0.92)}
    return {"rooms": rooms, "compass": compass}
