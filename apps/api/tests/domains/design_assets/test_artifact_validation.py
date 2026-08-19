import json
import struct
from pathlib import Path

import pytest
from PIL import Image

from app.domains.design_assets.artifact_validation import (
    ArtifactValidationError,
    validate_converter_artifacts,
)
from app.domains.design_assets.derivation import (
    ConverterArtifactV1,
    ResolvedConverterArtifact,
)


def _glb(document: dict, binary: bytes = b"") -> bytes:
    json_chunk = json.dumps(document, separators=(",", ":")).encode("utf-8")
    json_chunk += b" " * (-len(json_chunk) % 4)
    binary_chunk = binary + b"\x00" * (-len(binary) % 4)
    chunks = struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
    if binary:
        chunks += struct.pack("<II", len(binary_chunk), 0x004E4942) + binary_chunk
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def _append_chunk(glb: bytes, chunk_type: int, payload: bytes) -> bytes:
    padded = payload + b" " * (-len(payload) % 4)
    chunk = struct.pack("<II", len(padded), chunk_type) + padded
    return glb[:8] + struct.pack("<I", len(glb) + len(chunk)) + glb[12:] + chunk


def _mesh_document(
    *, triangle_count: int = 1, external_buffer: bool = False, mode: int = 4
) -> dict:
    buffer = {"byteLength": 0}
    if external_buffer:
        buffer["uri"] = "mesh.bin"
    return {
        "asset": {"version": "2.0"},
        "buffers": [buffer],
        "accessors": [
            {"count": triangle_count * 3},
            {"count": triangle_count * 3},
        ],
        "materials": [{"name": "material"}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0},
                        "indices": 1,
                        "mode": mode,
                        "material": 0,
                    }
                ]
            }
        ],
    }


def _declaration(purpose: str, relative_path: str, **overrides) -> ConverterArtifactV1:
    values = {
        "purpose": purpose,
        "relative_path": relative_path,
        "format": "glb",
        "mime_type": "model/gltf-binary",
        "triangle_count": 1,
        "vertex_count": 3,
        "material_count": 1,
        "draw_call_count": 1,
        "max_texture_edge_px": 0,
    }
    values.update(overrides)
    return ConverterArtifactV1.model_validate(values)


def test_validates_glb_signature_self_containment_metrics_and_hash(tmp_path: Path) -> None:
    from tests.domains.rendering.test_glb_rasterizer import _minimal_glb

    path = tmp_path / "ai_control.glb"
    path.write_bytes(_minimal_glb())
    artifact = ResolvedConverterArtifact(
        declaration=_declaration(
            "ai_control",
            path.name,
            material_count=0,
        ),
        path=path,
    )

    validated = validate_converter_artifacts((artifact,))[0]

    assert validated.byte_size == path.stat().st_size
    assert len(validated.content_hash) == 64
    assert validated.triangle_count == 1
    assert validated.vertex_count == 3
    assert validated.max_texture_edge_px == 0


def test_ai_control_rejects_triangle_strip_but_preview_allows(
    tmp_path: Path,
) -> None:
    path = tmp_path / "strip.glb"
    path.write_bytes(_glb(_mesh_document(mode=5)))
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", path.name),
                    path=path,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"

    preview = tmp_path / "preview_strip.glb"
    preview.write_bytes(_glb(_mesh_document(mode=5)))
    validated = validate_converter_artifacts(
        (
            ResolvedConverterArtifact(
                declaration=_declaration(
                    "preview_lod1",
                    preview.name,
                    triangle_count=1,
                    vertex_count=3,
                ),
                path=preview,
            ),
        )
    )[0]
    assert validated.triangle_count == 1


def test_ai_control_rejects_out_of_range_triangle_indices(tmp_path: Path) -> None:
    """解析阶段拦截越界索引，避免光栅化时 IndexError 拖垮 worker。"""
    import numpy as np

    from tests.domains.rendering.test_glb_rasterizer import _minimal_glb

    path = tmp_path / "ai_control_oob.glb"
    path.write_bytes(_minimal_glb(indices=np.array([0, 1, 99], dtype=np.uint16)))
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", path.name),
                    path=path,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"
    assert "索引越界" in captured.value.message


def test_ai_control_rejects_unparseable_count_only_glb(tmp_path: Path) -> None:
    """无 BIN/bufferView 的计数夹具不得通过 ai_control 校验。"""
    path = tmp_path / "ai_control_count_only.glb"
    path.write_bytes(_glb(_mesh_document()))
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", path.name),
                    path=path,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"
    assert "bufferView" in captured.value.message


