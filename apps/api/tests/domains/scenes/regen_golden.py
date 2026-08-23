"""重新生成 SceneSpec golden（layout_ruleset_version 升级后）。

用法: cd apps/api && uv run python tests/domains/scenes/regen_golden.py
仅在有意的 ruleset/结构变更后运行，并人工 review diff。
"""

from __future__ import annotations

from pathlib import Path

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    SpatialModel,
    WallGeometry,
)
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import canonical_json, content_hash
from tests.domains.scenes.conftest import (
    l_shaped_room,
    rect_room,
    rect_spatial_model,
    sample_layout,
)

ROOT = Path(__file__).parent / "golden"


def _write(name: str, spec) -> None:  # noqa: ANN001
    (ROOT / f"{name}.canonical.json").write_text(
        canonical_json(spec) + "\n", encoding="utf-8"
    )
    (ROOT / f"{name}.content_hash.txt").write_text(
        content_hash(spec) + "\n", encoding="utf-8"
    )
    print(f"regenerated {name}: hash={content_hash(spec)[:12]}")


def _rect() -> None:
    room = rect_room()
    model = rect_spatial_model(room=room)
    layout = sample_layout(room)
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-1",
        structure_hash="struct-hash-1",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        style_template_id="style-1",
        style_template_code="modern_minimal",
        style_prompt_config={"keywords": ["现代", "简约"], "mood": "明亮"},
    )
    _write("rect_room", build_scene_spec(inp))


def _l_room() -> None:
    room = l_shaped_room()
    walls = [
        WallGeometry(
            id=f"w{i}", curve_type="line",
            points=[room.polygon[i], room.polygon[(i + 1) % len(room.polygon)]],
            thickness=100.0,
        )
        for i in range(len(room.polygon))
    ]
    openings = [
        OpeningGeometry(
            id="door-l", kind="door",
            points=[Point2D(1000, 0), Point2D(1900, 0)],
            host_ids=["w0"],
        ),
        OpeningGeometry(
            id="window-l", kind="window",
            points=[Point2D(0, 2000), Point2D(0, 3500)],
            host_ids=["w5"],
        ),
    ]
    model = SpatialModel(
        rooms=[room], walls=walls, openings=openings, structural_elements=[],
    )
    layout = sample_layout(room)
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-l",
        structure_hash="struct-hash-1",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        camera_xy=((1000.0, 2500.0), (2500.0, 2500.0)),
    )
    _write("l_room", build_scene_spec(inp))


if __name__ == "__main__":
    _rect()
    _l_room()
