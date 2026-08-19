"""Server-side validation of converter outputs against the frozen artifact profile."""

from __future__ import annotations

import hashlib
import io
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from app.domains.design_assets.artifact_profiles import ARTIFACT_PROFILE_BY_PURPOSE
from app.domains.design_assets.derivation import ConverterArtifactV1, ResolvedConverterArtifact

_GLB_HEADER = struct.Struct("<4sII")
_GLB_CHUNK_HEADER = struct.Struct("<II")
_GLB_MAGIC = b"glTF"
_GLB_JSON_CHUNK = 0x4E4F534A
_GLB_BINARY_CHUNK = 0x004E4942
_ABSOLUTE_IMAGE_EDGE_LIMIT = 8192
_ABSOLUTE_IMAGE_PIXEL_LIMIT = 64 * 1024 * 1024


class ArtifactValidationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ValidatedArtifact:
    declaration: ConverterArtifactV1
    path: Path
    content_hash: str
    byte_size: int
    triangle_count: int | None
    vertex_count: int | None
    material_count: int | None
    draw_call_count: int | None
    max_texture_edge_px: int | None
    max_image_edge_px: int | None


@dataclass(frozen=True, slots=True)
class _GlbMetrics:
    triangle_count: int
    vertex_count: int
    material_count: int
    draw_call_count: int
    max_texture_edge_px: int


def validate_converter_artifacts(
    artifacts: tuple[ResolvedConverterArtifact, ...],
) -> tuple[ValidatedArtifact, ...]:
    return tuple(_validate_artifact(artifact) for artifact in artifacts)


def _validate_artifact(artifact: ResolvedConverterArtifact) -> ValidatedArtifact:
    declaration = artifact.declaration
    profile = ARTIFACT_PROFILE_BY_PURPOSE[declaration.purpose]
    try:
        byte_size = artifact.path.stat().st_size
    except OSError as error:
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_UNREADABLE", f"{declaration.purpose} 产物无法读取"
        ) from error
    if byte_size <= 0 or byte_size > profile.max_byte_size:
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_BUDGET_EXCEEDED",
            f"{declaration.purpose} 产物超过 {profile.max_byte_size} 字节硬上限",
        )
    if artifact.path.suffix.lower() != f".{declaration.format}":
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_FORMAT_INVALID",
            f"{declaration.purpose} 产物扩展名与格式不匹配",
        )
    try:
        data = artifact.path.read_bytes()
    except OSError as error:
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_UNREADABLE", f"{declaration.purpose} 产物无法读取"
        ) from error
    digest = hashlib.sha256(data).hexdigest()

    if declaration.format == "glb":
        metrics = _inspect_glb(data, purpose=declaration.purpose)
        _require_metric(
            declaration.purpose,
            "triangle_count",
            declaration.triangle_count,
            metrics.triangle_count,
        )
        _require_metric(
            declaration.purpose,
            "vertex_count",
            declaration.vertex_count,
            metrics.vertex_count,
        )
        _require_metric(
            declaration.purpose,
            "material_count",
            declaration.material_count,
            metrics.material_count,
        )
        _require_metric(
            declaration.purpose,
            "draw_call_count",
            declaration.draw_call_count,
            metrics.draw_call_count,
        )
        _require_metric(
            declaration.purpose,
            "max_texture_edge_px",
            declaration.max_texture_edge_px,
            metrics.max_texture_edge_px,
        )
        _enforce_limit(
            declaration.purpose,
            "triangle_count",
            metrics.triangle_count,
            profile.max_triangle_count,
        )
        _enforce_limit(
            declaration.purpose,
            "material_count",
            metrics.material_count,
            profile.max_material_count,
        )
        _enforce_limit(
            declaration.purpose,
            "draw_call_count",
            metrics.draw_call_count,
            profile.max_draw_calls,
        )
        _enforce_limit(
            declaration.purpose,
            "max_texture_edge_px",
            metrics.max_texture_edge_px,
            profile.max_texture_edge_px,
        )
        return ValidatedArtifact(
            declaration=declaration,
            path=artifact.path,
            content_hash=digest,
            byte_size=byte_size,
            triangle_count=metrics.triangle_count,
            vertex_count=metrics.vertex_count,
            material_count=metrics.material_count,
            draw_call_count=metrics.draw_call_count,
            max_texture_edge_px=metrics.max_texture_edge_px,
            max_image_edge_px=None,
        )

    width, height = _inspect_image(
        data,
        expected_format=declaration.format,
        require_transparency=declaration.purpose == "plan_2d",
    )
    _require_metric(declaration.purpose, "pixel_width", declaration.pixel_width, width)
    _require_metric(declaration.purpose, "pixel_height", declaration.pixel_height, height)
    max_edge = max(width, height)
    _enforce_limit(
        declaration.purpose,
        "max_image_edge_px",
        max_edge,
        profile.max_image_edge_px,
    )
    return ValidatedArtifact(
        declaration=declaration,
        path=artifact.path,
        content_hash=digest,
        byte_size=byte_size,
        triangle_count=None,
        vertex_count=None,
        material_count=None,
        draw_call_count=None,
        max_texture_edge_px=None,
        max_image_edge_px=max_edge,
    )


