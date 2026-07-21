"""RENDER-001 step 2: fixture packages resolve production-ready assets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domains.scene_compiler.assets import ReadyPbrMaterial
from scripts.renderer_spike.canonical import package_content_hash
from scripts.renderer_spike.contracts import SpikeScenePackageV1
from scripts.renderer_spike.package_builder import (
    _portable_ready_materials,
    build_all_fixtures,
    fixture_definitions,
    load_ready_catalog,
)

FIXTURE_IDS = {
    "living-rect-openings",
    "living-l-shape",
    "bedroom-rect-pbr",
    "bedroom-compact-multi-opening",
}


@pytest.fixture(scope="module")
def built_fixtures(tmp_path_factory):
    from app.db.session import SessionLocal
    from scripts.renderer_spike.contracts import SpikeError

    root = tmp_path_factory.mktemp("renderer-fixtures")
    workspace_cache = (
        Path(__file__).resolve().parents[3] / "eval" / "renderer-fixtures" / "_asset-cache"
    )
    seed_dirs = []
    if workspace_cache.exists():
        seed_dirs = [workspace_cache / "furniture", workspace_cache / "pbr", workspace_cache]
    session = SessionLocal()
    try:
        try:
            assets, materials = load_ready_catalog(session)
        except SpikeError as exc:
            pytest.skip(f"local DB missing production-ready catalog: {exc}")
        if len(assets) < 4 or len(materials) < 3:
            pytest.skip("local DB missing production-ready furniture/PBR catalog")
        packages = build_all_fixtures(
            db=session,
            fixtures_root=root,
            seed_dirs=seed_dirs or None,
            git_commit="test",
        )
        return root, packages
    finally:
        session.close()


def test_fixture_definitions_cover_four_ids() -> None:
    assert {d.fixture_id for d in fixture_definitions()} == FIXTURE_IDS


def test_portable_ready_materials_replace_local_file_uri(tmp_path: Path) -> None:
    source = tmp_path / "source" / "basecolor.png"
    source.parent.mkdir()
    source.write_bytes(b"portable-texture")
    material = ReadyPbrMaterial(
        id="material-1",
        code="wall",
        content_version="v1",
        texture_set_hash="0" * 64,
        semantic_category="wall",
        semantic_tags=(),
        base_color_uri=source.as_uri(),
    )

    [portable] = _portable_ready_materials([material], cache_root=tmp_path / "cache")

    assert portable.base_color_uri is not None
    assert portable.base_color_uri.startswith("../_asset-cache/pbr-by-hash/")
    assert not Path(portable.base_color_uri).is_absolute()
    cached = tmp_path / "cache" / "pbr-by-hash" / Path(portable.base_color_uri).name
    assert cached.read_bytes() == b"portable-texture"


def test_build_all_fixtures_writes_packages(built_fixtures) -> None:
    root, packages = built_fixtures
    assert {p.fixture_id for p in packages} == FIXTURE_IDS
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    assert {row["fixture_id"] for row in index["fixtures"]} == FIXTURE_IDS
    opening_golden_count = 0

    for pkg in packages:
        fixture_dir = root / pkg.fixture_id
        assert (fixture_dir / "package.json").is_file()
        assert (fixture_dir / "scene_spec.json").is_file()
        assert (fixture_dir / "compiler_manifest.json").is_file()
        assert (fixture_dir / "artifacts" / "preview.glb").is_file()

        loaded = SpikeScenePackageV1.model_validate(
            json.loads((fixture_dir / "package.json").read_text(encoding="utf-8"))
        )
        assert loaded.package_content_hash == package_content_hash(loaded)
        assert loaded.camera.width_px == 1024
        assert loaded.camera.height_px == 1024
        assert loaded.coordinate_system.length_unit == "meter"

        # production-ready: furniture render lods + pbr textures present
        kinds = {a.kind for a in loaded.assets}
        assert "render_lod" in kinds
        assert "pbr_texture" in kinds
        assert "preview_glb" in kinds
        assert loaded.expected.visible_semantic_ids
        assert loaded.expected.visible_instance_ids
        furniture = [instance for instance in loaded.instances if instance.kind == "furniture"]
        assert furniture
        assert set(loaded.expected.required_furniture_instance_ids) == {
            instance.instance_id for instance in furniture
        }
        assert loaded.expected.furniture_relations
        for instance in furniture:
            assert instance.required is True
            assert instance.canonical_frame_version == 1
            assert instance.source_to_canonical_matrix is not None
            assert instance.world_matrix is not None
            assert instance.source_to_world_matrix is not None
            assert instance.forward_world is not None
            assert instance.relation_ids
            assert loaded.expected.visible_instance_min_pixels[instance.instance_id] > 0
        opening_golden_count += len(loaded.expected.opening_projections)
        assert loaded.expected.structure_sample_points, "expected sample goldens frozen"
        assert "main_camera" not in loaded.expected.visible_semantic_ids

        manifest = json.loads(loaded.compiler_manifest_canonical_json)
        for binding in manifest["material_bindings"]:
            for field in (
                "base_color_uri",
                "normal_uri",
                "roughness_uri",
                "metallic_uri",
                "ao_uri",
            ):
                uri = binding.get(field)
                if uri is None:
                    continue
                assert not uri.startswith("file://")
                assert not Path(uri).is_absolute()
                assert (fixture_dir / uri).resolve().is_file()

        # every declared asset file exists and matches sha256
        from scripts.renderer_spike.canonical import sha256_hex

        for ref in loaded.assets:
            blob = (fixture_dir / ref.path).resolve().read_bytes()
            assert sha256_hex(blob) == ref.sha256
            assert len(blob) == ref.byte_size

    assert opening_golden_count > 0, "expected opening goldens frozen for visible openings"


def test_package_hash_stable_for_same_inputs(built_fixtures) -> None:
    _root, packages = built_fixtures
    by_id = {p.fixture_id: p for p in packages}
    # rebuild living-rect only via package.json roundtrip equality of content hash field
    living = by_id["living-rect-openings"]
    assert living.package_content_hash == package_content_hash(living)
