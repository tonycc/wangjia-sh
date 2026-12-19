"""2D 透明俯视图服务端校验、自动裁白边、转 768px 透明 WebP 与文件名尺寸解析。"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from PIL import Image, UnidentifiedImageError

from app.domains.plan_furniture.constants import (
    MAX_HEIGHT_MM,
    MAX_IMAGE_BYTES,
    MAX_IMAGE_PIXELS,
    MAX_PLAN_DIMENSION_MM,
    MIN_HEIGHT_MM,
    MIN_PLAN_DEPTH_MM,
    MIN_PLAN_DIMENSION_MM,
    TARGET_MAX_EDGE_PX,
)

_ALLOWED_FORMATS = frozenset({"PNG", "WEBP"})
_ALPHA_VISIBLE_THRESHOLD = 10
# 两位数深度只在宽度达到该值时按毫米采纳；更窄的多为厘米命名（如 120x60x75）。
_THIN_DEPTH_MIN_WIDTH_MM = 500
_DIM_PATTERN = re.compile(
    r"(\d{3,4})\s*[xX×*]\s*(\d{2,4})(?:\s*[xX×*]\s*(\d{2,4}))?"
)


class PlanFurnitureImageError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class FileNameHints:
    suggested_name: str
    detected_width_mm: int | None
    detected_depth_mm: int | None
    detected_height_mm: int | None


@dataclass(frozen=True, slots=True)
class ProcessedPlanImage:
    webp_bytes: bytes
    content_hash: str
    byte_size: int
    width_px: int
    height_px: int
    aspect_ratio: float
    trimmed: bool
    has_transparency: bool
    hints: FileNameHints


def parse_file_name_hints(file_name: str) -> FileNameHints:
    """从文件名提取建议名称与可选宽×深(×高)尺寸（mm）。"""
    leaf = PurePosixPath((file_name or "").replace("\\", "/")).name
    stem = leaf.rsplit(".", 1)[0] if "." in leaf else leaf
    match = _DIM_PATTERN.search(stem)
    if match and int(match.group(2)) < 100 and int(match.group(1)) < _THIN_DEPTH_MIN_WIDTH_MM:
        match = None
    detected_w: int | None = None
    detected_d: int | None = None
    detected_h: int | None = None
    if match:
        cand_w = int(match.group(1))
        cand_d = int(match.group(2))
        cand_h = int(match.group(3)) if match.group(3) else None
        if (
            MIN_PLAN_DIMENSION_MM <= cand_w <= MAX_PLAN_DIMENSION_MM
            and MIN_PLAN_DEPTH_MM <= cand_d <= MAX_PLAN_DIMENSION_MM
        ):
            detected_w = cand_w
            detected_d = cand_d
            if cand_h is not None and MIN_HEIGHT_MM <= cand_h <= MAX_HEIGHT_MM:
                detected_h = cand_h

    clean = _DIM_PATTERN.sub("", stem) if match else stem
    clean = re.sub(r"[\s_\-]+$", "", clean)
    clean = re.sub(r"^[\s_\-]+", "", clean)
    suggested_name = (clean or stem or "未命名家具")[:64]
    return FileNameHints(
        suggested_name=suggested_name,
        detected_width_mm=detected_w,
        detected_depth_mm=detected_d,
        detected_height_mm=detected_h,
    )


def process_plan_furniture_image(raw_bytes: bytes, file_name: str) -> ProcessedPlanImage:
    """校验透明 PNG/WebP、裁掉四周透明留白并归一化输出最大边 768px 的透明 WebP。"""
    if not raw_bytes or len(raw_bytes) > MAX_IMAGE_BYTES:
        raise PlanFurnitureImageError(
            "PLAN_FURNITURE_IMAGE_SIZE_INVALID",
            f"图片大小必须大于 0 且不超过 {MAX_IMAGE_BYTES // (1024 * 1024)} MiB",
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            img_format = (opened.format or "").upper()
            if img_format not in _ALLOWED_FORMATS:
                raise PlanFurnitureImageError(
                    "PLAN_FURNITURE_IMAGE_FORMAT_INVALID",
                    "仅支持透明背景的 PNG 或 WebP 图片",
                )
            width, height = opened.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                raise PlanFurnitureImageError(
                    "PLAN_FURNITURE_IMAGE_DIMENSIONS_INVALID",
                    "图片分辨率无效或超过 4096×4096 像素上限",
                )
            rgba = opened.convert("RGBA")
    except PlanFurnitureImageError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise PlanFurnitureImageError(
            "PLAN_FURNITURE_IMAGE_UNREADABLE",
            "图片文件损坏或无法解析，请重新导出 PNG/WebP",
        ) from exc

    alpha = rgba.getchannel("A")
    min_alpha, max_alpha = alpha.getextrema()
    if max_alpha <= _ALPHA_VISIBLE_THRESHOLD:
        raise PlanFurnitureImageError(
            "PLAN_FURNITURE_IMAGE_EMPTY",
            "图片完全透明，缺少可见家具主体",
        )
    has_transparency = min_alpha < 250
    if not has_transparency:
        raise PlanFurnitureImageError(
            "PLAN_FURNITURE_IMAGE_TRANSPARENCY_REQUIRED",
            "请上传透明背景的 PNG 或 WebP 图片",
        )

    # 扫描 alpha > 10 区域自动裁掉边缘透明留白，保证家具贴墙无视觉空隙
    mask = alpha.point(lambda a: 255 if a > _ALPHA_VISIBLE_THRESHOLD else 0)
    bbox = mask.getbbox()
    if bbox is None:
        raise PlanFurnitureImageError(
            "PLAN_FURNITURE_IMAGE_EMPTY",
            "图片缺少可见家具主体",
        )
    trimmed = bbox != (0, 0, rgba.width, rgba.height)
    cropped = rgba.crop(bbox) if trimmed else rgba

    # 等比缩放至最大边 <= 768px（不放大原图）
    out_img = cropped
    if max(cropped.width, cropped.height) > TARGET_MAX_EDGE_PX:
        scale = TARGET_MAX_EDGE_PX / float(max(cropped.width, cropped.height))
        new_w = max(1, round(cropped.width * scale))
        new_h = max(1, round(cropped.height * scale))
        out_img = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    out_img.save(buf, format="WEBP", quality=90, method=6)
    webp_bytes = buf.getvalue()
    content_hash = hashlib.sha256(webp_bytes).hexdigest()

    return ProcessedPlanImage(
        webp_bytes=webp_bytes,
        content_hash=content_hash,
        byte_size=len(webp_bytes),
        width_px=out_img.width,
        height_px=out_img.height,
        aspect_ratio=round(out_img.width / float(out_img.height), 6),
        trimmed=trimmed,
        has_transparency=has_transparency,
        hints=parse_file_name_hints(file_name),
    )
