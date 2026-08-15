"""Pure-stdlib helpers shared by the Blender converter and image smoke check."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REQUEST_SCHEMA_VERSION = "derivation-request-v1"
MANIFEST_SCHEMA_VERSION = "derivation-manifest-v1"
MANIFEST_FILE_NAME = f"{MANIFEST_SCHEMA_VERSION}.json"
EXPECTED_PURPOSES = frozenset(
    {"canonical", "plan_2d", "preview_lod1", "preview_lod2", "ai_control", "appearance_ref"}
)
EXPECTED_CANONICAL_FRAME = {
    "frame_version": 1,
    "unit": "meter",
    "up_axis": "+Y",
    "forward_axis": "+Z",
    "origin": "floor_center",
}
MAX_REQUEST_BYTES = 2 * 1024 * 1024

_GLB_HEADER = struct.Struct("<4sII")
_CHUNK_HEADER = struct.Struct("<II")
_JSON_CHUNK = 0x4E4F534A
_BIN_CHUNK = 0x004E4942


class ConversionFailure(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ConversionRequest:
    document: dict[str, Any]
    request_path: Path
    workspace: Path
    source_file: Path
    output_directory: Path
    profiles: dict[str, dict[str, Any]]


def load_request(request_path: Path) -> ConversionRequest:
    try:
        if request_path.is_symlink():
            raise ConversionFailure("DERIVATION_REQUEST_UNSAFE", "request cannot be a symlink")
        resolved_request = request_path.resolve(strict=True)
        if not resolved_request.is_file() or resolved_request.stat().st_size > MAX_REQUEST_BYTES:
            raise ConversionFailure("DERIVATION_REQUEST_INVALID", "request size is invalid")
        document = json.loads(resolved_request.read_text(encoding="utf-8"))
    except ConversionFailure:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ConversionFailure(
            "DERIVATION_REQUEST_INVALID", "request cannot be decoded"
        ) from error

    if not isinstance(document, dict) or document.get("schema_version") != REQUEST_SCHEMA_VERSION:
        raise ConversionFailure("DERIVATION_REQUEST_INVALID", "request schema version is invalid")
    workspace = resolved_request.parent.resolve(strict=True)
    source_file = _safe_existing_path(document.get("source_file"), workspace, file=True)
    output_directory = _safe_existing_path(
        document.get("output_directory"), workspace, file=False
    )
    if output_directory == workspace:
        raise ConversionFailure("DERIVATION_OUTPUT_UNSAFE", "output must be a workspace child")

    source_hash = document.get("source_content_hash")
    input_hash = document.get("conversion_input_hash")
    if not _is_sha256(source_hash) or not _is_sha256(input_hash):
        raise ConversionFailure("DERIVATION_REQUEST_INVALID", "source hash is invalid")
    if sha256_file(source_file) != input_hash:
        raise ConversionFailure("DERIVATION_SOURCE_HASH_MISMATCH", "conversion input changed")

    profile = document.get("profile")
    artifact_profiles = profile.get("artifacts") if isinstance(profile, dict) else None
    if not isinstance(artifact_profiles, list):
        raise ConversionFailure("DERIVATION_PROFILE_MISMATCH", "artifact profile is missing")
    profiles: dict[str, dict[str, Any]] = {}
    for item in artifact_profiles:
        if not isinstance(item, dict) or not isinstance(item.get("purpose"), str):
            raise ConversionFailure("DERIVATION_PROFILE_MISMATCH", "artifact profile is invalid")
        profiles[item["purpose"]] = item
    if set(profiles) != EXPECTED_PURPOSES:
        raise ConversionFailure("DERIVATION_PROFILE_MISMATCH", "artifact purpose set is invalid")

    for key in (
        "profile_version",
        "profile_hash",
        "source_content_hash",
        "conversion_input_hash",
    ):
        if not isinstance(document.get(key), str) or not document[key]:
            raise ConversionFailure("DERIVATION_REQUEST_INVALID", f"{key} is invalid")
    if document.get("canonical_frame") != EXPECTED_CANONICAL_FRAME:
        raise ConversionFailure(
            "DERIVATION_REQUEST_INVALID", "canonical frame is invalid"
        )
    return ConversionRequest(
        document=document,
        request_path=resolved_request,
        workspace=workspace,
        source_file=source_file,
        output_directory=output_directory,
        profiles=profiles,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def inspect_glb(path: Path) -> dict[str, int]:
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ConversionFailure("DERIVATION_ARTIFACT_UNREADABLE", path.name) from error
    if len(data) < _GLB_HEADER.size:
        raise ConversionFailure("DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: short GLB")
    magic, version, declared_length = _GLB_HEADER.unpack_from(data)
    if magic != b"glTF" or version != 2 or declared_length != len(data):
        raise ConversionFailure("DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: bad header")

    chunks: list[tuple[int, bytes]] = []
    offset = _GLB_HEADER.size
    while offset < len(data):
        if len(data) - offset < _CHUNK_HEADER.size:
            raise ConversionFailure(
                "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: short chunk header"
            )
        length, chunk_type = _CHUNK_HEADER.unpack_from(data, offset)
        offset += _CHUNK_HEADER.size
        end = offset + length
        if length % 4 or end > len(data):
            raise ConversionFailure(
                "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: bad chunk length"
            )
        chunks.append((chunk_type, data[offset:end]))
        offset = end
    if not chunks or chunks[0][0] != _JSON_CHUNK:
        raise ConversionFailure("DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: no JSON")
    if any(chunk_type == _JSON_CHUNK for chunk_type, _ in chunks[1:]):
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: duplicate JSON"
        )
    if any(chunk_type not in {_JSON_CHUNK, _BIN_CHUNK} for chunk_type, _ in chunks):
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: unknown chunk"
        )
    bins = [chunk for chunk_type, chunk in chunks[1:] if chunk_type == _BIN_CHUNK]
    if len(bins) > 1:
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: duplicate BIN"
        )
    try:
        document = json.loads(chunks[0][1].rstrip(b" \t\r\n\x00").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: invalid JSON"
        ) from error
    if not isinstance(document, dict):
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: JSON is not an object"
        )

    binary = bins[0] if bins else b""
    buffer_views = _object_list(document, "bufferViews", path)
    accessors = _object_list(document, "accessors", path)
    triangle_count = 0
    vertex_count = 0
    draw_call_count = 0
    for mesh in _object_list(document, "meshes", path):
        primitives = mesh.get("primitives")
        if not isinstance(primitives, list):
            raise ConversionFailure(
                "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: invalid primitives"
            )
        for primitive in primitives:
            if not isinstance(primitive, dict):
                raise ConversionFailure(
                    "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: invalid primitive"
                )
            attributes = primitive.get("attributes")
            if not isinstance(attributes, dict) or "POSITION" not in attributes:
                raise ConversionFailure(
                    "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: POSITION missing"
                )
            position_count = _accessor_count(accessors, attributes["POSITION"], path)
            index_count = (
                _accessor_count(accessors, primitive["indices"], path)
                if "indices" in primitive
                else position_count
            )
            mode = primitive.get("mode", 4)
            if mode not in {4, 5, 6}:
                raise ConversionFailure(
                    "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: non-triangle mesh"
                )
            triangle_count += index_count // 3 if mode == 4 else max(0, index_count - 2)
            vertex_count += position_count
            draw_call_count += 1

    max_texture_edge = 0
    for image in _object_list(document, "images", path):
        view_index = image.get("bufferView")
        if not isinstance(view_index, int) or not 0 <= view_index < len(buffer_views):
            raise ConversionFailure(
                "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: external image"
            )
        view = buffer_views[view_index]
        start = _non_negative_int(view.get("byteOffset", 0), path)
        length = _non_negative_int(view.get("byteLength"), path)
        if start + length > len(binary):
            raise ConversionFailure(
                "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: image out of bounds"
            )
        width, height = image_dimensions(binary[start : start + length])
        max_texture_edge = max(max_texture_edge, width, height)

    return {
        "triangle_count": triangle_count,
        "vertex_count": vertex_count,
        "material_count": len(_object_list(document, "materials", path)),
        "draw_call_count": draw_call_count,
        "max_texture_edge_px": max_texture_edge,
    }


def image_dimensions(data: bytes) -> tuple[int, int]:
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data.startswith(b"\xff\xd8"):
        return _jpeg_dimensions(data)
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        payload = data[20:]
        if kind == b"VP8X" and len(payload) >= 10:
            return 1 + int.from_bytes(payload[4:7], "little"), 1 + int.from_bytes(
                payload[7:10], "little"
            )
        if kind == b"VP8 " and len(payload) >= 10 and payload[3:6] == b"\x9d\x01\x2a":
            return (
                int.from_bytes(payload[6:8], "little") & 0x3FFF,
                int.from_bytes(payload[8:10], "little") & 0x3FFF,
            )
        if kind == b"VP8L" and len(payload) >= 5 and payload[0] == 0x2F:
            bits = int.from_bytes(payload[1:5], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    raise ConversionFailure("DERIVATION_ARTIFACT_FORMAT_INVALID", "unsupported image")


def enforce_budget(path: Path, profile: dict[str, Any], metrics: dict[str, int]) -> None:
    byte_size = path.stat().st_size
    _limit(profile, "max_byte_size", byte_size, path.name)
    for field, profile_field in (
        ("triangle_count", "max_triangle_count"),
        ("material_count", "max_material_count"),
        ("draw_call_count", "max_draw_calls"),
        ("max_texture_edge_px", "max_texture_edge_px"),
        ("max_image_edge_px", "max_image_edge_px"),
    ):
        if field in metrics:
            _limit(profile, profile_field, metrics[field], path.name)


def write_manifest(output_directory: Path, document: dict[str, Any]) -> Path:
    destination = output_directory / MANIFEST_FILE_NAME
    temporary = destination.with_suffix(".tmp")
    encoded = json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    temporary.write_text(encoded, encoding="utf-8")
    temporary.replace(destination)
    return destination


def _safe_existing_path(value: Any, workspace: Path, *, file: bool) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ConversionFailure("DERIVATION_REQUEST_INVALID", "request path is invalid")
    candidate = Path(value)
    if candidate.is_symlink():
        raise ConversionFailure("DERIVATION_REQUEST_UNSAFE", "request path is a symlink")
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise ConversionFailure("DERIVATION_REQUEST_UNSAFE", "request path is missing") from error
    if not resolved.is_relative_to(workspace):
        raise ConversionFailure("DERIVATION_REQUEST_UNSAFE", "request path escaped workspace")
    if file and not resolved.is_file():
        raise ConversionFailure("DERIVATION_REQUEST_UNSAFE", "source is not a file")
    if not file and not resolved.is_dir():
        raise ConversionFailure("DERIVATION_OUTPUT_UNSAFE", "output is not a directory")
    return resolved


def _object_list(document: dict[str, Any], key: str, path: Path) -> list[dict[str, Any]]:
    value = document.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: invalid {key}"
        )
    return value


def _accessor_count(accessors: list[dict[str, Any]], index: Any, path: Path) -> int:
    if not isinstance(index, int) or not 0 <= index < len(accessors):
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: invalid accessor"
        )
    return _non_negative_int(accessors[index].get("count"), path)


def _non_negative_int(value: Any, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{path.name}: invalid integer"
        )
    return value


def _jpeg_dimensions(data: bytes) -> tuple[int, int]:
    offset = 2
    while offset + 4 <= len(data):
        if data[offset] != 0xFF:
            offset += 1
            continue
        marker = data[offset + 1]
        offset += 2
        if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            continue
        if offset + 2 > len(data):
            break
        length = int.from_bytes(data[offset : offset + 2], "big")
        if length < 2 or offset + length > len(data):
            break
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB}:
            if length < 7:
                break
            return (
                int.from_bytes(data[offset + 5 : offset + 7], "big"),
                int.from_bytes(data[offset + 3 : offset + 5], "big"),
            )
        offset += length
    raise ConversionFailure("DERIVATION_ARTIFACT_FORMAT_INVALID", "invalid JPEG")


def _limit(profile: dict[str, Any], field: str, actual: int, name: str) -> None:
    limit = profile.get(field)
    if limit is not None and (not isinstance(limit, int) or actual > limit):
        raise ConversionFailure(
            "DERIVATION_ARTIFACT_BUDGET_EXCEEDED",
            f"{name}: {field}={actual} exceeds {limit}",
        )
