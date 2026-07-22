"""Unit tests for Sketchfab PBR material promotion script.

Tests cover glTF PBR factor extraction and texture metadata building.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase


def test_default_pack_contains_semantically_correct_white_latex_wall() -> None:
    from scripts.promote_sketchfab_pbr_materials import DEFAULT_PACK

    material = next(
        item for item in DEFAULT_PACK if item["code"] == "skfb_white_latex_wall"
    )
    assert material["semantic_category"] == "wall"
    assert material["glb"] == "white_plaster_ceiling.glb"
    assert material["name"] == "白色乳胶漆墙面"
    assert material["render_params_overrides"] == {
        "surface_preset": "white_latex",
        "base_color_factor": [0.92, 0.92, 0.90, 1.0],
        "metallic_factor": 0.0,
        "roughness_factor": 0.72,
    }


@pytest.fixture
def db_session() -> Session:
    """Create an in-memory SQLite database for testing."""
    engine = create_engine("sqlite:///:memory:")

    def _fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    event.listen(engine, "connect", _fk)
    _AuditedBase.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _make_minimal_glb(
    *,
    base_color_factor: list[float] | None = None,
    metallic_factor: float | None = None,
    roughness_factor: float | None = None,
    normal_scale: float | None = None,
    ao_strength: float | None = None,
    has_mr_texture: bool = True,
    has_normal_texture: bool = False,
    has_ao_texture: bool = False,
) -> bytes:
    """Create a minimal valid GLB with PBR material for testing."""
    # Create a 1x1 red PNG for base color
    def make_png() -> bytes:
        # Minimal 1x1 red PNG
        raw = b"\x00\xff\x00\x00\xff"  # filter byte + RGBA
        compressed = zlib.compress(raw, level=1)

        def chunk(kind: bytes, payload: bytes) -> bytes:
            return (
                struct.pack(">I", len(payload))
                + kind
                + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
            )

        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", compressed)
            + chunk(b"IEND", b"")
        )

    png_data = make_png()

    # Build glTF JSON
    pbr: dict = {
        # baseColorTexture is required by the promotion script
        "baseColorTexture": {"index": 0},
    }
    if base_color_factor is not None:
        pbr["baseColorFactor"] = base_color_factor
    if metallic_factor is not None:
        pbr["metallicFactor"] = metallic_factor
    if roughness_factor is not None:
        pbr["roughnessFactor"] = roughness_factor

    material: dict = {"pbrMetallicRoughness": pbr}

    images = [{"mimeType": "image/png", "bufferView": 0}]
    textures = [{"source": 0}]
    buffer_views = [{"buffer": 0, "byteOffset": 0, "byteLength": len(png_data)}]

    # Add textures based on flags (all use texture index 0 for simplicity)
    if has_mr_texture:
        pbr["metallicRoughnessTexture"] = {"index": 0}
    if has_normal_texture:
        material["normalTexture"] = {"index": 0}
        if normal_scale is not None:
            material["normalTexture"]["scale"] = normal_scale
    if has_ao_texture:
        material["occlusionTexture"] = {"index": 0}
        if ao_strength is not None:
            material["occlusionTexture"]["strength"] = ao_strength

    gltf = {
        "asset": {
            "version": "2.0",
            "extras": {
                "license": "CC-BY-4.0",
                "source": "https://example.com/test",
                "author": "Test Author",
            },
        },
        "materials": [material],
        "images": images,
        "textures": textures,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(png_data)}],
    }

    import json

    json_bytes = json.dumps(gltf).encode("utf-8")
    while len(json_bytes) % 4:
        json_bytes += b" "

    # Build GLB
    total = 12 + 8 + len(json_bytes) + 8 + len(png_data)
    header = struct.pack("<III", 0x46546C67, 2, total)  # glTF magic
    json_chunk = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    bin_chunk = struct.pack("<II", len(png_data), 0x004E4942) + png_data

    return header + json_chunk + bin_chunk


class TestPbrFactorExtraction:
    """Test glTF PBR factor extraction from promotion script."""

    def test_default_factors_when_not_specified(self, tmp_path: Path) -> None:
        """When factors are not specified, defaults should be used."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb()
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        # Default factors per glTF spec
        assert maps["_base_color_factor"] == [1.0, 1.0, 1.0, 1.0]
        assert maps["_metallic_factor"] == 1.0
        assert maps["_roughness_factor"] == 1.0
        assert maps["_normal_scale"] == 1.0
        assert maps["_ao_strength"] == 1.0

    def test_custom_base_color_factor(self, tmp_path: Path) -> None:
        """Custom baseColorFactor should be extracted."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(base_color_factor=[0.5, 0.6, 0.7, 1.0])
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        assert maps["_base_color_factor"] == [0.5, 0.6, 0.7, 1.0]

    def test_custom_metallic_factor(self, tmp_path: Path) -> None:
        """Custom metallicFactor should be extracted."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(metallic_factor=0.0)
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        assert maps["_metallic_factor"] == 0.0

    def test_custom_roughness_factor(self, tmp_path: Path) -> None:
        """Custom roughnessFactor should be extracted."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(roughness_factor=0.6)
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        assert maps["_roughness_factor"] == 0.6

    def test_custom_normal_scale(self, tmp_path: Path) -> None:
        """Custom normalTexture.scale should be extracted."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(has_normal_texture=True, normal_scale=0.5)
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        assert maps["_normal_scale"] == 0.5

    def test_custom_ao_strength(self, tmp_path: Path) -> None:
        """Custom occlusionTexture.strength should be extracted."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(has_ao_texture=True, ao_strength=0.8)
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        assert maps["_ao_strength"] == 0.8

    def test_no_ao_when_occlusion_texture_missing(self, tmp_path: Path) -> None:
        """When occlusionTexture is not defined, AO should be None (not inferred from MR)."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(has_mr_texture=True, has_ao_texture=False)
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        # Per glTF spec: no occlusionTexture = no AO
        assert maps["ao_uri"] is None
        assert maps["_ao_data"] == (None, None)

    def test_all_factors_combined(self, tmp_path: Path) -> None:
        """All custom factors should be extracted together."""
        from scripts.promote_sketchfab_pbr_materials import extract_material_maps

        glb_data = _make_minimal_glb(
            base_color_factor=[0.8, 0.7, 0.6, 1.0],
            metallic_factor=0.0,
            roughness_factor=0.9,
            has_normal_texture=True,
            normal_scale=1.5,
            has_ao_texture=True,
            ao_strength=0.7,
        )
        glb_path = tmp_path / "test.glb"
        glb_path.write_bytes(glb_data)
        out_dir = tmp_path / "out"

        maps = extract_material_maps(glb_path, out_dir, storage=None, tenant_id="test")

        assert maps["_base_color_factor"] == [0.8, 0.7, 0.6, 1.0]
        assert maps["_metallic_factor"] == 0.0
        assert maps["_roughness_factor"] == 0.9
        assert maps["_normal_scale"] == 1.5
        assert maps["_ao_strength"] == 0.7


