"""QUALITY-001: verify production gate with fixed fixture scene specs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domains.rendering.pbr_quality import (
    QualityGateResult,
    default_quality_config,
    run_pre_render_gate,
)
from app.domains.scene_compiler.assets import (
    ReadyDesignAsset,
    ReadyLod,
    ReadyPbrMaterial,
)
from app.domains.scene_compiler.compiler import (
    compile_render_scene_package,
)
from app.domains.scenes.schemas import SceneSpecV1
from app.integrations.scene_renderer.canonical import sha256_hex

FIXTURES_ROOT = Path("eval/renderer-fixtures")
FIXTURE_IDS = [
    "bedroom-rect-pbr",
    "bedroom-compact-multi-opening",
    "living-rect-openings",
    "living-l-shape",
]

_IDENTITY = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)
_BOUNDS = {
    "min_m": {"x": -0.5, "y": 0.0, "z": -0.3},
    "max_m": {"x": 0.5, "y": 0.8, "z": 0.3},
}


def _ready_asset(
    asset_id: str, slot_id: str
) -> ReadyDesignAsset:
    blob = f"{asset_id}:render:glb".encode()
    return ReadyDesignAsset(
        id=asset_id,
        code=slot_id,
        content_version="v1",
        semantic_category="generic",
        width_mm=1000,
        depth_mm=600,
        height_mm=800,
        default_orientation_deg=0,
        preview_lod=ReadyLod(
            id=f"{asset_id}-preview",
            purpose="preview",
            uri=f"assets/{asset_id}/preview.glb",
            content_hash=sha256_hex(blob),
            content_version="v1",
            format="glb",
            byte_size=len(blob),
            license_id="internal",
            quality_version="v1",
        ),
        render_lod=ReadyLod(
            id=f"{asset_id}-render",
            purpose="render",
            uri=f"assets/{asset_id}/render.glb",
            content_hash=sha256_hex(blob),
            content_version="v1",
            format="glb",
            byte_size=len(blob),
            license_id="internal",
            quality_version="v1",
        ),
        canonical_frame_version=1,
        source_to_canonical_matrix=_IDENTITY,
        canonical_bounds=_BOUNDS,
        canonical_forward_axis="+Z",
    )


def _ready_materials() -> list[ReadyPbrMaterial]:
    blob = b"generic-texture"
    return [
        ReadyPbrMaterial(
            id=f"mat-{slot}",
            code=f"generic-{slot}",
            content_version="v1",
            texture_set_hash=sha256_hex(
                f"texset-{slot}".encode()
            ),
            semantic_category=slot,
            semantic_tags=(),
            base_color_uri=f"materials/{slot}/base.png",
            render_params={
                "texture_files": {
                    "base_color": {
                        "object_path": (
                            f"materials/{slot}/base.png"
                        ),
                        "sha256": sha256_hex(blob),
                        "byte_size": len(blob),
                        "content_type": "image/png",
                        "license_id": "internal",
                        "quality_version": "v1",
                    }
                }
            },
            physical_width_mm=1000,
            physical_height_mm=1000,
        )
        for slot in ("floor", "wall", "ceiling")
    ]


def _load_spec(fixture_id: str) -> SceneSpecV1:
    path = FIXTURES_ROOT / fixture_id / "scene_spec.json"
    return SceneSpecV1(**json.loads(path.read_text()))


def _compile_fixture(fixture_id: str):
    spec = _load_spec(fixture_id)
    assets = [
        _ready_asset(
            item.asset_id, item.slot_id
        )
        for item in spec.design.furniture_instances
        if item.asset_id
    ]
    return compile_render_scene_package(
        spec,
        tenant_id="tenant-fixture",
        render_job_id="job-fixture",
        render_scene_id=f"scene-{fixture_id}",
        scene_spec_snapshot_id=f"snap-{fixture_id}",
        render_artifact_id=f"art-{fixture_id}",
        render_glb_object_path=f"compiled/{fixture_id}/render.glb",
        render_manifest_object_path=(
            f"compiled/{fixture_id}/render-package.json"
        ),
        ready_assets=assets,
        ready_materials=_ready_materials(),
    )


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_fixture_compiles_with_quality_expectations(
    fixture_id: str,
) -> None:
    """Each fixture compiles to a V2 package with quality expectations."""
    result = _compile_fixture(fixture_id)
    pkg = result.package

    assert pkg.schema_version == 2
    assert (
        pkg.expected.quality_expectation_version
        == "quality-expectation-v1"
    )
    # Required furniture must have min pixel thresholds
    for iid in pkg.expected.required_furniture_instance_ids:
        assert iid in pkg.expected.visible_instance_min_pixels
        assert pkg.expected.visible_instance_min_pixels[iid] >= 16
    if fixture_id == "living-l-shape":
        key_position = pkg.lighting.lights[0]["position_world"]
        x = key_position["x"]
        z = key_position["z"]
        assert (0.0 < x < 6.0 and 0.0 < z < 3.0) or (
            0.0 < x < 3.0 and 3.0 < z < 5.0
        )


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_fixture_passes_pre_render_gate(fixture_id: str) -> None:
    """Each fixture passes the production pre-render gate."""
    result = _compile_fixture(fixture_id)
    config = default_quality_config()
    gate = QualityGateResult()
    run_pre_render_gate(
        package=result.package,
        config=config,
        result=gate,
    )
    fails = [
        c for c in gate.checks if c.status == "fail"
    ]
    assert not fails, (
        f"pre-render gate failed for {fixture_id}: "
        + "; ".join(
            f"{c.check_id}:{c.issue_code}:{c.message}"
            for c in fails
        )
    )


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_fixture_package_hash_deterministic(
    fixture_id: str,
) -> None:
    """Same fixture compiles to the same package hash."""
    a = _compile_fixture(fixture_id)
    b = _compile_fixture(fixture_id)
    assert a.package_content_hash == b.package_content_hash


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_fixture_package_persisted_and_audited(
    fixture_id: str, tmp_path: Path,
) -> None:
    """Compile fixture, persist V2 package, audit canonical/hash/URI/license."""
    result = _compile_fixture(fixture_id)

    # Persist stamped package (deserializable, with hash values)
    pkg_path = tmp_path / f"{fixture_id}-package-v2.json"
    stamped = result.stamped_package_json
    pkg_path.write_text(stamped, encoding="utf-8")
    assert pkg_path.exists()

    # Verify roundtrip: stamped JSON → model → valid
    from app.integrations.scene_renderer.base import (
        RenderScenePackageV1,
    )

    stored_bytes = pkg_path.read_bytes()
    reloaded = RenderScenePackageV1.model_validate_json(
        stored_bytes
    )
    assert reloaded.schema_version == 2
    assert reloaded.package_content_hash is not None

    # Verify physical integrity: byte_size and logical hash
    assert reloaded.manifest_object.byte_size == len(stored_bytes)
    from app.domains.scene_compiler.compiler import (
        package_content_hash as _pkg_hash,
    )

    assert _pkg_hash(reloaded) == reloaded.manifest_object.sha256

    # Verify all object paths are relative (no signed URLs)
    for ref in reloaded.assets:
        assert "://" not in ref.object_path
        assert not ref.object_path.startswith("/")
    assert "://" not in reloaded.render_glb.object_path

    # Verify license info on render LODs
    for inst in reloaded.instances:
        if inst.kind == "furniture" and inst.required:
            assert inst.asset_file is not None
            assert inst.asset_file.license_id is not None

    # Verify quality expectations survived roundtrip
    assert reloaded.expected.quality_expectation_version == (
        "quality-expectation-v1"
    )


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_checked_in_v2_package_matches_real_fixture_builder(
    fixture_id: str,
) -> None:
    """Checked-in V2 packages must match the real cached assets and compiler."""
    cache_dir = FIXTURES_ROOT / "_asset-cache"
    if not (cache_dir / "furniture-notices.json").is_file():
        pytest.skip("renderer fixture binary asset cache is unavailable")
    from scripts.run_quality_001_blender_acceptance import (
        build_fixture_package,
    )

    compiled, _local_inputs = build_fixture_package(fixture_id)
    checked_in = FIXTURES_ROOT / fixture_id / "package-v2.json"

    assert compiled.package.material_slots["wall"].texture_set_hash == (
        compiled.package.material_slots["ceiling"].texture_set_hash
    )
    assert compiled.package.material_slots["wall"].render_params["material_usage"] == (
        "white_latex_wall"
    )
    assert compiled.package.material_slots["wall"].render_params["surface_preset"] == (
        "white_latex"
    )
    assert compiled.package.material_slots["wall"].render_params["metallic_factor"] == 0.0
    assert compiled.package.material_slots["wall"].render_params["roughness_factor"] == (
        0.72
    )
    assert checked_in.read_text(encoding="utf-8") == (
        compiled.stamped_package_json
    )


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_fixture_passes_post_render_gate(
    fixture_id: str,
) -> None:
    """Each fixture passes the production post-render gate
    when rendered through the fake adapter."""
    from pathlib import Path as _Path

    from app.domains.rendering.pbr_quality import (
        run_post_render_gate,
    )
    from app.integrations.scene_renderer.fake import (
        FakeSceneRendererAdapter,
    )

    result = _compile_fixture(fixture_id)
    adapter = FakeSceneRendererAdapter()
    bundle = adapter.render(
        result.package,
        _Path("/tmp/fixture-test"),
        30.0,
        run_id=f"fixture-{fixture_id}",
    )
    config = default_quality_config()
    gate = QualityGateResult()
    run_post_render_gate(
        package=result.package,
        bundle=bundle,
        config=config,
        result=gate,
    )
    fails = [
        c for c in gate.checks if c.status == "fail"
    ]
    assert not fails, (
        f"post-render gate failed for {fixture_id}: "
        + "; ".join(
            f"{c.check_id}:{c.issue_code}:{c.message}"
            for c in fails
        )
    )