def test_ai_control_rejects_non_finite_positions(tmp_path: Path) -> None:
    from tests.domains.rendering.test_glb_rasterizer import _glb_with_nan_position

    path = tmp_path / "ai_control_nan.glb"
    path.write_bytes(_glb_with_nan_position())
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", path.name, material_count=0),
                    path=path,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"
    assert "非有限" in captured.value.message


def test_ai_control_rejects_sparse_accessor(tmp_path: Path) -> None:
    from tests.domains.rendering.test_glb_rasterizer import _glb_with_sparse_position

    path = tmp_path / "ai_control_sparse.glb"
    path.write_bytes(_glb_with_sparse_position())
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", path.name, material_count=0),
                    path=path,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"
    assert "sparse" in captured.value.message


def test_rejects_external_glb_buffer_and_manifest_metric_lie(tmp_path: Path) -> None:
    external = tmp_path / "external.glb"
    external.write_bytes(_glb(_mesh_document(external_buffer=True)))
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", external.name), path=external
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"

    mismatch = tmp_path / "mismatch.glb"
    mismatch.write_bytes(_glb(_mesh_document(triangle_count=2)))
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("preview_lod1", mismatch.name), path=mismatch
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_METRICS_MISMATCH"


def test_rejects_multiple_json_chunks(tmp_path: Path) -> None:
    path = tmp_path / "multiple-json.glb"
    path.write_bytes(_append_chunk(_glb(_mesh_document()), 0x4E4F534A, b"{}"))

    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=_declaration("ai_control", path.name), path=path
                ),
            )
        )

    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"


def test_enforces_profile_triangle_budget(tmp_path: Path) -> None:
    path = tmp_path / "preview_lod2.glb"
    path.write_bytes(_glb(_mesh_document(triangle_count=15_001)))
    artifact = ResolvedConverterArtifact(
        declaration=_declaration(
            "preview_lod2",
            path.name,
            triangle_count=15_001,
            vertex_count=45_003,
        ),
        path=path,
    )

    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts((artifact,))

    assert captured.value.code == "DERIVATION_ARTIFACT_BUDGET_EXCEEDED"


def test_validates_webp_dimensions_and_profile_edge_limit(tmp_path: Path) -> None:
    path = tmp_path / "plan_2d.webp"
    image = Image.new("RGBA", (32, 16), (0, 0, 0, 0))
    image.paste((255, 0, 0, 255), (8, 4, 24, 12))
    image.save(path, "WEBP", lossless=True)
    artifact = ResolvedConverterArtifact(
        declaration=ConverterArtifactV1(
            purpose="plan_2d",
            relative_path=path.name,
            format="webp",
            mime_type="image/webp",
            pixel_width=32,
            pixel_height=16,
        ),
        path=path,
    )

    validated = validate_converter_artifacts((artifact,))[0]

    assert validated.max_image_edge_px == 32

    oversized = tmp_path / "oversized.webp"
    oversized_image = Image.new("RGBA", (2049, 1), (0, 0, 0, 0))
    oversized_image.putpixel((1024, 0), (255, 255, 255, 255))
    oversized_image.save(oversized, "WEBP", lossless=True)
    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=ConverterArtifactV1(
                        purpose="plan_2d",
                        relative_path=oversized.name,
                        format="webp",
                        mime_type="image/webp",
                        pixel_width=2049,
                        pixel_height=1,
                    ),
                    path=oversized,
                ),
            )
        )
    assert captured.value.code == "DERIVATION_ARTIFACT_BUDGET_EXCEEDED"


def test_rejects_opaque_plan_2d_but_allows_opaque_appearance_ref(tmp_path: Path) -> None:
    opaque = tmp_path / "opaque.webp"
    Image.new("RGB", (32, 16), "white").save(opaque, "WEBP", lossless=True)

    with pytest.raises(ArtifactValidationError) as captured:
        validate_converter_artifacts(
            (
                ResolvedConverterArtifact(
                    declaration=ConverterArtifactV1(
                        purpose="plan_2d",
                        relative_path=opaque.name,
                        format="webp",
                        mime_type="image/webp",
                        pixel_width=32,
                        pixel_height=16,
                    ),
                    path=opaque,
                ),
            )
        )

    assert captured.value.code == "DERIVATION_ARTIFACT_FORMAT_INVALID"

    appearance = validate_converter_artifacts(
        (
            ResolvedConverterArtifact(
                declaration=ConverterArtifactV1(
                    purpose="appearance_ref",
                    variant="front",
                    relative_path=opaque.name,
                    format="webp",
                    mime_type="image/webp",
                    pixel_width=32,
                    pixel_height=16,
                ),
                path=opaque,
            ),
        )
    )[0]
    assert appearance.max_image_edge_px == 32
