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


def compute_room_position_labels(
    model: SpatialModel,
    room_name_overrides: dict[str, str] | None = None,
) -> dict[str, str]:
    """Map room id → 'name（位置）' so the AI prompt disambiguates
    which lineart partition corresponds to which room."""
    overrides = room_name_overrides or {}
    rooms = [r for r in model.rooms if len(r.polygon) >= 3]
    if len(rooms) <= 1:
        return {
            r.id: overrides.get(r.id) or r.name or r.room_type for r in rooms
        }
    all_points = [p for r in rooms for p in r.polygon]
    min_x = min(p.x for p in all_points)
    max_x = max(p.x for p in all_points)
    min_y = min(p.y for p in all_points)
    max_y = max(p.y for p in all_points)
    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    result: dict[str, str] = {}
    for room in rooms:
        name = overrides.get(room.id) or room.name or room.room_type
        cx = sum(p.x for p in room.polygon) / len(room.polygon)
        cy = sum(p.y for p in room.polygon) / len(room.polygon)
        nx = (cx - min_x) / span_x
        ny = (cy - min_y) / span_y
        v = "上" if ny > 0.6 else ("下" if ny < 0.4 else "")
        h = "右" if nx > 0.6 else ("左" if nx < 0.4 else "")
        tag = h + v or "中间"
        result[room.id] = f"{name}（{tag}）"
    return result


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