class TestTextureSetHash:
    """Test texture set hash computation."""

    def test_hash_uses_raw_bytes_not_uris(self) -> None:
        """Hash should use raw bytes from raw_data, not try to read URIs."""
        from scripts.promote_sketchfab_pbr_materials import _texture_set_hash

        raw_data = {
            "_base_color_data": (b"test-base-color", "image/png"),
            "_normal_data": (b"test-normal", "image/png"),
            "_metallic_roughness_data": (b"test-mr", "image/png"),
            "_ao_data": (b"test-ao", "image/png"),
        }
        uris = [
            "pbr-materials/test/base.png",
            "pbr-materials/test/normal.png",
            "pbr-materials/test/mr.png",
            "pbr-materials/test/mr.png",  # metallic same as roughness
            "pbr-materials/test/ao.png",
        ]

        # Should not raise FileNotFoundError
        result = _texture_set_hash(uris, raw_data=raw_data)
        assert len(result) == 64  # SHA-256 hex

    def test_hash_deterministic(self) -> None:
        """Same inputs should produce same hash."""
        from scripts.promote_sketchfab_pbr_materials import _texture_set_hash

        raw_data = {
            "_base_color_data": (b"test", "image/png"),
        }
        uris = ["pbr-materials/test/base.png", None, None, None, None]

        hash1 = _texture_set_hash(uris, raw_data=raw_data)
        hash2 = _texture_set_hash(uris, raw_data=raw_data)
        assert hash1 == hash2