def _inspect_glb(data: bytes, *, purpose: str) -> _GlbMetrics:
    if len(data) < _GLB_HEADER.size:
        raise _invalid_glb(purpose, "GLB 头不完整")
    magic, version, declared_length = _GLB_HEADER.unpack_from(data)
    if magic != _GLB_MAGIC or version != 2 or declared_length != len(data):
        raise _invalid_glb(purpose, "GLB 头或声明长度无效")

    chunks: list[tuple[int, bytes]] = []
    offset = _GLB_HEADER.size
    while offset < len(data):
        if len(data) - offset < _GLB_CHUNK_HEADER.size:
            raise _invalid_glb(purpose, "GLB chunk 头不完整")
        chunk_length, chunk_type = _GLB_CHUNK_HEADER.unpack_from(data, offset)
        offset += _GLB_CHUNK_HEADER.size
        end = offset + chunk_length
        if chunk_length % 4 or end > len(data):
            raise _invalid_glb(purpose, "GLB chunk 长度无效")
        chunks.append((chunk_type, data[offset:end]))
        offset = end
    if not chunks or chunks[0][0] != _GLB_JSON_CHUNK:
        raise _invalid_glb(purpose, "GLB 缺少首个 JSON chunk")
    binary_chunks = [chunk for chunk_type, chunk in chunks[1:] if chunk_type == _GLB_BINARY_CHUNK]
    if any(chunk_type not in {_GLB_JSON_CHUNK, _GLB_BINARY_CHUNK} for chunk_type, _ in chunks):
        raise _invalid_glb(purpose, "GLB 包含未知 chunk")
    if any(chunk_type == _GLB_JSON_CHUNK for chunk_type, _ in chunks[1:]):
        raise _invalid_glb(purpose, "GLB 包含多个 JSON chunk")
    if len(binary_chunks) > 1:
        raise _invalid_glb(purpose, "GLB 包含多个 BIN chunk")
    try:
        document = json.loads(chunks[0][1].rstrip(b" \t\r\n\x00").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise _invalid_glb(purpose, "GLB JSON 无法解码") from error
    if not isinstance(document, dict) or document.get("asset", {}).get("version") != "2.0":
        raise _invalid_glb(purpose, "GLB asset.version 必须为 2.0")

    buffers = _list(document, "buffers", purpose)
    if len(buffers) > 1 or any("uri" in item for item in buffers):
        raise _invalid_glb(purpose, "GLB 不允许外链或多个 buffer")
    binary = binary_chunks[0] if binary_chunks else b""
    if buffers:
        byte_length = _non_negative_int(buffers[0].get("byteLength"), purpose, "buffer.byteLength")
        if byte_length > len(binary) or len(binary) - byte_length > 3:
            raise _invalid_glb(purpose, "GLB BIN chunk 与 buffer 长度不匹配")

    buffer_views = _list(document, "bufferViews", purpose)
    for view in buffer_views:
        if _non_negative_int(view.get("buffer", 0), purpose, "bufferView.buffer") != 0:
            raise _invalid_glb(purpose, "GLB bufferView 引用未知 buffer")
        start = _non_negative_int(view.get("byteOffset", 0), purpose, "bufferView.byteOffset")
        length = _non_negative_int(view.get("byteLength"), purpose, "bufferView.byteLength")
        if start + length > len(binary):
            raise _invalid_glb(purpose, "GLB bufferView 越界")

    accessors = _list(document, "accessors", purpose)
    meshes = _list(document, "meshes", purpose)
    triangle_count = 0
    vertex_count = 0
    draw_call_count = 0
    for mesh in meshes:
        primitives = mesh.get("primitives")
        if not isinstance(primitives, list) or not primitives:
            raise _invalid_glb(purpose, "GLB mesh 缺少 primitives")
        for primitive in primitives:
            if not isinstance(primitive, dict):
                raise _invalid_glb(purpose, "GLB primitive 无效")
            mode = primitive.get("mode", 4)
            allowed_modes = {4} if purpose == "ai_control" else {4, 5, 6}
            if mode not in allowed_modes:
                raise _invalid_glb(
                    purpose,
                    "ai_control GLB 只允许 TRIANGLES primitive"
                    if purpose == "ai_control"
                    else "GLB 只允许三角形 primitive",
                )
            attributes = primitive.get("attributes")
            if not isinstance(attributes, dict) or "POSITION" not in attributes:
                raise _invalid_glb(purpose, "GLB primitive 缺少 POSITION")
            position_count = _accessor_count(accessors, attributes["POSITION"], purpose)
            index_count = (
                _accessor_count(accessors, primitive["indices"], purpose)
                if "indices" in primitive
                else position_count
            )
            triangle_count += index_count // 3 if mode == 4 else max(0, index_count - 2)
            vertex_count += position_count
            draw_call_count += 1

    if purpose == "ai_control":
        from app.domains.rendering.glb_rasterizer import GlbRasterizeError, parse_glb_mesh

        try:
            parse_glb_mesh(data)
        except GlbRasterizeError as error:
            raise _invalid_glb(purpose, str(error)) from error

    materials = _list(document, "materials", purpose)
    images = _list(document, "images", purpose)
    if any("uri" in image for image in images):
        raise _invalid_glb(purpose, "GLB 图片必须内嵌 bufferView")
    max_texture_edge = 0
    for image in images:
        view_index = image.get("bufferView")
        if not isinstance(view_index, int) or not 0 <= view_index < len(buffer_views):
            raise _invalid_glb(purpose, "GLB 图片 bufferView 无效")
        mime_type = image.get("mimeType")
        if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise _invalid_glb(purpose, "GLB 图片 MIME 不受支持")
        view = buffer_views[view_index]
        start = int(view.get("byteOffset", 0))
        length = int(view["byteLength"])
        width, height = _inspect_image(
            binary[start : start + length],
            expected_format=mime_type.split("/")[1],
        )
        max_texture_edge = max(max_texture_edge, width, height)

    return _GlbMetrics(
        triangle_count=triangle_count,
        vertex_count=vertex_count,
        material_count=len(materials),
        draw_call_count=draw_call_count,
        max_texture_edge_px=max_texture_edge,
    )


def _inspect_image(
    data: bytes,
    *,
    expected_format: str,
    require_transparency: bool = False,
) -> tuple[int, int]:
    expected = "JPEG" if expected_format in {"jpg", "jpeg"} else expected_format.upper()
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != expected:
                raise ArtifactValidationError(
                    "DERIVATION_ARTIFACT_FORMAT_INVALID", "图片真实格式与声明不一致"
                )
            width, height = image.size
            if (
                width <= 0
                or height <= 0
                or max(width, height) > _ABSOLUTE_IMAGE_EDGE_LIMIT
                or width * height > _ABSOLUTE_IMAGE_PIXEL_LIMIT
            ):
                raise ArtifactValidationError(
                    "DERIVATION_ARTIFACT_BUDGET_EXCEEDED", "图片像素规模超过安全上限"
                )
            image.load()
            if require_transparency:
                if "A" not in image.getbands():
                    raise ArtifactValidationError(
                        "DERIVATION_ARTIFACT_FORMAT_INVALID", "plan_2d 必须包含透明通道"
                    )
                minimum_alpha, maximum_alpha = image.getchannel("A").getextrema()
                if minimum_alpha >= 255 or maximum_alpha <= 0:
                    raise ArtifactValidationError(
                        "DERIVATION_ARTIFACT_FORMAT_INVALID",
                        "plan_2d 必须同时包含透明背景与可见主体",
                    )
            return width, height
    except ArtifactValidationError:
        raise
    except (OSError, UnidentifiedImageError, ValueError) as error:
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_FORMAT_INVALID", "图片无法安全解码"
        ) from error


