"""风格域共享的图片规范化工具。

cover 与 style reference 必须共用同一套解码、EXIF 处理、像素/大小门禁和 PNG
规范化规则，避免两套规则漂移导致同一图片在不同入口得到不同的内容身份。

STYLE-COVER-001-P1 从 ``reference_service._decode_and_normalize`` 抽取。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_STYLE_IMAGE_BYTES = 10 * 1024 * 1024
MIN_STYLE_IMAGE_EDGE = 256
MAX_STYLE_IMAGE_EDGE = 8192

_EXPECTED_FORMATS = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}


class StyleImageValidationError(ValueError):
    """图片 base64/格式/尺寸校验失败（对应 HTTP 422）。"""


def normalize_style_image(
    image_base64: str,
    declared_mime_type: str,
) -> tuple[bytes, int, int]:
    """解码、EXIF 方向归一、门禁并规范化为 PNG。

    返回 ``(png_bytes, width, height)``。exif_transpose 已剥离 EXIF 方向并旋转像素；
    重新编码为 PNG 时不再携带原图的 EXIF/设备/位置元数据。
    """
    try:
        raw = base64.b64decode(image_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise StyleImageValidationError("图片 base64 非法") from exc
    if not raw or len(raw) > MAX_STYLE_IMAGE_BYTES:
        raise StyleImageValidationError("图片为空或超过 10 MiB")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            source.load()
            detected = source.format
            if detected != _EXPECTED_FORMATS.get(declared_mime_type):
                raise StyleImageValidationError("图片内容格式与声明 MIME 不一致")
            normalized = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise StyleImageValidationError("无法解码图片") from exc
    width, height = normalized.size
    if (
        min(width, height) < MIN_STYLE_IMAGE_EDGE
        or max(width, height) > MAX_STYLE_IMAGE_EDGE
    ):
        raise StyleImageValidationError("图片尺寸必须在 256×256 至 8192×8192 范围内")
    output = io.BytesIO()
    # optimize=True 的压缩收益很小，但 CPU 开销显著，去掉以缩短请求耗时
    normalized.save(output, format="PNG")
    png = output.getvalue()
    if len(png) > MAX_STYLE_IMAGE_BYTES:
        raise StyleImageValidationError("规范化图片超过 10 MiB")
    return png, width, height


def style_image_content_hash(png_bytes: bytes) -> str:
    """规范化 PNG 的 SHA-256，作为 cover 内容寻址与缓存身份。"""
    return hashlib.sha256(png_bytes).hexdigest()
