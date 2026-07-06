"""AI 渲染评测框架核心库(OPT1-9 / 方案 S4)。

纯函数集中于此(夹具加载、匹配集推导、打分表生成、汇总统计),CLI 壳只做 I/O。
零生产代码依赖方向:本库 import domain 的公开函数(相机/投影/开口归属/结构构建),
domain 不 import 本库——评测是旁路工具。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.domains.rendering.control_maps import (
    RoomGeometry,
    SpatialModel,
    SpatialModelBuilder,
    encode_rgb_png,
)
from app.domains.rendering.perspective import camera_for_room, project_point
from app.domains.rendering.room_openings import openings_for_room
from app.domains.rendering.structure_validation import structure_snapshot_source

# 匹配集最小投影阈值(四轮):开口投影宽度须 ≥ 画布长边此比例,滤除像素级/侧视窄开口
MIN_OPENING_WIDTH_FRAC = 0.02
# 身份字段:夹具结构性脱敏——这些键不得出现在夹具中(非事后擦除)
FORBIDDEN_FIXTURE_KEYS = frozenset(
    {"plan_id", "planId", "city", "community_name", "communityName", "address"}
)


@dataclass(frozen=True)
class VisibleOpening:
    id: str
    kind: str
    norm_x: float  # 归一化画幅位置 [0,1]
    norm_y: float
    orientation: str  # left | front | right(相机 forward 相对,屏幕水平三分)


def load_fixture(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def assert_fixture_desensitized(fixture: dict[str, Any]) -> None:
    """夹具不得携带户型身份字段(递归检查所有嵌套 dict 的键)。"""
    stack: list[Any] = [fixture]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if key in FORBIDDEN_FIXTURE_KEYS:
                    raise ValueError(f"fixture carries identity field: {key}")
                stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)


def fixture_to_spatial_model(fixture: dict[str, Any]) -> SpatialModel:
    """夹具四个几何字段 → SpatialModel,走生产同款 SpatialModelBuilder(控制链一致)。"""
    source = structure_snapshot_source(
        _FixtureStructure(
            rooms=fixture.get("rooms", []),
            walls=fixture.get("walls", []),
            openings=fixture.get("openings", []),
            element_mesh_summary=fixture.get("elements", []),
        )
    )
    return SpatialModelBuilder().build(source)


@dataclass(frozen=True)
class _FixtureStructure:
    rooms: list
    walls: list
    openings: list
    element_mesh_summary: list


def _orientation_from_x(norm_x: float) -> str:
    if norm_x < 1 / 3:
        return "left"
    if norm_x > 2 / 3:
        return "right"
    return "front"


def _opening_height_range(kind: str, ceiling_height: float) -> tuple[float, float]:
    # 镜像 perspective._opening_height_range,使匹配集与实际控制图绘制口径一致
    if kind == "window":
        return 0.9, min(2.2, ceiling_height)
    return 0.0, min(2.1, ceiling_height)


def visible_openings(
    model: SpatialModel,
    room: RoomGeometry,
    width: int,
    height: int,
    *,
    min_width_frac: float = MIN_OPENING_WIDTH_FRAC,
    ceiling_height: float = 2.8,
) -> list[VisibleOpening]:
    """控制图中机位可见的开口(评测匹配集)。确定性:相机(OPT1-12)+ 夹具 + 阈值全固定。

    单机位只见约 2~3 面墙——不得按房间全量开口算召回。逐开口:端点角均可投影、
    投影宽度 ≥ 阈值、中点在画幅内 → 计入,记归一化位置与屏幕方位。
    """
    camera = camera_for_room(room, width, height)
    long_edge = max(width, height)
    result: list[VisibleOpening] = []
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        low, high = _opening_height_range(opening.kind, ceiling_height)
        corners_3d = [
            (a.x / 1000, low, a.y / 1000),
            (b.x / 1000, low, b.y / 1000),
            (b.x / 1000, high, b.y / 1000),
            (a.x / 1000, high, a.y / 1000),
        ]
        projected = [project_point(corner, camera) for corner in corners_3d]
        if any(point is None for point in projected):
            continue  # 有角在相机背后 → 不完整,不计
        xs = [point[0] for point in projected]
        ys = [point[1] for point in projected]
        if (max(xs) - min(xs)) < min_width_frac * long_edge:
            continue  # 侧视/像素级窄开口,滤除
        mid_x = sum(xs) / len(xs)
        mid_y = sum(ys) / len(ys)
        if not (0 <= mid_x <= width and 0 <= mid_y <= height):
            continue  # 中点出画幅
        norm_x = mid_x / width
        norm_y = mid_y / height
        result.append(
            VisibleOpening(
                id=opening.id,
                kind=opening.kind,
                norm_x=round(norm_x, 4),
                norm_y=round(norm_y, 4),
                orientation=_orientation_from_x(norm_x),
            )
        )
    return result


# ---------------------------------------------------------------------------
# 打分表(逐开口 + 逐场景)——预填期望值,评分列留白
# ---------------------------------------------------------------------------

OPENING_SCORE_COLUMNS = [
    "fixture_alias", "room_id", "room_type", "repeat_index",
    "opening_id", "kind", "expected_orientation", "expected_norm_x", "expected_norm_y",
    "recalled_a", "orientation_ok_a", "observed_norm_x_a", "observed_norm_y_a",
    "recalled_b", "orientation_ok_b", "observed_norm_x_b", "observed_norm_y_b",
    "recalled_final", "orientation_ok_final", "observed_norm_x_final", "observed_norm_y_final",
]

SCENE_SCORE_COLUMNS = [
    "fixture_alias", "room_id", "room_type", "repeat_index",
    "false_generated_a", "fidelity_a", "aesthetics_a",
    "false_generated_b", "fidelity_b", "aesthetics_b",
    "false_generated_final", "fidelity_final", "aesthetics_final",
]


def opening_score_rows(
    fixture_alias: str,
    room: RoomGeometry,
    visible: list[VisibleOpening],
    repeat_index: int,
) -> list[dict[str, Any]]:
    return [
        {
            "fixture_alias": fixture_alias,
            "room_id": room.id,
            "room_type": room.room_type,
            "repeat_index": repeat_index,
            "opening_id": vo.id,
            "kind": vo.kind,
            "expected_orientation": vo.orientation,
            "expected_norm_x": vo.norm_x,
            "expected_norm_y": vo.norm_y,
        }
        for vo in visible
    ]


def scene_score_row(
    fixture_alias: str, room: RoomGeometry, repeat_index: int
) -> dict[str, Any]:
    return {
        "fixture_alias": fixture_alias,
        "room_id": room.id,
        "room_type": room.room_type,
        "repeat_index": repeat_index,
    }


# ---------------------------------------------------------------------------
# 汇总统计(读填好的行 + attempt 工程数据)
# ---------------------------------------------------------------------------


def _truthy(value: Any) -> bool:
    return str(value).strip() in {"1", "true", "True", "yes", "y"}


def _present(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def summarize_openings(opening_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """逐开口召回率/方位正确率/归一化位置误差(用仲裁后的 *_final 列)。"""
    total = len(opening_rows)
    recalled = [row for row in opening_rows if _truthy(row.get("recalled_final"))]
    oriented = [row for row in recalled if _truthy(row.get("orientation_ok_final"))]
    position_errors: list[float] = []
    for row in recalled:
        ox = row.get("observed_norm_x_final")
        oy = row.get("observed_norm_y_final")
        if _present(ox) and _present(oy):
            expected = (float(row["expected_norm_x"]), float(row["expected_norm_y"]))
            position_errors.append(math.dist(expected, (float(ox), float(oy))))
    return {
        "opening_count": total,
        "recall_rate": len(recalled) / total if total else 0.0,
        "orientation_accuracy": len(oriented) / len(recalled) if recalled else 0.0,
        "mean_position_error": (
            sum(position_errors) / len(position_errors) if position_errors else None
        ),
    }


def per_room_pass_rate(opening_rows: list[dict[str, Any]]) -> float:
    """逐房间通过率(门槛口径):(场景×重复)内可见开口全召回且方位正确的比例。"""
    scenes: dict[tuple, list[dict]] = {}
    for row in opening_rows:
        key = (row["fixture_alias"], row["room_id"], row["repeat_index"])
        scenes.setdefault(key, []).append(row)
    if not scenes:
        return 0.0
    passed = 0
    for rows in scenes.values():
        if all(
            _truthy(r.get("recalled_final")) and _truthy(r.get("orientation_ok_final"))
            for r in rows
        ):
            passed += 1
    return passed / len(scenes)


def recall_rate_volatility(opening_rows: list[dict[str, Any]]) -> dict[str, float]:
    """重复间召回率波动范围(S4:配置间比较须附波动)。"""
    by_repeat: dict[Any, list[dict]] = {}
    for row in opening_rows:
        by_repeat.setdefault(row["repeat_index"], []).append(row)
    rates = [summarize_openings(rows)["recall_rate"] for rows in by_repeat.values()]
    if not rates:
        return {"min": 0.0, "max": 0.0, "mean": 0.0}
    return {"min": min(rates), "max": max(rates), "mean": sum(rates) / len(rates)}


def disagreement_rows(
    rows: list[dict[str, Any]], columns: list[tuple[str, str]]
) -> list[dict[str, Any]]:
    """双评分员分歧行(a≠b),供人工仲裁。columns = [(col_a, col_b), ...]。"""
    flagged = []
    for row in rows:
        if any(
            str(row.get(col_a, "")).strip() != str(row.get(col_b, "")).strip()
            for col_a, col_b in columns
        ):
            flagged.append(row)
    return flagged


def _percentile(sorted_values: list[float], percentile: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = percentile / 100 * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return sorted_values[low]
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (rank - low)


def _attempt_cost(attempt: dict[str, Any]) -> float | None:
    price = attempt.get("unit_price_snapshot_json") or {}
    per_image = price.get("per_image") if isinstance(price, dict) else None
    if per_image is None:
        return None
    usage = attempt.get("usage_json") or {}
    count = usage.get("image_count", 1) if isinstance(usage, dict) else 1
    return float(per_image) * float(count)


def summarize_attempts(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """工程项:成功率 / P95 时长 / 单图成本(RenderAttempt 数据源)。"""
    total = len(attempts)
    succeeded = [a for a in attempts if a.get("status") == "SUCCEEDED"]
    durations = sorted(
        a["duration_ms"] for a in succeeded if a.get("duration_ms") is not None
    )
    costs = [c for a in succeeded if (c := _attempt_cost(a)) is not None]
    return {
        "attempt_count": total,
        "success_rate": len(succeeded) / total if total else 0.0,
        "p95_duration_ms": _percentile([float(d) for d in durations], 95),
        "mean_cost": sum(costs) / len(costs) if costs else None,
    }


# ---------------------------------------------------------------------------
# 跑批 runner(进程内直跑管线;正式跑批用真实适配器,fake 供框架自测/CI)
# ---------------------------------------------------------------------------


class LocalDirStorage:
    """把产物写到本地目录(pipeline 只调 put_bytes)。产物 git-ignore,不入库。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def put_bytes(self, path: str, content_type: str, data: bytes) -> Any:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

        @dataclass(frozen=True)
        class _Stored:
            path: str
            url: str
            content_type: str
            size_bytes: int

        return _Stored(str(path), target.as_uri(), content_type, len(data))


