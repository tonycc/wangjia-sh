"""R4 家具优先、空间整体感次之的确定性最佳视角评分。"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Literal

from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import (
    Camera,
    CameraPlacementError,
    CameraXY,
    _interior_grid_points,
    camera_basis,
    camera_for_room,
    camera_obstacles_for_layout,
    project_camera_space,
    structural_camera_obstacles,
    to_camera_space,
    validate_user_camera_xy,
)
from app.domains.rendering.room_openings import (
    distance_to_boundary,
    openings_for_room,
    point_in_polygon,
)

CAMERA_COMPOSITION_VERSION = "camera-composition-v1"

CameraSelectionReason = Literal[
    "optimal",
    "preferred_distance_relaxed",
    "furniture_clearance_relaxed",
    "hero_framing_relaxed",
    "user_override",
    "no_safe_camera",
]
NO_SAFE_CAMERA_REASON: CameraSelectionReason = "no_safe_camera"

_HERO_KEYWORDS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("卧室", "主卧", "次卧", "bedroom"), ("床",)),
    (("客厅", "起居", "living"), ("沙发",)),
    (("餐厅", "dining"), ("餐桌",)),
    (("卫生间", "浴室", "bath"), ("洗手台", "浴室柜", "马桶", "淋浴")),
    (("衣帽", "wardrobe"), ("衣柜",)),
)
_BEDROOM_LABELS = ("卧室", "主卧", "次卧", "bedroom")
_PREFERRED_WALL_CLEARANCE_MM = 600.0
_RELAXED_WALL_CLEARANCE_MM = 300.0
_PREFERRED_FURNITURE_CLEARANCE_MM = 500.0
_RELAXED_FURNITURE_CLEARANCE_MM = 180.0
_PREFERRED_DISTANCE_MM = 2400.0
_BEDROOM_PREFERRED_DISTANCE_MM = 3000.0
_MIN_DISTANCE_MM = 300.0
_HERO_MIN_SCREEN_RATIO = 0.025
_HERO_MAX_SCREEN_RATIO = 0.52


@dataclass(frozen=True)
class CameraCompositionMetrics:
    hero_name: str | None
    hero_fully_framed: bool
    hero_screen_ratio: float
    hero_facing_score: float
    hero_occluded: bool
    furniture_area_framed_ratio: float
    furniture_count_framed_ratio: float
    continuous_wall_ratio: float
    room_envelope_visible_ratio: float
    depth_ratio: float
    window_framed_ratio: float
    eye_wall_clearance_mm: float
    eye_furniture_clearance_mm: float

    def to_dict(self) -> dict[str, bool | float | str | None]:
        return {
            "hero_name": self.hero_name,
            "hero_fully_framed": self.hero_fully_framed,
            "hero_screen_ratio": round(self.hero_screen_ratio, 4),
            "hero_facing_score": round(self.hero_facing_score, 4),
            "hero_occluded": self.hero_occluded,
            "furniture_area_framed_ratio": round(
                self.furniture_area_framed_ratio,
                4,
            ),
            "furniture_count_framed_ratio": round(
                self.furniture_count_framed_ratio,
                4,
            ),
            "continuous_wall_ratio": round(self.continuous_wall_ratio, 4),
            "room_envelope_visible_ratio": round(
                self.room_envelope_visible_ratio,
                4,
            ),
            "depth_ratio": round(self.depth_ratio, 4),
            "window_framed_ratio": round(self.window_framed_ratio, 4),
            "eye_wall_clearance_mm": round(self.eye_wall_clearance_mm, 1),
            "eye_furniture_clearance_mm": round(
                self.eye_furniture_clearance_mm,
                1,
            ),
        }


@dataclass(frozen=True)
class CameraSelection:
    camera: Camera
    reason_code: CameraSelectionReason
    metrics: CameraCompositionMetrics
    composition_version: str = CAMERA_COMPOSITION_VERSION


@dataclass(frozen=True)
class _FurnitureProjection:
    fully_framed: bool
    screen_ratio: float


def _room_label(room: RoomGeometry) -> str:
    return f"{room.name} {room.room_type}".lower()


def _is_bedroom(room: RoomGeometry) -> bool:
    label = _room_label(room)
    return any(token in label for token in _BEDROOM_LABELS)


def _name_matches(name: str, keyword: str) -> bool:
    return keyword in name and not (keyword == "床" and "床头柜" in name)


def _select_hero(room: RoomGeometry, items: list[FurnitureItem]) -> FurnitureItem | None:
    label = _room_label(room)
    for room_tokens, keywords in _HERO_KEYWORDS:
        if not any(token in label for token in room_tokens):
            continue
        for keyword in keywords:
            matches = [item for item in items if _name_matches(item.name, keyword)]
            if matches:
                return max(matches, key=lambda item: item.width_mm * item.depth_mm)
    return max(
        items,
        key=lambda item: item.width_mm * item.depth_mm,
        default=None,
    )


def _aim_camera_at_hero(camera: Camera, hero: FurnitureItem | None) -> Camera:
    if hero is None:
        return camera
    hero_center_height = hero.height_mm / 2000
    if hero.height_mm >= 1400:
        target_height = min(1.2, max(0.9, hero_center_height))
    else:
        target_height = min(1.2, max(0.75, hero_center_height + 0.45))
    return replace(
        camera,
        target=(camera.target[0], target_height, camera.target[2]),
    )


def _world_center(layout: FurnitureLayout, item: FurnitureItem) -> Point2D:
    return Point2D(
        layout.origin_world_x + item.x_mm,
        layout.origin_world_y + item.y_mm,
    )


def _footprint(layout: FurnitureLayout, item: FurnitureItem) -> list[Point2D]:
    center = _world_center(layout, item)
    theta = math.radians(item.orientation_deg)
    normal = (math.cos(theta), math.sin(theta))
    tangent = (-normal[1], normal[0])
    return [
        Point2D(
            center.x + normal[0] * depth_sign * item.depth_mm / 2
            + tangent[0] * width_sign * item.width_mm / 2,
            center.y + normal[1] * depth_sign * item.depth_mm / 2
            + tangent[1] * width_sign * item.width_mm / 2,
        )
        for depth_sign, width_sign in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]


def _point_clearance(point: Point2D, polygon: list[Point2D]) -> float:
    if point_in_polygon(point, polygon):
        return 0.0
    return min(
        _segment_distance(point, polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    )


def _segment_distance(point: Point2D, start: Point2D, end: Point2D) -> float:
    dx = end.x - start.x
    dy = end.y - start.y
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-9:
        return math.dist((point.x, point.y), (start.x, start.y))
    ratio = max(
        0.0,
        min(
            1.0,
            ((point.x - start.x) * dx + (point.y - start.y) * dy) / length_sq,
        ),
    )
    return math.dist(
        (point.x, point.y),
        (start.x + ratio * dx, start.y + ratio * dy),
    )


def _furniture_clearance(
    point: Point2D,
    layout: FurnitureLayout,
) -> float:
    if not layout.items:
        return 100_000.0
    return min(_point_clearance(point, _footprint(layout, item)) for item in layout.items)


def _projection(
    camera: Camera,
    layout: FurnitureLayout,
    item: FurnitureItem,
) -> _FurnitureProjection:
    basis = camera_basis(camera)
    points = [
        (corner.x / 1000, height / 1000, corner.y / 1000)
        for corner in _footprint(layout, item)
        for height in (0.0, float(item.height_mm))
    ]
    pixels: list[tuple[int, int]] = []
    for point in points:
        camera_point = to_camera_space(point, camera, basis)
        if camera_point[2] <= 1e-6:
            return _FurnitureProjection(False, 1.0)
        pixels.append(project_camera_space(camera_point, camera))
    xs = [point[0] for point in pixels]
    ys = [point[1] for point in pixels]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    tolerance = 2.0
    fully_framed = (
        -tolerance <= min_x <= max_x <= camera.width + tolerance
        and -tolerance <= min_y <= max_y <= camera.height + tolerance
    )
    clipped_width = max(0.0, min(max_x, camera.width) - max(min_x, 0))
    clipped_height = max(0.0, min(max_y, camera.height) - max(min_y, 0))
    return _FurnitureProjection(
        fully_framed=fully_framed,
        screen_ratio=clipped_width * clipped_height / (camera.width * camera.height),
    )


def _hero_facing_score(
    eye: Point2D,
    layout: FurnitureLayout,
    hero: FurnitureItem | None,
) -> float:
    if hero is None:
        return 0.0
    center = _world_center(layout, hero)
    distance = math.dist((eye.x, eye.y), (center.x, center.y))
    if distance < 1e-6:
        return -1.0
    to_eye = ((eye.x - center.x) / distance, (eye.y - center.y) / distance)
    theta = math.radians(hero.orientation_deg)
    return to_eye[0] * math.cos(theta) + to_eye[1] * math.sin(theta)


def _hero_occluded(
    eye: Point2D,
    layout: FurnitureLayout,
    hero: FurnitureItem | None,
) -> bool:
    if hero is None:
        return False
    target = _world_center(layout, hero)
    distance = math.dist((eye.x, eye.y), (target.x, target.y))
    samples = max(1, math.ceil(distance / 80.0))
    blockers = [
        item
        for item in layout.items
        if item.slot_id != hero.slot_id and item.height_mm >= 900
    ]
    for index in range(1, max(samples - 2, 1)):
        ratio = index / samples
        point = Point2D(
            eye.x + (target.x - eye.x) * ratio,
            eye.y + (target.y - eye.y) * ratio,
        )
        if any(point_in_polygon(point, _footprint(layout, item)) for item in blockers):
            return True
    return False


def _point_is_framed(
    camera: Camera,
    point: tuple[float, float, float],
    margin: float = 0.0,
) -> bool:
    camera_point = to_camera_space(point, camera, camera_basis(camera))
    if camera_point[2] <= 1e-6:
        return False
    x, y = project_camera_space(camera_point, camera)
    return (
        camera.width * margin <= x <= camera.width * (1 - margin)
        and camera.height * margin <= y <= camera.height * (1 - margin)
    )


def _longest_cyclic_run(values: list[bool]) -> int:
    if not values or not any(values):
        return 0
    doubled = values + values
    best = current = 0
    for value in doubled:
        current = current + 1 if value else 0
        best = min(len(values), max(best, current))
    return best


def _room_visibility(camera: Camera, room: RoomGeometry) -> tuple[float, float]:
    vertex_visible = [
        _point_is_framed(camera, (point.x / 1000, height, point.y / 1000))
        for point in room.polygon
        for height in (0.0, 2.8)
    ]
    envelope_ratio = sum(vertex_visible) / max(len(vertex_visible), 1)
    wall_visible = []
    for index, start in enumerate(room.polygon):
        end = room.polygon[(index + 1) % len(room.polygon)]
        wall_visible.append(
            all(
                _point_is_framed(camera, (point.x / 1000, height, point.y / 1000))
                for point in (start, end)
                for height in (0.0, 2.8)
            )
        )
    return (
        _longest_cyclic_run(wall_visible) / max(len(wall_visible), 1),
        envelope_ratio,
    )


def _window_framed_ratio(
    camera: Camera,
    model: SpatialModel,
    room: RoomGeometry,
) -> float:
    windows = [
        opening
        for opening in openings_for_room(room, model.openings)
        if opening.kind == "window"
    ]
    if not windows:
        return 0.0
    framed = 0
    for opening in windows:
        start, end = opening.points[0], opening.points[-1]
        midpoint = Point2D((start.x + end.x) / 2, (start.y + end.y) / 2)
        if _point_is_framed(camera, (midpoint.x / 1000, 1.2, midpoint.y / 1000)):
            framed += 1
    return framed / len(windows)


def _metrics(
    camera: Camera,
    room: RoomGeometry,
    model: SpatialModel,
    layout: FurnitureLayout,
    hero: FurnitureItem | None,
) -> CameraCompositionMetrics:
    projections = {
        item.slot_id: _projection(camera, layout, item) for item in layout.items
    }
    hero_projection = (
        projections[hero.slot_id]
        if hero is not None
        else _FurnitureProjection(False, 0.0)
    )
    total_area = sum(item.width_mm * item.depth_mm for item in layout.items)
    framed_area = sum(
        item.width_mm * item.depth_mm
        for item in layout.items
        if projections[item.slot_id].fully_framed
    )
    framed_count = sum(
        projections[item.slot_id].fully_framed for item in layout.items
    )
    eye = Point2D(camera.eye[0] * 1000, camera.eye[2] * 1000)
    target = Point2D(camera.target[0] * 1000, camera.target[2] * 1000)
    xs = [point.x for point in room.polygon]
    ys = [point.y for point in room.polygon]
    diagonal = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    continuous_wall, envelope = _room_visibility(camera, room)
    return CameraCompositionMetrics(
        hero_name=hero.name if hero is not None else None,
        hero_fully_framed=hero_projection.fully_framed,
        hero_screen_ratio=hero_projection.screen_ratio,
        hero_facing_score=_hero_facing_score(eye, layout, hero),
        hero_occluded=_hero_occluded(eye, layout, hero),
        furniture_area_framed_ratio=(
            framed_area / total_area if total_area > 0 else 1.0
        ),
        furniture_count_framed_ratio=(
            framed_count / len(layout.items) if layout.items else 1.0
        ),
        continuous_wall_ratio=continuous_wall,
        room_envelope_visible_ratio=envelope,
        depth_ratio=min(
            math.dist((eye.x, eye.y), (target.x, target.y)) / max(diagonal, 1.0),
            1.0,
        ),
        window_framed_ratio=_window_framed_ratio(camera, model, room),
        eye_wall_clearance_mm=distance_to_boundary(eye, room.polygon),
        eye_furniture_clearance_mm=_furniture_clearance(eye, layout),
    )


def _hero_comfortable(metrics: CameraCompositionMetrics) -> bool:
    if metrics.hero_name is None:
        return True
    return (
        metrics.hero_fully_framed
        and not metrics.hero_occluded
        and _HERO_MIN_SCREEN_RATIO
        <= metrics.hero_screen_ratio
        <= _HERO_MAX_SCREEN_RATIO
        and metrics.hero_facing_score >= -0.15
    )


def _rank(
    metrics: CameraCompositionMetrics,
    eye: Point2D,
    target: Point2D,
) -> tuple:
    hero_ratio_comfort = (
        1.0
        - abs(metrics.hero_screen_ratio - 0.24) / 0.24
        if metrics.hero_name is not None
        else 1.0
    )
    return (
        int(not metrics.hero_occluded),
        int(metrics.hero_fully_framed or metrics.hero_name is None),
        round(metrics.hero_facing_score, 4),
        round(max(hero_ratio_comfort, -2.0), 4),
        round(metrics.furniture_area_framed_ratio, 4),
        round(metrics.furniture_count_framed_ratio, 4),
        round(metrics.continuous_wall_ratio, 4),
        round(metrics.room_envelope_visible_ratio, 4),
        round(metrics.depth_ratio, 4),
        round(metrics.window_framed_ratio, 4),
        round(metrics.eye_wall_clearance_mm, 1),
        round(metrics.eye_furniture_clearance_mm, 1),
        -round(eye.x, 3),
        -round(eye.y, 3),
        -round(target.x, 3),
        -round(target.y, 3),
    )


def select_composed_camera(
    *,
    room: RoomGeometry,
    spatial_model: SpatialModel,
    layout: FurnitureLayout,
    width: int,
    height: int,
    eye_height: float = 1.5,
    fov_deg: float = 60.0,
    camera_xy: CameraXY | None = None,
) -> CameraSelection:
    obstacles = [
        *camera_obstacles_for_layout(layout),
        *structural_camera_obstacles(spatial_model, room),
    ]
    hero = _select_hero(room, layout.items)
    if camera_xy is not None:
        camera = _aim_camera_at_hero(
            camera_for_room(
                room,
                width,
                height,
                eye_height=eye_height,
                fov_deg=fov_deg,
                override_xy=camera_xy,
                obstacles=obstacles,
            ),
            hero,
        )
        return CameraSelection(
            camera=camera,
            reason_code="user_override",
            metrics=_metrics(camera, room, spatial_model, layout, hero),
        )

    interior, _ = _interior_grid_points(room.polygon)
    if not interior:
        raise CameraPlacementError(f"room {room.id} 没有可用内点")
    deepest_point, deepest = max(interior, key=lambda item: item[1])
    if layout.items:
        centers = [_world_center(layout, item) for item in layout.items]
        furniture_focus = Point2D(
            (min(point.x for point in centers) + max(point.x for point in centers)) / 2,
            (min(point.y for point in centers) + max(point.y for point in centers)) / 2,
        )
    else:
        furniture_focus = deepest_point
    hero_center = _world_center(layout, hero) if hero is not None else deepest_point
    focus = Point2D(
        hero_center.x * 0.5 + furniture_focus.x * 0.3 + deepest_point.x * 0.2,
        hero_center.y * 0.5 + furniture_focus.y * 0.3 + deepest_point.y * 0.2,
    )
    target_candidates = [
        point
        for point, _ in sorted(
            interior,
            key=lambda item: (
                math.dist((item[0].x, item[0].y), (focus.x, focus.y)),
                -item[1],
                item[0].x,
                item[0].y,
            ),
        )[:10]
    ]
    if deepest_point not in target_candidates:
        target_candidates.append(deepest_point)

    preferred_distance = (
        _BEDROOM_PREFERRED_DISTANCE_MM if _is_bedroom(room) else _PREFERRED_DISTANCE_MM
    )
    preferred_wall = min(_PREFERRED_WALL_CLEARANCE_MM, deepest * 0.8)
    relaxed_wall = min(_RELAXED_WALL_CLEARANCE_MM, deepest * 0.8)
    tiers: tuple[tuple[CameraSelectionReason, float, float, float], ...] = (
        (
            "optimal",
            preferred_wall,
            _PREFERRED_FURNITURE_CLEARANCE_MM,
            preferred_distance,
        ),
        (
            "preferred_distance_relaxed",
            preferred_wall,
            _PREFERRED_FURNITURE_CLEARANCE_MM,
            _MIN_DISTANCE_MM,
        ),
        (
            "furniture_clearance_relaxed",
            relaxed_wall,
            _RELAXED_FURNITURE_CLEARANCE_MM,
            _MIN_DISTANCE_MM,
        ),
    )
    best_fallback: tuple[
        tuple,
        Camera,
        CameraCompositionMetrics,
        Point2D,
        Point2D,
    ] | None = None
    for reason, wall_clearance, furniture_clearance, min_distance in tiers:
        scored: list[
            tuple[tuple, Camera, CameraCompositionMetrics, Point2D, Point2D]
        ] = []
        eye_candidates = [
            (eye, eye_clearance)
            for eye, eye_clearance in interior
            if eye_clearance >= wall_clearance
            and _furniture_clearance(eye, layout) >= furniture_clearance
        ]
        eye_candidates.sort(
            key=lambda item: (
                -math.dist((item[0].x, item[0].y), (focus.x, focus.y)),
                -item[1],
                item[0].x,
                item[0].y,
            )
        )
        for eye, _ in eye_candidates[:96]:
            for target in target_candidates:
                if math.dist((eye.x, eye.y), (target.x, target.y)) < min_distance:
                    continue
                camera_candidate: CameraXY = (
                    (eye.x, eye.y),
                    (target.x, target.y),
                )
                if (
                    validate_user_camera_xy(
                        camera_candidate,
                        room.polygon,
                        obstacles,
                    )
                    is not None
                ):
                    continue
                camera = _aim_camera_at_hero(
                    camera_for_room(
                        room,
                        width,
                        height,
                        eye_height=eye_height,
                        fov_deg=fov_deg,
                        override_xy=camera_candidate,
                        obstacles=obstacles,
                    ),
                    hero,
                )
                metrics = _metrics(camera, room, spatial_model, layout, hero)
                scored.append((_rank(metrics, eye, target), camera, metrics, eye, target))
        if not scored:
            continue
        comfortable = [entry for entry in scored if _hero_comfortable(entry[2])]
        if comfortable:
            _, camera, metrics, _, _ = max(
                comfortable,
                key=lambda entry: entry[0],
            )
            return CameraSelection(
                camera=camera,
                reason_code=reason,
                metrics=metrics,
            )
        tier_best = max(scored, key=lambda entry: entry[0])
        if best_fallback is None or tier_best[0] > best_fallback[0]:
            best_fallback = tier_best
    if best_fallback is not None:
        _, camera, metrics, _, _ = best_fallback
        return CameraSelection(
            camera=camera,
            reason_code="hero_framing_relaxed",
            metrics=metrics,
        )
    raise CameraPlacementError(
        f"room {room.id} 没有避开家具和结构件的安全机位"
    )


__all__ = [
    "CAMERA_COMPOSITION_VERSION",
    "NO_SAFE_CAMERA_REASON",
    "CameraCompositionMetrics",
    "CameraSelection",
    "CameraSelectionReason",
    "select_composed_camera",
]
