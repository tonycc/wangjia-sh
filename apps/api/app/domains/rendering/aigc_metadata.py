"""GB 45438-2025 人工智能生成合成内容隐式标识（文件元数据写入与读取）。"""

from __future__ import annotations

import json
import struct
from io import BytesIO
from typing import Any

from PIL import Image, PngImagePlugin

AIGC_METADATA_KEY = "AIGC"
_EXIF_USER_COMMENT_TAG = 0x9286


def build_aigc_payload(
    *,
    content_producer: str,
    produce_id: str,
    content_propagator: str,
    propagate_id: str,
    label: str = "1",
) -> dict[str, Any]:
    return {
        AIGC_METADATA_KEY: {
            "Label": label,
            "ContentProducer": content_producer,
            "ProduceID": produce_id,
            "ReservedCode1": "",
            "ContentPropagator": content_propagator,
            "PropagateID": propagate_id,
            "ReservedCode2": "",
        }
    }


def _inject_jpeg_com_segment(jpeg_bytes: bytes, comment_bytes: bytes) -> bytes:
    """在 JPEG SOI (FFD8) 之后无损插入 COM (FFFE) 元数据段，不重新压缩像素。"""
    if not jpeg_bytes.startswith(b"\xff\xd8"):
        return jpeg_bytes
    length = len(comment_bytes) + 2
    if length > 0xFFFF:
        return jpeg_bytes
    com_segment = b"\xff\xfe" + struct.pack(">H", length) + comment_bytes
    return jpeg_bytes[:2] + com_segment + jpeg_bytes[2:]


def inject_aigc_metadata(
    image_bytes: bytes,
    *,
    mime_type: str,
    content_producer: str,
    produce_id: str,
    content_propagator: str,
    propagate_id: str,
) -> bytes:
    """按 GB 45438-2025 向 PNG（iTXt AIGC 键）或 JPEG（EXIF/COM）写入隐式标识。"""
    payload = build_aigc_payload(
        content_producer=content_producer,
        produce_id=produce_id,
        content_propagator=content_propagator,
        propagate_id=propagate_id,
    )
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    normalized_mime = mime_type.lower().strip()

    if "jpeg" in normalized_mime or "jpg" in normalized_mime or image_bytes.startswith(b"\xff\xd8"):
        return _inject_jpeg_com_segment(image_bytes, payload_json.encode("utf-8"))

    with Image.open(BytesIO(image_bytes)) as img:
        if img.format == "PNG" or "png" in normalized_mime:
            pnginfo = PngImagePlugin.PngInfo()
            for key, value in (img.info or {}).items():
                if isinstance(key, str) and isinstance(value, str) and key != AIGC_METADATA_KEY:
                    pnginfo.add_itxt(key, value)
            pnginfo.add_itxt(AIGC_METADATA_KEY, payload_json)
            out = BytesIO()
            img.save(out, format="PNG", pnginfo=pnginfo)
            return out.getvalue()

        # 其他格式（如 WebP）转为高质量 JPEG 并嵌入 COM 元数据段
        rgb = img.convert("RGB")
        exif = rgb.getexif()
        exif[_EXIF_USER_COMMENT_TAG] = b"ASCII\x00\x00\x00" + payload_json.encode("utf-8")
        out = BytesIO()
        rgb.save(out, format="JPEG", quality=92, exif=exif.tobytes())
        return _inject_jpeg_com_segment(out.getvalue(), payload_json.encode("utf-8"))


def extract_aigc_metadata(image_bytes: bytes) -> dict[str, Any] | None:
    """从 PNG iTXt 或 JPEG COM/EXIF 中解析 GB 45438-2025 AIGC 元数据。"""
    with Image.open(BytesIO(image_bytes)) as img:
        info = img.info or {}
        raw_png = info.get(AIGC_METADATA_KEY)
        if isinstance(raw_png, str):
            parsed = _try_parse_aigc_json(raw_png)
            if parsed is not None:
                return parsed

        raw_comment = info.get("comment")
        if isinstance(raw_comment, (bytes, bytearray)):
            parsed = _try_parse_aigc_json(raw_comment.decode("utf-8", errors="ignore"))
            if parsed is not None:
                return parsed
        elif isinstance(raw_comment, str):
            parsed = _try_parse_aigc_json(raw_comment)
            if parsed is not None:
                return parsed

        exif = img.getexif()
        user_comment = exif.get(_EXIF_USER_COMMENT_TAG)
        if isinstance(user_comment, (bytes, bytearray)):
            text = user_comment.removeprefix(b"ASCII\x00\x00\x00").decode("utf-8", errors="ignore")
            parsed = _try_parse_aigc_json(text)
            if parsed is not None:
                return parsed
        elif isinstance(user_comment, str):
            parsed = _try_parse_aigc_json(user_comment)
            if parsed is not None:
                return parsed
    return None


def _try_parse_aigc_json(text: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get(AIGC_METADATA_KEY), dict):
        return data
    return None
