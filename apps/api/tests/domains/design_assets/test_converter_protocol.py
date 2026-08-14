import importlib.util
import json
import struct
import sys
from pathlib import Path

import pytest
from PIL import Image

from app.domains.design_assets.derivation import build_derivation_request, write_derivation_request


def _load_protocol():
    path = (
        Path(__file__).resolve().parents[5]
        / "infra"
        / "model-derivation"
        / "converter_protocol.py"
    )
    spec = importlib.util.spec_from_file_location("model_derivation_converter_protocol", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


protocol = _load_protocol()


def _glb(document: dict) -> bytes:
    payload = json.dumps(document, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    chunk = struct.pack("<II", len(payload), 0x4E4F534A) + payload
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunk)) + chunk


def test_protocol_loads_worker_request_and_frozen_profile(tmp_path: Path) -> None:
    source = tmp_path / "source.fbx"
    source.write_bytes(b"fbx")
    output = tmp_path / "output"
    output.mkdir()
    request = build_derivation_request(
        job_id="job",
        tenant_id="tenant",
        design_asset_id="asset",
        design_asset_version_id="version",
        source_content_hash="a" * 64,
        source_file=source,
        output_directory=output,
    )
    request_path = write_derivation_request(tmp_path / "request.json", request)

    loaded = protocol.load_request(request_path)

    assert loaded.source_file == source
    assert loaded.output_directory == output
    assert loaded.document["source_content_hash"] == "a" * 64
    assert loaded.document["conversion_input_hash"] == protocol.sha256_file(source)
    assert set(loaded.profiles) == protocol.EXPECTED_PURPOSES


def test_protocol_rejects_changed_conversion_input(tmp_path: Path) -> None:
    source = tmp_path / "source.fbx"
    source.write_bytes(b"fbx")
    output = tmp_path / "output"
    output.mkdir()
    request = build_derivation_request(
        job_id="job",
        tenant_id="tenant",
        design_asset_id="asset",
        design_asset_version_id="version",
        source_content_hash="a" * 64,
        source_file=source,
        output_directory=output,
    )
    request_path = write_derivation_request(tmp_path / "request.json", request)
    source.write_bytes(b"changed")

    with pytest.raises(protocol.ConversionFailure, match="conversion input changed"):
        protocol.load_request(request_path)


def test_protocol_rejects_non_platform_canonical_frame(tmp_path: Path) -> None:
    source = tmp_path / "source.fbx"
    source.write_bytes(b"fbx")
    output = tmp_path / "output"
    output.mkdir()
    request = build_derivation_request(
        job_id="job",
        tenant_id="tenant",
        design_asset_id="asset",
        design_asset_version_id="version",
        source_content_hash=protocol.sha256_file(source),
        source_file=source,
        output_directory=output,
    )
    request_path = write_derivation_request(tmp_path / "request.json", request)
    document = json.loads(request_path.read_text(encoding="utf-8"))
    document["canonical_frame"]["up_axis"] = "+Z"
    request_path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(protocol.ConversionFailure, match="canonical frame is invalid"):
        protocol.load_request(request_path)


def test_protocol_inspects_glb_metrics_and_webp_dimensions(tmp_path: Path) -> None:
    glb_path = tmp_path / "mesh.glb"
    glb_path.write_bytes(
        _glb(
            {
                "asset": {"version": "2.0"},
                "accessors": [{"count": 3}, {"count": 3}],
                "materials": [{"name": "one"}],
                "meshes": [
                    {
                        "primitives": [
                            {
                                "attributes": {"POSITION": 0},
                                "indices": 1,
                                "mode": 4,
                                "material": 0,
                            }
                        ]
                    }
                ],
            }
        )
    )
    image_path = tmp_path / "image.webp"
    Image.new("RGB", (23, 17), "blue").save(image_path, "WEBP")

    metrics = protocol.inspect_glb(glb_path)

    assert metrics == {
        "triangle_count": 1,
        "vertex_count": 3,
        "material_count": 1,
        "draw_call_count": 1,
        "max_texture_edge_px": 0,
    }
    assert protocol.image_dimensions(image_path.read_bytes()) == (23, 17)
