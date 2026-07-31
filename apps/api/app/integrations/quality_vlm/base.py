"""Provider-neutral Q3 Quality VLM boundary (Stage B2 / Task B2.4)."""

from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass
from typing import Protocol

from app.domains.rendering.error_codes import QUALITY_VLM_RESPONSE_INVALID
from app.domains.rendering.semantic_expectation import SemanticExpectationV1
from app.domains.rendering.semantic_quality import SemanticQualityReportV1

QUALITY_VLM_IMAGE_ROLES = ("effect", "whitebox", "semantic", "instance")
Q3_PROMPT_TEMPLATE_V1 = "q3-semantic-prompt-v1"
Q3_PROMPT_TEMPLATE_V2 = "q3-semantic-prompt-v2"
Q3_PROMPT_TEMPLATE_V3 = "q3-semantic-prompt-v3"
Q3_PROMPT_TEMPLATE_VERSION = Q3_PROMPT_TEMPLATE_V3
Q3_SUPPORTED_PROMPT_TEMPLATE_VERSIONS = {
    Q3_PROMPT_TEMPLATE_V1,
    Q3_PROMPT_TEMPLATE_V2,
    Q3_PROMPT_TEMPLATE_V3,
}


class QualityVlmError(Exception):
    """Stable Quality VLM error; callers persist error_code, never provider text."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


class QualityVlmTransientError(QualityVlmError):
    """A timeout, rate limit, or 5xx that B2.5 may retry under an attempt lease."""


class QualityVlmResponseInvalidError(QualityVlmError):
    """A provider receipt exists, but its response cannot satisfy the frozen schema.

    The raw response is intentionally not retained here. Callers may persist these
    non-sensitive receipt fields on a failed write-ahead attempt before applying
    the frozen one-shot response-invalid retry policy.
    """

    def __init__(
        self,
        message: str,
        *,
        response_hash: str,
        provider_request_id: str | None,
        usage_json: dict | None,
    ) -> None:
        super().__init__(QUALITY_VLM_RESPONSE_INVALID, message)
        self.response_hash = response_hash
        self.provider_request_id = provider_request_id
        self.usage_json = usage_json


@dataclass(frozen=True)
class QualityVlmImage:
    """An already materialized image; the adapter never resolves signed URLs."""

    role: str
    content: bytes
    mime_type: str
    width: int
    height: int
    content_hash: str

    def __post_init__(self) -> None:
        if self.role not in QUALITY_VLM_IMAGE_ROLES:
            raise QualityVlmError(QUALITY_VLM_RESPONSE_INVALID, f"unknown image role: {self.role}")
        if not self.content:
            raise QualityVlmError(QUALITY_VLM_RESPONSE_INVALID, f"empty {self.role} image")
        if not self.mime_type.startswith("image/"):
            raise QualityVlmError(
                QUALITY_VLM_RESPONSE_INVALID, f"{self.role} image MIME type is invalid"
            )
        if self.width <= 0 or self.height <= 0:
            raise QualityVlmError(
                QUALITY_VLM_RESPONSE_INVALID, f"{self.role} image dimensions are invalid"
            )
        actual_hash = hashlib.sha256(self.content).hexdigest()
        if self.content_hash != actual_hash:
            raise QualityVlmError(
                QUALITY_VLM_RESPONSE_INVALID, f"{self.role} image content hash does not match bytes"
            )


def resize_quality_vlm_image(
    image: QualityVlmImage, *, max_pixels: int
) -> QualityVlmImage:
    """等比限制实际发送给 Quality VLM 的图片像素，并以新字节重算 hash。

    Q3 期望中的坐标全部是归一化坐标，缩放不改变语义锚点。缩放后的 PNG 才是供应商
    实际输入，因此调用方必须用返回对象参与 input hash 与 write-ahead 留痕。
    """
    if max_pixels <= 0:
        raise QualityVlmError(QUALITY_VLM_RESPONSE_INVALID, "max_pixels must be positive")
    if image.width * image.height <= max_pixels:
        return image
    scale = math.sqrt(max_pixels / (image.width * image.height))
    width = max(int(image.width * scale), 1)
    height = max(int(image.height * scale), 1)
    while width * height > max_pixels:
        if width >= height:
            width -= 1
        else:
            height -= 1
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image.content)) as source:
            resized = source.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            resized.save(output, format="PNG", optimize=True)
    except Exception as error:  # noqa: BLE001 - provider boundary exposes stable error only
        raise QualityVlmError(
            QUALITY_VLM_RESPONSE_INVALID, f"{image.role} image cannot be resized"
        ) from error
    content = output.getvalue()
    return QualityVlmImage(
        role=image.role,
        content=content,
        mime_type="image/png",
        width=width,
        height=height,
        content_hash=hashlib.sha256(content).hexdigest(),
    )


@dataclass(frozen=True)
class QualityVlmRequest:
    """Fixed order: effect, whitebox, semantic, instance, then summary text."""

    effect_image: QualityVlmImage
    whitebox_image: QualityVlmImage
    semantic_image: QualityVlmImage
    instance_image: QualityVlmImage
    expectation: SemanticExpectationV1
    prompt_template_version: str = Q3_PROMPT_TEMPLATE_VERSION

    def __post_init__(self) -> None:
        actual_roles = tuple(image.role for image in self.images)
        if actual_roles != QUALITY_VLM_IMAGE_ROLES:
            raise QualityVlmError(
                QUALITY_VLM_RESPONSE_INVALID,
                f"Q3 images must be ordered as {QUALITY_VLM_IMAGE_ROLES!r}, got {actual_roles!r}",
            )
        if self.prompt_template_version not in Q3_SUPPORTED_PROMPT_TEMPLATE_VERSIONS:
            raise QualityVlmError(
                QUALITY_VLM_RESPONSE_INVALID, "unsupported Q3 prompt template version"
            )

    @property
    def images(self) -> tuple[QualityVlmImage, QualityVlmImage, QualityVlmImage, QualityVlmImage]:
        return (
            self.effect_image,
            self.whitebox_image,
            self.semantic_image,
            self.instance_image,
        )


@dataclass(frozen=True)
class QualityVlmResult:
    report: SemanticQualityReportV1
    provider_request_id: str | None
    usage_json: dict | None
    response_hash: str
    # 宽松归一诊断（Q3 response_invalid 稳定化）：严格解析通过时为 None；
    # 经宽松归一救回时记录忽略/补齐字段与 decision 归一，供审计与诊断。
    normalization: dict | None = None


class QualityVlmAdapter(Protocol):
    def evaluate(self, request: QualityVlmRequest) -> QualityVlmResult:
        """Evaluate one Q3 request without rendering-pipeline behavior."""