def _list(document: dict[str, Any], key: str, purpose: str) -> list[dict[str, Any]]:
    value = document.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise _invalid_glb(purpose, f"GLB {key} 必须为对象数组")
    return value


def _accessor_count(accessors: list[dict[str, Any]], index: Any, purpose: str) -> int:
    if not isinstance(index, int) or not 0 <= index < len(accessors):
        raise _invalid_glb(purpose, "GLB accessor 索引无效")
    return _non_negative_int(accessors[index].get("count"), purpose, "accessor.count")


def _non_negative_int(value: Any, purpose: str, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise _invalid_glb(purpose, f"GLB {field} 无效")
    return value


def _require_metric(purpose: str, name: str, declared: int | None, actual: int) -> None:
    if declared != actual:
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_METRICS_MISMATCH",
            f"{purpose} 的 {name} 声明值与实际值不一致",
        )


def _enforce_limit(purpose: str, name: str, actual: int, limit: int | None) -> None:
    if limit is not None and actual > limit:
        raise ArtifactValidationError(
            "DERIVATION_ARTIFACT_BUDGET_EXCEEDED",
            f"{purpose} 的 {name} 超过硬上限 {limit}",
        )


def _invalid_glb(purpose: str, detail: str) -> ArtifactValidationError:
    return ArtifactValidationError(
        "DERIVATION_ARTIFACT_FORMAT_INVALID", f"{purpose} 不是有效自包含 GLB：{detail}"
    )