class FakeRenderer:
    """确定性占位图渲染器(框架自测/CI 用;正式跑批用真实模型)。"""

    def __init__(self, width: int = 1024, height: int = 1024) -> None:
        self.width = width
        self.height = height

    def render_scene(self, request: Any) -> Any:
        from app.integrations.ai_render.base import AiRenderResult

        raw = bytearray()
        for _ in range(self.height):
            raw.append(0)  # PNG 每行前置 filter 字节
            raw.extend(b"\x80\x80\x80" * self.width)
        return AiRenderResult(
            image_url=f"fake://images/{request.scene_id}",
            image_bytes=encode_rgb_png(self.width, self.height, bytes(raw)),
            mime_type="image/png",
            width=self.width,
            height=self.height,
            provider_request_id=f"fake-{request.scene_id}",
            usage_json={"image_count": 1},
        )


@dataclass(frozen=True)
class RunResult:
    attempts: list[dict[str, Any]]
    opening_rows: list[dict[str, Any]]
    scene_rows: list[dict[str, Any]]


def run_eval_batch(
    fixtures: list[dict[str, Any]],
    renderer: Any,
    storage: Any,
    *,
    repeats: int = 1,
    width: int = 1280,
    height: int = 1280,
    model_snapshot: dict[str, Any] | None = None,
) -> RunResult:
    """逐夹具 × 重复直跑 RenderPipeline,汇出 attempts + 打分表行。

    每 (夹具, 重复) 建独立 job(重试语义下同一 SUCCEEDED 场景不重跑,故按重复分 job)。
    quality_checker 不挂——评测要模型原始产出。
    """
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import models as db_models
    from app.db.base import Base
    from app.domains.rendering.pipeline import RenderPipeline

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()

    attempts: list[dict[str, Any]] = []
    opening_rows: list[dict[str, Any]] = []
    scene_rows: list[dict[str, Any]] = []
    try:
        style = db_models.StyleTemplate(
            id="eval-style", code="modern_minimal", name="现代简约",
            description="eval", enabled=True, prompt_config={},
        )
        floorplan = db_models.FloorPlanSnapshot(
            id="eval-fp", source_plan_id="eval", city="eval", community_name="eval",
            name="eval", area_square_meters=0, room_summary="eval",
        )
        session.add_all(
            [style, floorplan, db_models.User(id="eval", openid="eval-openid")]
        )
        session.commit()

        for fixture in fixtures:
            alias = fixture["alias"]
            model = fixture_to_spatial_model(fixture)
            for repeat in range(repeats):
                job_id = f"{alias}-r{repeat}"
                _seed_eval_job(session, db_models, fixture, model, job_id, style.id)
                RenderPipeline(
                    db_session=session,
                    renderer=renderer,
                    storage=storage,
                    control_image_size=(width, height),
                    model_snapshot=model_snapshot,
                ).run(job_id)

                for room in model.rooms:
                    visible = visible_openings(model, room, width, height)
                    opening_rows.extend(
                        opening_score_rows(alias, room, visible, repeat)
                    )
                    scene_rows.append(scene_score_row(alias, room, repeat))

        for attempt in session.scalars(select(db_models.RenderAttempt)).all():
            attempts.append(
                {
                    "status": attempt.status,
                    "duration_ms": attempt.duration_ms,
                    "usage_json": attempt.usage_json,
                    "unit_price_snapshot_json": attempt.unit_price_snapshot_json,
                }
            )
    finally:
        session.close()
        engine.dispose()

    return RunResult(attempts=attempts, opening_rows=opening_rows, scene_rows=scene_rows)


def _seed_eval_job(session, db_models, fixture, model, job_id, style_id) -> None:
    from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus

    structure = db_models.StructureSnapshot(
        id=f"struct-{job_id}",
        floor_plan_snapshot_id="eval-fp",
        rooms=fixture.get("rooms", []),
        walls=fixture.get("walls", []),
        openings=fixture.get("openings", []),
        element_mesh_summary=fixture.get("elements", []),
    )
    job = db_models.RenderJob(
        id=job_id, tenant_id="eval", user_id="eval",
        structure_snapshot_id=structure.id, style_template_id=style_id,
        status=RenderJobStatus.QUEUED.value,
    )
    session.add_all([structure, job])
    for index, room in enumerate(model.rooms):
        session.add(
            db_models.RenderScene(
                id=f"{job_id}-s{index}",
                render_job_id=job_id,
                room_type=room.room_type or room.name or f"room-{index}",
                structure_room_id=room.id,
                status=RenderSceneStatus.PENDING.value,
            )
        )
    session.commit()