class FakeStorage:
    """Fake object storage for testing promote_one."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def put_bytes(self, path: str, content_type: str, data: bytes) -> None:
        self.objects[path] = data


class TestPromoteOneIntegration:
    """Integration tests that call promote_one and verify persisted state.

    These tests use real GLB files, fake storage, and test database
    to verify the complete promotion chain.
    """

    def test_promote_one_persists_all_factors(
        self, db_session, tmp_path: Path
    ) -> None:
        """promote_one should persist all glTF PBR factors to render_params_json.

        This test creates a real GLB with custom factors, calls promote_one,
        and verifies the database contains the correct factors.
        If promote_one stops writing factors, this test will fail.
        """
        from sqlalchemy import select

        from app.domains.design_assets.models import PbrMaterialAsset
        from scripts.promote_sketchfab_pbr_materials import promote_one

        # Create GLB with custom factors
        glb_data = _make_minimal_glb(
            base_color_factor=[0.8, 0.7, 0.6, 1.0],
            metallic_factor=0.0,
            roughness_factor=0.9,
            has_normal_texture=True,
            normal_scale=1.5,
            has_ao_texture=True,
            ao_strength=0.7,
        )

        # Set up directories
        downloads_dir = tmp_path / "downloads"
        downloads_dir.mkdir()
        glb_path = downloads_dir / "test_material.glb"
        glb_path.write_bytes(glb_data)

        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()

        # Item config for promote_one
        item = {
            "code": "test-promote-factors",
            "semantic_category": "floor",
            "glb": "test_material.glb",
            "physical_width_mm": 1000.0,
            "physical_height_mm": 1000.0,
        }

        # Call promote_one with fake storage
        storage = FakeStorage()
        result = promote_one(
            db_session,
            tenant_id="test-tenant",
            actor_id="test-actor",
            downloads_dir=downloads_dir,
            cache_dir=cache_dir,
            item=item,
            storage=storage,
        )
        db_session.commit()

        # Verify result contains expected data
        assert result["code"] == "test-promote-factors"
        assert result["category"] == "floor"

        # Reload from database and verify factors are persisted
        asset = db_session.scalar(
            select(PbrMaterialAsset).where(
                PbrMaterialAsset.code == "test-promote-factors"
            )
        )
        assert asset is not None
        params = asset.render_params_json

        # Verify all factors are persisted by promote_one
        assert params["base_color_factor"] == [0.8, 0.7, 0.6, 1.0]
        assert params["metallic_factor"] == 0.0
        assert params["roughness_factor"] == 0.9
        assert params["normal_scale"] == 1.5
        assert params["ao_strength"] == 0.7

    def test_promote_one_uses_gltf_defaults_when_factors_missing(
        self, db_session, tmp_path: Path
    ) -> None:
        """promote_one should use glTF defaults when factors are not in GLB."""
        from sqlalchemy import select

        from app.domains.design_assets.models import PbrMaterialAsset
        from scripts.promote_sketchfab_pbr_materials import promote_one

        # Create GLB without custom factors (uses glTF defaults)
        glb_data = _make_minimal_glb()

        downloads_dir = tmp_path / "downloads"
        downloads_dir.mkdir()
        glb_path = downloads_dir / "test_defaults.glb"
        glb_path.write_bytes(glb_data)

        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()

        item = {
            "code": "test-promote-defaults",
            "semantic_category": "wall",
            "glb": "test_defaults.glb",
            "physical_width_mm": 2000.0,
            "physical_height_mm": 2000.0,
        }

        storage = FakeStorage()
        promote_one(
            db_session,
            tenant_id="test-tenant",
            actor_id="test-actor",
            downloads_dir=downloads_dir,
            cache_dir=cache_dir,
            item=item,
            storage=storage,
        )
        db_session.commit()

        asset = db_session.scalar(
            select(PbrMaterialAsset).where(
                PbrMaterialAsset.code == "test-promote-defaults"
            )
        )
        assert asset is not None
        params = asset.render_params_json

        # Verify glTF defaults are used
        assert params["base_color_factor"] == [1.0, 1.0, 1.0, 1.0]
        assert params["metallic_factor"] == 1.0
        assert params["roughness_factor"] == 1.0
        assert params["normal_scale"] == 1.0
        assert params["ao_strength"] == 1.0


# Blender node graph tests
# These tests run when Blender 4.5.11 is available, skip otherwise.
# They import and call the production _make_pbr_material function.

BLENDER_BIN_PATH = (
    Path(__file__).resolve().parents[2]
    / ".tools/blender/4.5.11/Blender.app/Contents/MacOS/Blender"
)

# Path to the app directory for importing production modules
APP_DIR = Path(__file__).resolve().parents[2]


def _blender_available() -> bool:
    """Check if Blender binary is available."""
    return BLENDER_BIN_PATH.exists()


def _make_test_png(path: Path) -> None:
    """Create a minimal 1x1 PNG for testing."""
    import struct
    import zlib

    raw = b"\x00\xff\x00\x00\xff"  # filter byte + RGBA
    compressed = zlib.compress(raw, level=1)

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    png_data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png_data)


@pytest.mark.skipif(not _blender_available(), reason="Blender 4.5.11 not installed")
class TestBlenderNodeGraph:
    """Test Blender PBR material node graph construction.

    These tests import and call the production _make_pbr_material function
    to verify node connections. They skip if Blender is not available.
    """

    def test_ao_uses_factor_applied_base_color(self, tmp_path: Path) -> None:
        """AO multiply Color1 should connect to factor-applied base color output.

        This test calls the production _make_pbr_material function and verifies
        that when baseColorFactor != [1,1,1,1] and AO exists, the AO multiply
        Color1 connects to the factor-applied MIX_RGB output, not raw texture.
        """
        import json
        import subprocess

        # Create test textures
        base_tex_path = tmp_path / "base.png"
        ao_tex_path = tmp_path / "ao.png"
        _make_test_png(base_tex_path)
        _make_test_png(ao_tex_path)

        # Create Blender script that calls production _make_pbr_material
        script = f'''
import bpy
import sys
import json

# Add app directory to path for importing production modules
sys.path.insert(0, "{APP_DIR}")

# Import production driver
from app.integrations.scene_renderer.blender_driver import _make_pbr_material

# Clear scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

# Create staging dict (object_path -> {{"local_path": path}})
staging = {{
    "pbr-materials/test/base.png": {{"local_path": "{base_tex_path}"}},
    "pbr-materials/test/ao.png": {{"local_path": "{ao_tex_path}"}},
}}

# Create slot with baseColorFactor and AO
slot = {{
    "base_color": {{"object_path": "pbr-materials/test/base.png"}},
    "ao": {{"object_path": "pbr-materials/test/ao.png"}},
    "render_params": {{
        "base_color_factor": [0.5, 0.6, 0.7, 1.0],
        "ao_strength": 0.7,
    }},
}}

# Call production function
mat = _make_pbr_material(
    bpy,
    "test-material",
    slot,
    (0.8, 0.8, 0.8, 1.0),  # fallback
    staging,
)

# Find nodes by type
mix_nodes = [n for n in mat.node_tree.nodes if n.type == "MIX_RGB"]
tex_nodes = [n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE"]

# Find the factor-applied MIX_RGB (baseColorFactor multiply)
# This is the MULTIPLY node with Color2 set to baseColorFactor [0.5, 0.6, 0.7, 1.0]
# The AO multiply node has Color2 = (0.5, 0.5, 0.5, 1.0) which is default gray
factor_mix = None
ao_multiply = None
for node in mix_nodes:
    if node.blend_type == "MULTIPLY":
        color2 = node.inputs["Color2"].default_value
        # factor_mix has Color2 = baseColorFactor [0.5, 0.6, 0.7, 1.0]
        # ao_multiply has Color2 = (0.5, 0.5, 0.5, 1.0)
        if abs(color2[1] - 0.6) < 0.01:  # baseColorFactor[1] = 0.6
            factor_mix = node
        else:
            ao_multiply = node

result = {{
    "factor_mix_found": factor_mix is not None,
    "ao_multiply_found": ao_multiply is not None,
    "ao_color1_from_factor_mix": False,
}}

# Check if AO multiply Color1 connects to factor_mix output
if ao_multiply and factor_mix:
    for link in mat.node_tree.links:
        if link.to_node == ao_multiply and link.to_socket.name == "Color1":
            if link.from_node == factor_mix:
                result["ao_color1_from_factor_mix"] = True

print("RESULT:" + json.dumps(result))
'''
        script_path = tmp_path / "test_ao.py"
        script_path.write_text(script)

        result = subprocess.run(
            [str(BLENDER_BIN_PATH), "--background", "--python", str(script_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )

        output = result.stdout + result.stderr
        for line in output.split("\n"):
            if line.startswith("RESULT:"):
                data = json.loads(line[7:])
                assert data["factor_mix_found"], "Factor MIX_RGB not found"
                assert data["ao_multiply_found"], "AO multiply not found"
                assert data["ao_color1_from_factor_mix"], (
                    "AO multiply Color1 should connect to factor-applied MIX_RGB, "
                    "not raw texture"
                )
                return

        raise AssertionError(f"No RESULT found in output: {output[-500:]}")

    def test_metallic_factor_applied_to_packed_mr(self, tmp_path: Path) -> None:
        """Packed MR B channel should be multiplied by metallicFactor.

        This test calls the production _make_pbr_material function and verifies
        that when using packed MR texture with metallicFactor != 1.0, a Math
        MULTIPLY node is created with the correct factor value, and all
        connections are verified: SeparateRGB.G/B → Math → BSDF Roughness/Metallic.
        """
        import json
        import subprocess

        # Create test textures
        base_tex_path = tmp_path / "base.png"
        mr_tex_path = tmp_path / "mr.png"
        _make_test_png(base_tex_path)
        _make_test_png(mr_tex_path)

        script = f'''
import bpy
import sys
import json

sys.path.insert(0, "{APP_DIR}")

from app.integrations.scene_renderer.blender_driver import _make_pbr_material

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

staging = {{
    "pbr-materials/test/base.png": {{"local_path": "{base_tex_path}"}},
    "pbr-materials/test/mr.png": {{"local_path": "{mr_tex_path}"}},
}}

# Packed MR: roughness and metallic point to same texture
slot = {{
    "base_color": {{"object_path": "pbr-materials/test/base.png"}},
    "roughness": {{"object_path": "pbr-materials/test/mr.png"}},
    "metallic": {{"object_path": "pbr-materials/test/mr.png"}},
    "render_params": {{
        "metallic_factor": 0.0,
        "roughness_factor": 0.6,
    }},
}}

mat = _make_pbr_material(
    bpy,
    "test-material",
    slot,
    (0.8, 0.8, 0.8, 1.0),
    staging,
)

# Find nodes
separate_nodes = [n for n in mat.node_tree.nodes if n.type == "SEPRGB"]
math_nodes = [n for n in mat.node_tree.nodes if n.type == "MATH" and n.operation == "MULTIPLY"]
bsdf = None
for n in mat.node_tree.nodes:
    if n.type == "BSDF_PRINCIPLED":
        bsdf = n
        break

result = {{
    "separate_found": len(separate_nodes) > 0,
    "metallic_multiply_found": False,
    "roughness_multiply_found": False,
    "separate_g_to_roughness_math": False,
    "separate_b_to_metallic_math": False,
    "roughness_math_to_bsdf": False,
    "metallic_math_to_bsdf": False,
}}

# Identify Math nodes by factor value
roughness_math = None
metallic_math = None
for node in math_nodes:
    factor = node.inputs[1].default_value
    if abs(factor - 0.6) < 0.01:  # roughness_factor
        roughness_math = node
        result["roughness_multiply_found"] = True
    if abs(factor - 0.0) < 0.01:  # metallic_factor
        metallic_math = node
        result["metallic_multiply_found"] = True

# Verify connections
if separate_nodes and roughness_math and metallic_math:
    separate = separate_nodes[0]
    for link in mat.node_tree.links:
        # SeparateRGB.G → roughness Math
        if link.from_node == separate and link.from_socket.name == "G":
            if link.to_node == roughness_math:
                result["separate_g_to_roughness_math"] = True
        # SeparateRGB.B → metallic Math
        if link.from_node == separate and link.from_socket.name == "B":
            if link.to_node == metallic_math:
                result["separate_b_to_metallic_math"] = True
        # roughness Math → BSDF Roughness
        if link.from_node == roughness_math and bsdf:
            if link.to_node == bsdf and link.to_socket.name == "Roughness":
                result["roughness_math_to_bsdf"] = True
        # metallic Math → BSDF Metallic
        if link.from_node == metallic_math and bsdf:
            if link.to_node == bsdf and link.to_socket.name == "Metallic":
                result["metallic_math_to_bsdf"] = True

print("RESULT:" + json.dumps(result))
'''
        script_path = tmp_path / "test_metallic.py"
        script_path.write_text(script)

        result = subprocess.run(
            [str(BLENDER_BIN_PATH), "--background", "--python", str(script_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )

        output = result.stdout + result.stderr
        for line in output.split("\n"):
            if line.startswith("RESULT:"):
                data = json.loads(line[7:])
                assert data["separate_found"], "SeparateRGB node not found"
                assert data["metallic_multiply_found"], "Metallic MULTIPLY node not found"
                assert data["roughness_multiply_found"], "Roughness MULTIPLY node not found"
                assert data["separate_g_to_roughness_math"], (
                    "SeparateRGB.G should connect to roughness Math"
                )
                assert data["separate_b_to_metallic_math"], (
                    "SeparateRGB.B should connect to metallic Math"
                )
                assert data["roughness_math_to_bsdf"], (
                    "Roughness Math should connect to BSDF Roughness"
                )
                assert data["metallic_math_to_bsdf"], (
                    "Metallic Math should connect to BSDF Metallic"
                )
                return

        raise AssertionError(f"No RESULT found in output: {output[-500:]}")

    def test_normal_scale_applied_to_normalmap(self, tmp_path: Path) -> None:
        """normal_scale should be applied to NormalMap.Strength.

        This test calls the production _make_pbr_material function and verifies
        that when normal_scale != 1.0, the NormalMap node Strength is set correctly.
        """
        import json
        import subprocess

        # Create test textures
        base_tex_path = tmp_path / "base.png"
        normal_tex_path = tmp_path / "normal.png"
        _make_test_png(base_tex_path)
        _make_test_png(normal_tex_path)

        script = f'''
import bpy
import sys
import json

sys.path.insert(0, "{APP_DIR}")

from app.integrations.scene_renderer.blender_driver import _make_pbr_material

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

staging = {{
    "pbr-materials/test/base.png": {{"local_path": "{base_tex_path}"}},
    "pbr-materials/test/normal.png": {{"local_path": "{normal_tex_path}"}},
}}

slot = {{
    "base_color": {{"object_path": "pbr-materials/test/base.png"}},
    "normal": {{"object_path": "pbr-materials/test/normal.png"}},
    "render_params": {{
        "normal_scale": 1.5,
    }},
}}

mat = _make_pbr_material(
    bpy,
    "test-material",
    slot,
    (0.8, 0.8, 0.8, 1.0),
    staging,
)

# Find NormalMap node
normal_map = None
for node in mat.node_tree.nodes:
    if node.type == "NORMAL_MAP":
        normal_map = node
        break

result = {{
    "normal_map_found": normal_map is not None,
    "normal_map_strength": None,
    "normal_tex_to_normal_map": False,
    "normal_map_to_bsdf": False,
}}

if normal_map:
    result["normal_map_strength"] = normal_map.inputs["Strength"].default_value

# Verify connections
bsdf = None
for n in mat.node_tree.nodes:
    if n.type == "BSDF_PRINCIPLED":
        bsdf = n
        break

tex_nodes = [n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE"]
for link in mat.node_tree.links:
    # Normal texture → NormalMap
    if link.to_node == normal_map and link.to_socket.name == "Color":
        if link.from_node.type == "TEX_IMAGE":
            result["normal_tex_to_normal_map"] = True
    # NormalMap → BSDF Normal
    if link.from_node == normal_map and bsdf:
        if link.to_node == bsdf and link.to_socket.name == "Normal":
            result["normal_map_to_bsdf"] = True

print("RESULT:" + json.dumps(result))
'''
        script_path = tmp_path / "test_normal.py"
        script_path.write_text(script)

        result = subprocess.run(
            [str(BLENDER_BIN_PATH), "--background", "--python", str(script_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )

        output = result.stdout + result.stderr
        for line in output.split("\n"):
            if line.startswith("RESULT:"):
                data = json.loads(line[7:])
                assert data["normal_map_found"], "NormalMap node not found"
                assert abs(data["normal_map_strength"] - 1.5) < 0.01, (
                    f"NormalMap Strength should be 1.5, got {data['normal_map_strength']}"
                )
                assert data["normal_tex_to_normal_map"], (
                    "Normal texture should connect to NormalMap Color"
                )
                assert data["normal_map_to_bsdf"], (
                    "NormalMap should connect to BSDF Normal"
                )
                return

        raise AssertionError(f"No RESULT found in output: {output[-500:]}")
