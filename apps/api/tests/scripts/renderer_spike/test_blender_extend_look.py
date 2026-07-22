"""RENDER-001 EXTEND: Blender look-pass staging (LOD + full PBR maps)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.renderer_spike.blender_adapter import BlenderSceneRendererAdapter
from scripts.renderer_spike.runner import load_fixture_package

FIXTURES_ROOT = Path(__file__).resolve().parents[3] / "eval" / "renderer-fixtures"


@pytest.mark.parametrize(
    "fixture_id",
    [
        "living-rect-openings",
        "bedroom-rect-pbr",
        "bedroom-compact-multi-opening",
        "living-l-shape",
    ],
)
def test_stage_job_includes_lod_and_pbr_maps(fixture_id: str, tmp_path: Path) -> None:
    if not (FIXTURES_ROOT / fixture_id / "package.json").is_file():
        pytest.skip("fixtures missing")
    if not (FIXTURES_ROOT / fixture_id / "artifacts" / "preview.glb").is_file():
        pytest.skip("renderer fixture binary assets are unavailable")
    package = load_fixture_package(FIXTURES_ROOT, fixture_id)
    adapter = BlenderSceneRendererAdapter(fixtures_root=FIXTURES_ROOT)
    job_path = adapter._stage_job(package, tmp_path / fixture_id)
    job = json.loads(job_path.read_text(encoding="utf-8"))

    assert job.get("look_pass") == "extend_v9_furniture_authority"
    assert job.get("enable_furniture_lod") is True
    ceiling = job.get("synthetic_ceiling") or {}
    assert ceiling["semantic_id"].endswith(":ceiling")
    assert ceiling["instance_id"].startswith("ceiling:")
    assert ceiling["height_m"] == pytest.approx(2.8)
    assert job["semantic_id_to_code"][ceiling["semantic_id"]] > 0
    assert job["instance_id_to_code"][ceiling["instance_id"]] > 0
    maps = job.get("pbr_maps_by_kind") or {}
    assert "floor" in maps and maps["floor"].get("basecolor")
    assert "wall_solid" in maps and maps["wall_solid"].get("basecolor")
    assert "ceiling" in maps and maps["ceiling"].get("basecolor")
    # Wall plaster pack includes a normal map in fixtures.
    assert maps["wall_solid"].get("normal")

    furniture = [row for row in job["instances"] if row["kind"] == "furniture"]
    assert furniture
    # The frozen matrices are the only furniture transform authority reaching the
    # driver. It must not reconstruct orientation or dimensions from the LOD AABB.
    for row in furniture:
        assert row.get("canonical_frame_version") == 1
        assert len(row.get("source_to_canonical_matrix") or []) == 16
        assert len(row.get("world_matrix") or []) == 16
        assert len(row.get("source_to_world_matrix") or []) == 16
        assert len(row.get("forward_world") or []) == 3
    staged = [row for row in furniture if row.get("asset_path")]
    assert staged, "expected at least one furniture render_lod staged"
    for row in staged:
        assert Path(row["asset_path"]).is_file()
