"""材料产品主图的格式校验和无元数据 PNG 规范化。"""

from __future__ import annotations

import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PRODUCT_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PRODUCT_IMAGE_EDGE = 8192
MAX_PRODUCT_IMAGE_PIXELS = 25_000_000

_EXPECTED_FORMATS = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}


class ProductImageValidationError(ValueError):
    """主图格式、内容或大小不符合要求。"""


def normalize_product_image(
    data: bytes,
    content_type: str | None,
) -> tuple[bytes, int, int]:
    """校验上传原始字节，返回保留透明度并去除元数据的 PNG、宽、高。"""
    if not data or len(data) > MAX_PRODUCT_IMAGE_BYTES:
        raise ProductImageValidationError("产品图片为空或超过 10 MiB")
    mime_type = (content_type or "").split(";", 1)[0].strip().lower()
    expected_format = _EXPECTED_FORMATS.get(mime_type)
    if expected_format is None:
        raise ProductImageValidationError("产品图片只支持 PNG、JPEG 或 WebP")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format != expected_format:
                    raise ProductImageValidationError("图片内容格式与声明 MIME 不一致")
                width, height = source.size
                # 在解码像素前拒绝超大压缩图，避免小文件展开占用过多内存。
                if (
                    width <= 0
                    or height <= 0
                    or max(width, height) > MAX_PRODUCT_IMAGE_EDGE
                    or width * height > MAX_PRODUCT_IMAGE_PIXELS
                ):
                    raise ProductImageValidationError(
                        "产品图片最长边不得超过 8192 像素，且总像素不得超过 2500 万"
                    )
                if getattr(source, "n_frames", 1) != 1:
                    raise ProductImageValidationError("产品主图不支持动画图片")
                source.verify()

            # verify 会消耗读取状态，重新打开后才解码实际像素。
            with Image.open(io.BytesIO(data)) as source:
                source.load()
                has_alpha = "A" in source.getbands() or "transparency" in source.info
                oriented = ImageOps.exif_transpose(source)
                pixels = oriented.convert("RGBA" if has_alpha else "RGB")
                # 新图不继承 info，避免 EXIF、ICC 或 PNG 文本元数据随重编码保留。
                normalized = Image.new(pixels.mode, pixels.size)
                normalized.paste(pixels)
    except ProductImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ProductImageValidationError("产品图片像素过大") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ProductImageValidationError("无法解码产品图片") from exc

    output = io.BytesIO()
    normalized.save(output, format="PNG")
    png = output.getvalue()
    if len(png) > MAX_PRODUCT_IMAGE_BYTES:
        raise ProductImageValidationError("规范化产品图片超过 10 MiB")
    return png, *normalized.size


def guess_image_mime(filename: str) -> str | None:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == "png":
        return "image/png"
    if ext in ("jpg", "jpeg"):
        return "image/jpeg"
    if ext == "webp":
        return "image/webp"
    return None
