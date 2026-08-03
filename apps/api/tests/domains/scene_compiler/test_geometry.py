from app.domains.scene_compiler.geometry import build_wall_solids_and_openings
from app.domains.scenes.schemas import PlanPointMm, SceneWall


def test_missing_wall_thickness_uses_shared_240mm_fallback() -> None:
    wall = SceneWall(
        id="wall-missing-thickness",
        curve_type="line",
        points=[PlanPointMm(x=0, y=0), PlanPointMm(x=3000, y=0)],
        thickness_mm=None,
    )

    solids, openings, issues = build_wall_solids_and_openings(
        walls=[wall],
        openings=[],
        wall_height_mm=2800,
    )

    assert openings == []
    assert issues == []
    assert len(solids) == 1
    assert solids[0].thickness_mm == 240.0
